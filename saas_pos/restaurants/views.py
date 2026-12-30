import json
from datetime import timedelta
from decimal import Decimal
from io import BytesIO
from itertools import chain
from urllib.parse import urlencode

import qrcode
import razorpay
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Max, Q, Sum
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from accounts.models import User

from .forms import (
    AddOnGroupForm,
    AddOnOptionForm,
    CategoryForm,
    MenuItemForm,
    PlatformRestaurantForm,
    RestaurantForm,
    StaffCreationForm,
    TableForm,
)
from .models import AddOnGroup, AddOnOption, Category, MenuItem, Order, OrderItem, Restaurant, Table
from .templatetags.custom_tags import inr

TAX_RATE = Decimal("0.05")  # 5% GST

# ==========================================
# HELPERS
# ==========================================


def get_current_restaurant(user):
    """The restaurant this user works for (owners own one; staff belong to one)."""
    if user.role == "RESTAURANT_ADMIN":
        return getattr(user, "owned_restaurant", None)
    return getattr(user, "restaurant", None)


def is_fetch(request):
    return request.headers.get("x-requested-with") == "fetch"


def landing(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    demo = Restaurant.objects.filter(slug="spiceroute-demo").first()
    demo_table = demo.tables.order_by("id").first() if demo else None
    return render(request, "landing.html", {"demo_restaurant": demo, "demo_table": demo_table})


# ==========================================
# DASHBOARD
# ==========================================


@login_required
def dashboard_view(request):
    user = request.user

    if user.role == "SUPERADMIN":
        today = timezone.localdate()
        restaurants = (
            Restaurant.objects.select_related("owner")
            .annotate(
                revenue=Sum("orders__total_amount", filter=Q(orders__payment_status=True)),
                orders_today=Count("orders", filter=Q(orders__created_at__date=today)),
                item_count=Count("categories__items", distinct=True),
            )
            .order_by("name")
        )
        paid = Order.objects.filter(payment_status=True)
        stats = {
            "restaurants": restaurants.count(),
            "active": Restaurant.objects.filter(is_active=True).count(),
            "gmv": paid.aggregate(s=Sum("total_amount"))["s"] or 0,
            "gmv_today": paid.filter(created_at__date=today).aggregate(s=Sum("total_amount"))["s"] or 0,
            "orders_today": Order.objects.filter(created_at__date=today).count(),
            "users": User.objects.exclude(role="SUPERADMIN").count(),
        }
        return render(request, "dashboard/superadmin_home.html", {"restaurants": restaurants, "stats": stats})

    if user.role in ["RESTAURANT_ADMIN", "MANAGER"]:
        restaurant = get_current_restaurant(user)
        if not restaurant:
            return redirect("create_restaurant_initial")

        today = timezone.localdate()
        orders = Order.objects.filter(restaurant=restaurant)
        paid = orders.filter(payment_status=True)

        def revenue_on(day):
            return paid.filter(created_at__date=day).aggregate(s=Sum("total_amount"))["s"] or 0

        today_revenue = revenue_on(today)
        yesterday_revenue = revenue_on(today - timedelta(days=1))
        paid_today = paid.filter(created_at__date=today).count()
        revenue_delta = (
            round((float(today_revenue) - float(yesterday_revenue)) / float(yesterday_revenue) * 100)
            if yesterday_revenue
            else None
        )

        week = []
        for offset in range(6, -1, -1):
            day = today - timedelta(days=offset)
            week.append({"label": day.strftime("%a"), "date": day, "amount": revenue_on(day)})
        peak = max((float(d["amount"]) for d in week), default=0) or 1
        for d in week:
            d["pct"] = max(3, int(float(d["amount"]) / peak * 100))

        top_items = (
            OrderItem.objects.filter(order__restaurant=restaurant, order__created_at__date__gte=today - timedelta(days=6))
            .exclude(order__status="CANCELLED")
            .values("food_item__name", "food_item__is_veg")
            .annotate(qty=Sum("quantity"))
            .order_by("-qty")[:5]
        )
        top_max = max((t["qty"] for t in top_items), default=1) or 1

        live_orders = (
            orders.filter(payment_status=False)
            .exclude(status__in=["CANCELLED", "COMPLETED"])
            .select_related("table")
            .order_by("-updated_at")
        )

        hour = timezone.localtime().hour
        greeting = "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening"

        checklist = [
            {"label": "Add your menu", "done": MenuItem.objects.filter(category__restaurant=restaurant).exists(), "url": reverse("add_menu_item")},
            {"label": "Create tables & print QR codes", "done": restaurant.tables.exists(), "url": reverse("manage_tables")},
            {"label": "Set your UPI ID for payments", "done": bool(restaurant.upi_id), "url": reverse("restaurant_settings")},
            {"label": "Invite your staff", "done": restaurant.staff_members.exists(), "url": reverse("add_staff")},
        ]

        context = {
            "restaurant": restaurant,
            "greeting": greeting,
            "today_revenue": today_revenue,
            "revenue_delta": revenue_delta,
            "today_orders_count": orders.filter(created_at__date=today).count(),
            "avg_order_value": (today_revenue / paid_today) if paid_today else 0,
            "pending_orders": orders.filter(status__in=["RECEIVED", "PREPARING"], payment_status=False).count(),
            "live_orders": live_orders[:8],
            "live_count": live_orders.count(),
            "week": week,
            "week_total": sum(d["amount"] for d in week),
            "top_items": top_items,
            "top_max": top_max,
            "checklist": checklist,
            "setup_done": all(c["done"] for c in checklist),
            "staff_count": restaurant.staff_members.filter(is_active=True).count(),
        }
        return render(request, "dashboard/restaurant_home.html", context)

    if user.role in ["WAITER", "KITCHEN"]:
        return redirect("staff_dashboard")
    return redirect("login")


# ==========================================
# SETUP & SETTINGS
# ==========================================


@login_required
def restaurant_settings(request):
    if request.user.role not in ["RESTAURANT_ADMIN", "MANAGER"]:
        return redirect("dashboard")
    restaurant = get_current_restaurant(request.user)
    if not restaurant:
        return redirect("create_restaurant_initial")
    if request.method == "POST":
        form = RestaurantForm(request.POST, request.FILES, instance=restaurant)
        if form.is_valid():
            form.save()
            messages.success(request, "Settings saved")
            return redirect("restaurant_settings")
    else:
        form = RestaurantForm(instance=restaurant)
    return render(request, "dashboard/settings.html", {"form": form, "restaurant": restaurant})


@login_required
def create_restaurant_initial(request):
    if hasattr(request.user, "owned_restaurant"):
        return redirect("dashboard")
    if request.method == "POST":
        form = RestaurantForm(request.POST, request.FILES)
        if form.is_valid():
            restaurant = form.save(commit=False)
            restaurant.owner = request.user
            restaurant.is_active = True
            restaurant.save()
            return redirect("dashboard")
    else:
        form = RestaurantForm(initial={"is_active": True})
    return render(request, "dashboard/setup_restaurant.html", {"form": form})


@login_required
def add_restaurant(request):
    if request.user.role != "SUPERADMIN":
        return redirect("dashboard")
    if request.method == "POST":
        form = PlatformRestaurantForm(request.POST)
        if form.is_valid():
            cd = form.cleaned_data
            owner = User(
                username=cd["owner_username"], first_name=cd["owner_first_name"], last_name=cd["owner_last_name"],
                email=cd["owner_email"], role="RESTAURANT_ADMIN",
            )
            owner.set_password(cd["owner_password"])
            owner.save()
            Restaurant.objects.create(owner=owner, name=cd["name"], address=cd["address"], phone=cd["phone"])
            messages.success(request, f"{cd['name']} is live. Share the login with the owner.")
            return redirect("dashboard")
    else:
        form = PlatformRestaurantForm()
    return render(request, "dashboard/add_restaurant.html", {"form": form})


@login_required
def edit_restaurant(request, pk):
    if request.user.role != "SUPERADMIN":
        return redirect("dashboard")
    restaurant = get_object_or_404(Restaurant, pk=pk)
    if request.method == "POST":
        form = RestaurantForm(request.POST, request.FILES, instance=restaurant)
        if form.is_valid():
            form.save()
            messages.success(request, "Restaurant updated")
            return redirect("super_restaurant_detail", pk=pk)
    else:
        form = RestaurantForm(instance=restaurant)
    return render(request, "dashboard/edit_restaurant.html", {"form": form, "restaurant": restaurant})


@login_required
def delete_restaurant(request, pk):
    """Platform admin only: permanently delete a restaurant, its data and its logins."""
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    logins = User.objects.filter(Q(restaurant=restaurant) | Q(pk=restaurant.owner_id)).exclude(is_superuser=True).exclude(role="SUPERADMIN")
    if request.method == "POST":
        if (request.POST.get("confirm_name") or "").strip().casefold() != restaurant.name.strip().casefold():
            messages.error(request, "The name didn't match, so nothing was deleted")
            return redirect("delete_restaurant", pk=pk)
        name = restaurant.name
        with transaction.atomic():
            user_ids = list(logins.values_list("pk", flat=True))
            restaurant.delete()  # menu, add-ons, tables and orders go with it
            User.objects.filter(pk__in=user_ids).delete()
        messages.success(request, f"{name} was deleted")
        return redirect("dashboard")
    context = {
        "restaurant": restaurant,
        "logins": logins.order_by("role", "username"),
        "counts": {
            "orders": restaurant.orders.count(),
            "dishes": MenuItem.objects.filter(category__restaurant=restaurant).count(),
            "tables": restaurant.tables.count(),
        },
    }
    return render(request, "dashboard/delete_restaurant.html", context)


# ==========================================
# TABLES
# ==========================================


@login_required
def manage_tables(request):
    restaurant = get_current_restaurant(request.user)
    if not restaurant:
        return render(request, "dashboard/error.html", {"message": "No restaurant is linked to your account."})
    if request.method == "POST":
        form = TableForm(request.POST)
        if form.is_valid():
            obj = form.save(commit=False)
            obj.restaurant = restaurant
            obj.save()
            messages.success(request, f"Table {obj.table_number} added with its QR code")
            return redirect("manage_tables")
    else:
        form = TableForm()
    tables = Table.objects.filter(restaurant=restaurant).order_by("id")
    busy = set(
        Order.objects.filter(restaurant=restaurant, payment_status=False)
        .exclude(status__in=["CANCELLED", "COMPLETED"])
        .values_list("table_id", flat=True)
    )
    return render(request, "dashboard/manage_tables.html", {"tables": tables, "form": form, "busy": busy, "restaurant": restaurant})


@login_required
def print_tables(request):
    restaurant = get_current_restaurant(request.user)
    if not restaurant:
        return redirect("dashboard")
    tables = Table.objects.filter(restaurant=restaurant).order_by("id")
    return render(request, "dashboard/print_tables.html", {"tables": tables, "restaurant": restaurant})


@login_required
def delete_table(request, table_id):
    restaurant = get_current_restaurant(request.user)
    table = get_object_or_404(Table, id=table_id, restaurant=restaurant)
    name = table.table_number
    table.delete()
    messages.success(request, f"Table {name} removed")
    return redirect("manage_tables")


# ==========================================
# MENU
# ==========================================


@login_required
def manage_menu(request):
    restaurant = get_current_restaurant(request.user)
    if not restaurant:
        return redirect("dashboard")
    c_form = CategoryForm()
    if request.method == "POST" and "add_category" in request.POST:
        c_form = CategoryForm(request.POST, request.FILES)
        if c_form.is_valid():
            obj = c_form.save(commit=False)
            obj.restaurant = restaurant
            obj.save()
            messages.success(request, f"Category “{obj.name}” added")
            return redirect("manage_menu")
    categories = Category.objects.filter(restaurant=restaurant).prefetch_related("items")
    items = MenuItem.objects.filter(category__restaurant=restaurant)
    return render(
        request,
        "dashboard/manage_menu.html",
        {
            "categories": categories,
            "c_form": c_form,
            "restaurant": restaurant,
            "item_count": items.count(),
            "sold_out_count": items.filter(is_available=False).count(),
        },
    )


@login_required
def add_menu_item(request):
    restaurant = get_current_restaurant(request.user)
    if request.method == "POST":
        form = MenuItemForm(request.user, request.POST, request.FILES)
        if form.is_valid() and form.cleaned_data["category"].restaurant == restaurant:
            item = form.save()
            messages.success(request, f"{item.name} added to the menu")
            if "save_add" in request.POST:
                return redirect("add_menu_item")
            return redirect("manage_menu")
    else:
        initial = {"is_available": True, "preparation_time": 15}
        if request.GET.get("category"):
            initial["category"] = request.GET["category"]
        form = MenuItemForm(request.user, initial=initial)
    return render(request, "dashboard/add_menu_item.html", {"form": form})


@login_required
def edit_menu_item(request, pk):
    restaurant = get_current_restaurant(request.user)
    item = get_object_or_404(MenuItem, pk=pk, category__restaurant=restaurant)
    if request.method == "POST":
        form = MenuItemForm(request.user, request.POST, request.FILES, instance=item)
        if form.is_valid():
            form.save()
            messages.success(request, f"{item.name} updated")
            return redirect("manage_menu")
    else:
        form = MenuItemForm(request.user, instance=item)
    return render(request, "dashboard/add_menu_item.html", {"form": form, "is_edit": True, "item": item, "item_name": item.name})


@login_required
@require_POST
def delete_menu_item(request, pk):
    restaurant = get_current_restaurant(request.user)
    item = get_object_or_404(MenuItem, pk=pk, category__restaurant=restaurant)
    if OrderItem.objects.filter(food_item=item).exists():
        item.is_available = False
        item.save(update_fields=["is_available"])
        messages.info(request, f"{item.name} has order history, so it was marked sold out instead of deleted")
    else:
        name = item.name
        item.delete()
        messages.success(request, f"{name} deleted")
    return redirect("manage_menu")


@login_required
@require_POST
def toggle_item_availability(request, pk):
    restaurant = get_current_restaurant(request.user)
    item = get_object_or_404(MenuItem, pk=pk, category__restaurant=restaurant)
    item.is_available = not item.is_available
    item.save(update_fields=["is_available"])
    msg = f"{item.name} is back on the menu" if item.is_available else f"{item.name} marked sold out"
    if is_fetch(request):
        return JsonResponse({"ok": True, "is_available": item.is_available, "message": msg})
    messages.success(request, msg)
    return redirect("manage_menu")


@login_required
def manage_addons(request):
    restaurant = get_current_restaurant(request.user)
    groups = AddOnGroup.objects.filter(restaurant=restaurant).prefetch_related("options", "menu_items")
    if request.method == "POST":
        form = AddOnGroupForm(request.POST)
        if form.is_valid():
            group = form.save(commit=False)
            group.restaurant = restaurant
            group.save()
            messages.success(request, f"“{group.name}” created. Now add its options.")
            return redirect("manage_addons")
    else:
        form = AddOnGroupForm()
    return render(request, "dashboard/manage_addons.html", {"groups": groups, "form": form, "option_form": AddOnOptionForm()})


@login_required
def add_addon_option(request, group_id):
    restaurant = get_current_restaurant(request.user)
    group = get_object_or_404(AddOnGroup, pk=group_id, restaurant=restaurant)
    if request.method == "POST":
        form = AddOnOptionForm(request.POST)
        if form.is_valid():
            option = form.save(commit=False)
            option.group = group
            option.save()
    return redirect("manage_addons")


@login_required
def delete_addon_group(request, group_id):
    restaurant = get_current_restaurant(request.user)
    group = get_object_or_404(AddOnGroup, pk=group_id, restaurant=restaurant)
    group.delete()
    messages.success(request, "Customization group deleted")
    return redirect("manage_addons")


# ==========================================
# STAFF
# ==========================================


@login_required
def manage_staff(request):
    restaurant = get_current_restaurant(request.user)
    if not restaurant:
        return redirect("dashboard")
    staff_members = User.objects.filter(restaurant=restaurant).order_by("-is_active", "role", "first_name")
    return render(request, "dashboard/manage_staff.html", {"staff_members": staff_members, "restaurant": restaurant})


@login_required
def add_staff(request):
    restaurant = get_current_restaurant(request.user)
    if request.method == "POST":
        form = StaffCreationForm(request.POST)
        if form.is_valid():
            user = form.save(commit=False)
            user.restaurant = restaurant
            user.save()
            messages.success(request, f"{user.first_name} can now log in as “{user.username}”")
            return redirect("manage_staff")
    else:
        form = StaffCreationForm()
    return render(request, "dashboard/add_staff.html", {"form": form})


@login_required
@require_POST
def toggle_staff_active(request, pk):
    restaurant = get_current_restaurant(request.user)
    if request.user.role not in ["RESTAURANT_ADMIN", "MANAGER"]:
        return redirect("dashboard")
    member = get_object_or_404(User, pk=pk, restaurant=restaurant)
    if member.pk == request.user.pk:
        messages.error(request, "You can't deactivate yourself")
        return redirect("manage_staff")
    member.is_active = not member.is_active
    member.save(update_fields=["is_active"])
    messages.success(request, f"{member.first_name or member.username} {'can log in again' if member.is_active else 'can no longer log in'}")
    return redirect("manage_staff")


# ==========================================
# GUEST ORDERING (public)
# ==========================================


def _cart_summary(cart):
    count, total, qty = 0, Decimal(0), {}
    for val in cart.values():
        if not isinstance(val, dict):
            continue
        q = int(val.get("qty", 0))
        count += q
        total += Decimal(str(val["price"])) * q
        iid = str(val["item_id"])
        qty[iid] = qty.get(iid, 0) + q
    return {"count": count, "total": float(total), "total_display": inr(total, 2 if total % 1 else 0), "qty": qty}


def _cart_response(request, cart, message=None, fallback=None):
    request.session["cart"] = cart
    if is_fetch(request):
        return JsonResponse({"ok": True, "cart": _cart_summary(cart), "message": message})
    return redirect(fallback or request.META.get("HTTP_REFERER", "/"))


def guest_menu(request, restaurant_slug, table_id):
    restaurant = get_object_or_404(Restaurant, slug=restaurant_slug)
    table = get_object_or_404(Table, unique_id=table_id, restaurant=restaurant)
    if not restaurant.is_active:
        return render(request, "guest/closed.html", {"restaurant": restaurant, "table": table})

    if request.session.get("table_id") != str(table_id):
        request.session["cart"] = {}
        request.session["table_id"] = str(table_id)
        request.session["restaurant_slug"] = restaurant_slug

    categories = [
        c for c in Category.objects.filter(restaurant=restaurant).prefetch_related("items__addon_groups")
        if c.items.all()
    ]
    cart = request.session.get("cart", {})
    open_order = (
        Order.objects.filter(table=table, payment_status=False)
        .exclude(status__in=["CANCELLED", "COMPLETED"])
        .first()
    )
    return render(
        request,
        "guest/menu.html",
        {
            "restaurant": restaurant,
            "table": table,
            "categories": categories,
            "cart_summary": _cart_summary(cart),
            "open_order": open_order,
        },
    )


def item_customize(request, item_id):
    if "table_id" not in request.session:
        raise Http404("Scan the table QR code to start an order")
    item = get_object_or_404(MenuItem, pk=item_id, is_available=True, category__restaurant__is_active=True)
    if not item.addon_groups.exists():
        return add_to_cart(request, item_id)
    template = "guest/_customize_sheet.html" if request.GET.get("sheet") else "guest/customize_item.html"
    return render(request, template, {"item": item, "groups": item.addon_groups.prefetch_related("options")})


def add_customized_to_cart(request, item_id):
    if request.method != "POST":
        return redirect("cart_detail")
    item = get_object_or_404(MenuItem, pk=item_id, is_available=True, category__restaurant__is_active=True)
    cart = request.session.get("cart", {})
    selected, option_ids, extra = [], [], Decimal(0)
    for group in item.addon_groups.all():
        ids = request.POST.getlist(f"group_{group.id}") if group.is_multiple else [request.POST.get(f"group_{group.id}")]
        options = list(AddOnOption.objects.filter(group=group, id__in=[i for i in ids if i]))
        if group.is_required and not options:
            msg = f"Please choose {group.name.lower()}"
            if is_fetch(request):
                return JsonResponse({"ok": False, "error": msg}, status=400)
            messages.error(request, msg)
            return redirect("item_customize", item_id=item.pk)
        for opt in options:
            selected.append(opt.name)
            option_ids.append(str(opt.id))
            extra += opt.price
    try:
        qty = max(1, min(20, int(request.POST.get("qty", 1))))
    except ValueError:
        qty = 1
    key = f"c{item.pk}-" + "-".join(sorted(option_ids))
    if key in cart:
        cart[key]["qty"] += qty
    else:
        cart[key] = {"item_id": item.pk, "qty": qty, "price": float(item.price + extra), "name": item.name, "addons": selected}
    return _cart_response(request, cart, f"Added {item.name}", fallback=reverse("cart_detail"))


def add_to_cart(request, item_id):
    item = get_object_or_404(MenuItem, pk=item_id, is_available=True, category__restaurant__is_active=True)
    cart = request.session.get("cart", {})
    key = f"i{item.pk}"
    if key in cart:
        cart[key]["qty"] += 1
    else:
        cart[key] = {"item_id": item.pk, "qty": 1, "price": float(item.price), "name": item.name, "addons": []}
    return _cart_response(request, cart, f"Added {item.name}")


def cart_remove_item(request, item_id):
    """Remove one unit of a menu item (plain line first, otherwise the latest customized line)."""
    cart = request.session.get("cart", {})
    key = f"i{item_id}" if f"i{item_id}" in cart else next(
        (k for k in reversed(list(cart)) if isinstance(cart[k], dict) and str(cart[k]["item_id"]) == str(item_id)), None
    )
    if key:
        cart[key]["qty"] -= 1
        if cart[key]["qty"] <= 0:
            del cart[key]
    return _cart_response(request, cart)


def increase_quantity(request, item_id):
    cart = request.session.get("cart", {})
    if item_id in cart and isinstance(cart[item_id], dict):
        cart[item_id]["qty"] = min(20, cart[item_id]["qty"] + 1)
    return _cart_response(request, cart, fallback=reverse("cart_detail"))


def decrease_quantity(request, item_id):
    cart = request.session.get("cart", {})
    if item_id in cart and isinstance(cart[item_id], dict):
        if cart[item_id]["qty"] > 1:
            cart[item_id]["qty"] -= 1
        else:
            del cart[item_id]
    return _cart_response(request, cart, fallback=reverse("cart_detail"))


def cart_detail(request):
    table_id = request.session.get("table_id")
    if not table_id:
        raise Http404("Scan the table QR code to start an order")
    table = get_object_or_404(Table, unique_id=table_id)
    cart = request.session.get("cart", {})
    items, subtotal = [], Decimal(0)
    for key, val in cart.items():
        if not isinstance(val, dict):
            continue
        line = Decimal(str(val["price"])) * int(val["qty"])
        subtotal += line
        items.append({"key": key, "item_id": val["item_id"], "name": val["name"], "qty": val["qty"],
                      "price": val["price"], "subtotal": line, "addons": val.get("addons", [])})
    veg = dict(MenuItem.objects.filter(pk__in=[i["item_id"] for i in items]).values_list("pk", "is_veg"))
    for i in items:
        i["is_veg"] = veg.get(i["item_id"], True)
    tax_amount = (subtotal * TAX_RATE).quantize(Decimal("0.01"))
    return render(
        request,
        "guest/cart.html",
        {
            "items": items,
            "subtotal": subtotal,
            "tax_amount": tax_amount,
            "total_price": subtotal + tax_amount,
            "table": table,
            "restaurant": table.restaurant,
            "table_id": table_id,
        },
    )


def create_order_from_cart(table, cart, note=""):
    """Turn a session cart into kitchen-ready order lines. Adds to the table's open order if there is one.
    Shared by the tap-to-order flow and the voice waiter. Returns the Order, or None if nothing was added."""
    lines = [v for v in cart.values() if isinstance(v, dict)]
    if not lines:
        return None
    with transaction.atomic():
        order = (
            Order.objects.select_for_update().filter(table=table, payment_status=False)
            .exclude(status__in=["CANCELLED", "COMPLETED"])
            .first()
        )
        if order:
            order.status = "RECEIVED"
        else:
            order = Order(restaurant=table.restaurant, table=table, status="RECEIVED")
        note = (note or "").strip()[:300]
        if note:
            order.kitchen_note = (order.kitchen_note + "\n" + note).strip()
        order.save()
        added = 0
        for val in lines:
            food_item = MenuItem.objects.filter(pk=val["item_id"], category__restaurant=table.restaurant).first()
            if not food_item:
                continue
            OrderItem.objects.create(
                order=order, food_item=food_item, quantity=val["qty"], price=val["price"],
                customizations=val.get("addons", []), is_prepared=False,
            )
            added += 1
        subtotal = sum(i.price * i.quantity for i in order.items.all())
        order.total_amount = (subtotal * (1 + TAX_RATE)).quantize(Decimal("0.01"))
        order.save()
    return order if added else None


@require_POST
def place_order(request, table_id):
    table = get_object_or_404(Table, unique_id=table_id)
    if not table.restaurant.is_active:
        return render(request, "guest/closed.html", {"restaurant": table.restaurant, "table": table})
    cart = request.session.get("cart", {})
    order = create_order_from_cart(table, cart, request.POST.get("note"))
    if not order:
        return redirect("guest_menu", restaurant_slug=table.restaurant.slug, table_id=table_id)
    request.session["cart"] = {}
    request.session["last_order"] = order.order_id
    return redirect(f"{reverse('order_status', args=[order.order_id])}?placed=1")


def order_status(request, order_id):
    order = get_object_or_404(Order.objects.select_related("restaurant", "table"), order_id=order_id)
    items = order.items.select_related("food_item").order_by("-created_at")
    subtotal = sum(i.price * i.quantity for i in items)
    steps = ["RECEIVED", "PREPARING", "READY", "SERVED"]
    current = steps.index(order.status) if order.status in steps else (4 if order.payment_status else 0)
    return render(
        request,
        "guest/order_status.html",
        {
            "order": order,
            "items": items,
            "subtotal": subtotal,
            "tax_amount": (subtotal * TAX_RATE).quantize(Decimal("0.01")),
            "step": current,
            "steps": [("Received", "clipboard-list"), ("Cooking", "flame"), ("Ready", "hand-platter"), ("Served", "utensils")],
            "is_owner_session": request.session.get("table_id") == str(order.table.unique_id) if order.table else False,
            "just_placed": request.GET.get("placed") == "1",
        },
    )


@require_POST
def request_bill(request, order_id):
    order = get_object_or_404(Order, order_id=order_id)
    if not order.table or request.session.get("table_id") != str(order.table.unique_id):
        raise Http404()
    order.bill_requested = True
    order.save(update_fields=["bill_requested"])
    messages.success(request, "Your waiter has been notified and will bring the bill")
    return redirect("order_status", order_id=order.order_id)


def order_success(request, order_id):
    order = get_object_or_404(Order, order_id=order_id)
    items = order.items.select_related("food_item")
    subtotal = sum(i.price * i.quantity for i in items)
    return render(
        request,
        "guest/success.html",
        {"order": order, "items": items, "subtotal": subtotal, "tax_amount": (subtotal * TAX_RATE).quantize(Decimal("0.01"))},
    )


# ==========================================
# STAFF PANELS
# ==========================================


@login_required
def staff_dashboard(request):
    role = request.user.role
    if role == "KITCHEN":
        return redirect("kitchen_dashboard")
    if role == "WAITER":
        return redirect("waiter_dashboard")
    if role in ["RESTAURANT_ADMIN", "MANAGER", "SUPERADMIN"]:
        return render(request, "dashboard/owner_choice.html")
    return redirect("login")


def _ticket(order):
    items = list(order.items.all())
    pending = [i for i in items if i.qty_to_cook > 0]
    show = pending if (order.status in ["RECEIVED", "PREPARING"] and pending) else items
    since_candidates = [i.created_at for i in (pending or items)]
    since = max(since_candidates) if since_candidates else order.updated_at
    prep = max((i.food_item.preparation_time for i in show), default=15)
    order.ticket_items = show
    order.ticket_since = since
    order.ticket_warn = max(5, prep)
    order.ticket_late = max(10, prep + 10)
    order.is_add_on_round = bool(pending) and len(pending) < len(items)
    return order


@login_required
def kitchen_dashboard(request):
    if request.user.role not in ["KITCHEN", "RESTAURANT_ADMIN", "MANAGER", "SUPERADMIN"]:
        return redirect("dashboard")
    restaurant = get_current_restaurant(request.user)
    orders = [
        _ticket(o)
        for o in Order.objects.filter(restaurant=restaurant, status__in=["RECEIVED", "PREPARING", "READY"])
        .select_related("table")
        .prefetch_related("items__food_item")
        .order_by("updated_at")
    ]
    columns = [
        {"key": "RECEIVED", "title": "New", "dot": "bg-red-500", "orders": [o for o in orders if o.status == "RECEIVED"]},
        {"key": "PREPARING", "title": "Cooking", "dot": "bg-amber-400", "orders": [o for o in orders if o.status == "PREPARING"]},
        {"key": "READY", "title": "Ready to serve", "dot": "bg-emerald-500", "orders": [o for o in orders if o.status == "READY"]},
    ]
    return render(request, "dashboard/kitchen_home.html", {"columns": columns, "restaurant": restaurant, "total": len(orders)})


@login_required
def waiter_dashboard(request):
    if request.user.role not in ["WAITER", "RESTAURANT_ADMIN", "MANAGER", "SUPERADMIN"]:
        return redirect("dashboard")
    restaurant = get_current_restaurant(request.user)
    active = list(
        Order.objects.filter(restaurant=restaurant, payment_status=False)
        .exclude(status__in=["COMPLETED", "CANCELLED", "PAID"])
        .select_related("table")
        .prefetch_related("items__food_item")
        .order_by("-updated_at")
    )
    for o in active:
        o.item_count = sum(i.quantity for i in o.items.all())
    return render(
        request,
        "dashboard/waiter_dashboard.html",
        {
            "ready_orders": [o for o in active if o.status == "READY"],
            "bill_orders": [o for o in active if o.bill_requested],
            "orders": active,
            "restaurant": restaurant,
            "free_tables": Table.objects.filter(restaurant=restaurant).exclude(pk__in=[o.table_id for o in active]).count(),
        },
    )


STATUS_MESSAGES = {
    "RECEIVED": "moved back to New",
    "PREPARING": "is cooking",
    "READY": "is ready to serve",
    "SERVED": "served",
    "CANCELLED": "cancelled",
}


@login_required
def update_order_status(request, order_id, new_status):
    order = get_object_or_404(Order, order_id=order_id, restaurant=get_current_restaurant(request.user))
    if new_status not in STATUS_MESSAGES:
        raise Http404("Unknown status")
    previous = order.status
    if new_status == "READY":
        for item in order.items.all():
            item.quantity_cooked = item.quantity
            item.is_prepared = True
            item.save(update_fields=["quantity_cooked", "is_prepared"])
    order.status = new_status
    order.save()
    label = f"Table {order.table.table_number}" if order.table else f"#{order.order_id}"
    message = f"{label} {STATUS_MESSAGES[new_status]}"
    if is_fetch(request):
        undo = reverse("update_order_status", args=[order.order_id, previous]) if previous in STATUS_MESSAGES else None
        return JsonResponse({"ok": True, "status": new_status, "message": message, "undo_url": undo})
    messages.success(request, message)
    return redirect(request.META.get("HTTP_REFERER") or "dashboard")


# ==========================================
# BILLING & PAYMENTS
# ==========================================


@login_required
def generate_bill(request, order_id):
    order = get_object_or_404(Order, order_id=order_id, restaurant=get_current_restaurant(request.user))
    items = order.items.select_related("food_item")
    subtotal = sum(i.price * i.quantity for i in items)
    return render(
        request,
        "dashboard/bill_page.html",
        {"order": order, "items": items, "subtotal": subtotal, "tax_amount": (subtotal * TAX_RATE).quantize(Decimal("0.01"))},
    )


@login_required
def complete_payment(request, order_id):
    if request.method != "POST":
        return redirect("waiter_dashboard")
    order = get_object_or_404(Order, order_id=order_id, restaurant=get_current_restaurant(request.user))
    method = request.POST.get("payment_method") or "CASH"
    order.payment_status = True
    order.status = "COMPLETED"
    order.bill_requested = False
    order.payment_method = method
    if method == "CASH":
        order.transaction_id = f"CASH-{order.pk}"
        order.payer_name = "Walk-in Customer"
    else:
        txn = (request.POST.get("txn_id") or "").strip()
        order.transaction_id = txn or f"TXN-{order.pk}"
        order.payer_name = (request.POST.get("payer_name") or "").strip() or "Table guest"
    order.save()
    return redirect("order_success", order_id=order.order_id)


@login_required
def upi_qr(request, order_id):
    """PNG UPI QR with the bill amount pre-filled, generated locally (no third-party QR service)."""
    order = get_object_or_404(Order, order_id=order_id, restaurant=get_current_restaurant(request.user))
    if not order.restaurant.upi_id:
        raise Http404("No UPI ID configured")
    params = urlencode({
        "pa": order.restaurant.upi_id, "pn": order.restaurant.name,
        "am": f"{order.total_amount:.2f}", "cu": "INR", "tn": f"Order {order.order_id}",
    })
    img = qrcode.make(f"upi://pay?{params}", border=1)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return HttpResponse(buf.getvalue(), content_type="image/png")


@login_required
def start_payment(request, order_id):
    order = get_object_or_404(Order, order_id=order_id, restaurant=get_current_restaurant(request.user))
    restaurant = order.restaurant
    if not restaurant.razorpay_key_id or not restaurant.razorpay_key_secret:
        return JsonResponse({"status": "error", "message": "Online payment is not set up for this restaurant."})
    client = razorpay.Client(auth=(restaurant.razorpay_key_id, restaurant.razorpay_key_secret))
    amount_in_paise = int(order.total_amount * 100)
    try:
        rp_order = client.order.create({"amount": amount_in_paise, "currency": "INR", "payment_capture": "1"})
        return JsonResponse({
            "razorpay_order_id": rp_order["id"], "amount": amount_in_paise, "key_id": restaurant.razorpay_key_id,
            "order_id": order.order_id, "email": request.user.email or "guest@pos.com", "contact": "9999999999",
        })
    except Exception as e:  # noqa: BLE001 - surface gateway errors to the cashier
        return JsonResponse({"status": "error", "message": str(e)})


@csrf_exempt
def verify_payment(request):
    if request.method != "POST":
        return JsonResponse({"status": "failed"})
    try:
        data = json.loads(request.body)
        order = Order.objects.get(order_id=data["custom_order_id"])
        restaurant = order.restaurant
        client = razorpay.Client(auth=(restaurant.razorpay_key_id, restaurant.razorpay_key_secret))
        client.utility.verify_payment_signature({
            "razorpay_order_id": data["razorpay_order_id"],
            "razorpay_payment_id": data["razorpay_payment_id"],
            "razorpay_signature": data["razorpay_signature"],
        })
        details = client.payment.fetch(data["razorpay_payment_id"])
        method = details.get("method", "ONLINE").upper()
        if method == "UPI":
            order.payer_name = details.get("vpa", "UPI User")
        else:
            order.payer_name = f"{method} - {details.get('card', {}).get('network', 'Bank')}"
        acq = details.get("acquirer_data", {})
        order.transaction_id = acq.get("rrn") or acq.get("upi_transaction_id") or data["razorpay_payment_id"]
        order.payment_status = True
        order.status = "COMPLETED"
        order.bill_requested = False
        order.payment_method = method
        order.save()
        return JsonResponse({"status": "success", "redirect": reverse("order_success", args=[order.order_id])})
    except Exception as e:  # noqa: BLE001
        return JsonResponse({"status": "failed", "message": str(e)})


# ==========================================
# SUPER ADMIN REPORTS
# ==========================================


def _superadmin_restaurant(request, pk):
    if request.user.role != "SUPERADMIN":
        return None
    return get_object_or_404(Restaurant, pk=pk)


def _date_filtered(request, qs):
    start, end = request.GET.get("start_date"), request.GET.get("end_date")
    if start and end:
        qs = qs.filter(created_at__date__range=[start, end])
    return qs, start, end


@login_required
def super_restaurant_detail(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    orders = Order.objects.filter(restaurant=restaurant)
    key_users = list(User.objects.filter(restaurant=restaurant, role__in=["RESTAURANT_ADMIN", "MANAGER"]))
    if restaurant.owner not in key_users:
        key_users = list(chain([restaurant.owner], key_users))
    context = {
        "restaurant": restaurant,
        "key_users": key_users,
        "total_staff": restaurant.staff_members.count(),
        "total_revenue": orders.filter(payment_status=True).aggregate(s=Sum("total_amount"))["s"] or 0,
        "total_orders": orders.count(),
        "total_menu_items": MenuItem.objects.filter(category__restaurant=restaurant).count(),
        "total_tables": restaurant.tables.count(),
        "recent_orders": orders.select_related("table").order_by("-created_at")[:8],
        "last_order": orders.aggregate(m=Max("created_at"))["m"],
    }
    return render(request, "dashboard/super_restaurant_detail.html", context)


@login_required
def super_revenue_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    orders, start, end = _date_filtered(request, Order.objects.filter(restaurant=restaurant, payment_status=True).order_by("-created_at"))
    total = orders.aggregate(s=Sum("total_amount"))["s"] or 0
    page_obj = Paginator(orders, 20).get_page(request.GET.get("page"))
    return render(request, "dashboard/reports/revenue.html",
                  {"restaurant": restaurant, "page_obj": page_obj, "start_date": start, "end_date": end, "total": total, "count": orders.count()})


@login_required
def super_orders_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    orders, start, end = _date_filtered(
        request, Order.objects.filter(restaurant=restaurant).select_related("table").prefetch_related("items__food_item").order_by("-created_at")
    )
    page_obj = Paginator(orders, 20).get_page(request.GET.get("page"))
    return render(request, "dashboard/reports/orders.html",
                  {"restaurant": restaurant, "page_obj": page_obj, "start_date": start, "end_date": end, "count": orders.count()})


@login_required
def super_security_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    key_users = list(User.objects.filter(restaurant=restaurant, role__in=["RESTAURANT_ADMIN", "MANAGER"]))
    if restaurant.owner not in key_users:
        key_users = list(chain([restaurant.owner], key_users))
    return render(request, "dashboard/reports/security.html", {
        "restaurant": restaurant, "users": key_users,
        "waiter_count": User.objects.filter(restaurant=restaurant, role="WAITER").count(),
        "kitchen_count": User.objects.filter(restaurant=restaurant, role="KITCHEN").count(),
    })


@login_required
def super_staff_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    role = request.GET.get("role")
    staff = restaurant.staff_members.all()
    if role:
        staff = staff.filter(role=role)
    return render(request, "dashboard/reports/staff.html", {
        "restaurant": restaurant, "staff": staff.order_by("role", "-date_joined"), "current_role": role,
        "page_title": {"WAITER": "Waiters", "KITCHEN": "Kitchen staff", "MANAGER": "Managers"}.get(role, "All staff"),
    })


@login_required
def super_menu_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    items = MenuItem.objects.filter(category__restaurant=restaurant).select_related("category").order_by("category__name", "name")
    page_obj = Paginator(items, 24).get_page(request.GET.get("page"))
    return render(request, "dashboard/reports/menu.html", {"restaurant": restaurant, "page_obj": page_obj})


@login_required
def super_tables_report(request, pk):
    restaurant = _superadmin_restaurant(request, pk)
    if not restaurant:
        return redirect("dashboard")
    tables = Table.objects.filter(restaurant=restaurant).order_by("id")
    return render(request, "dashboard/reports/tables.html", {"restaurant": restaurant, "tables": tables})
