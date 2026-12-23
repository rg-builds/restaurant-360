"""Populate a realistic demo restaurant for sales pitches.

    python manage.py seed_demo            # create demo data (idempotent: skips if it exists)
    python manage.py seed_demo --reset    # wipe the demo restaurant and rebuild it

All demo logins use the password given by --password (default: demo1234).
"""

import random
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw, ImageFont

from accounts.models import User
from restaurants.models import (
    AddOnGroup,
    AddOnOption,
    Category,
    MenuItem,
    Order,
    OrderItem,
    Restaurant,
    Table,
)

RESTAURANT_NAME = "Spice Route Kitchen"

# category -> (tile colour, [(name, description, price, is_veg, prep_minutes, addon groups)])
MENU = {
    "Starters": ("#F59E0B", [
        ("Paneer Tikka", "Cottage cheese marinated in yoghurt and spices, char-grilled in the tandoor.", 289, True, 15, ["spice", "extras"]),
        ("Hara Bhara Kebab", "Spinach, peas and potato patties, crisp outside and soft inside.", 229, True, 12, ["spice"]),
        ("Chicken 65", "South-Indian style fried chicken with curry leaves and red chilli.", 319, False, 15, ["spice"]),
        ("Tandoori Chicken (Half)", "Bone-in chicken, overnight marinade, smoky tandoor finish.", 349, False, 20, ["spice", "extras"]),
    ]),
    "Main Course": ("#DC2626", [
        ("Dal Makhani", "Black lentils slow-cooked overnight with butter and cream.", 259, True, 10, ["extras"]),
        ("Paneer Butter Masala", "Soft paneer in a rich tomato and cashew gravy.", 299, True, 15, ["spice", "extras"]),
        ("Butter Chicken", "Tandoori chicken simmered in a velvety makhani gravy.", 379, False, 18, ["spice", "extras"]),
        ("Hyderabadi Veg Biryani", "Fragrant basmati layered with vegetables and saffron, served with raita.", 279, True, 20, ["spice"]),
        ("Chicken Dum Biryani", "Slow-cooked dum biryani with tender chicken and caramelised onions.", 349, False, 25, ["spice"]),
    ]),
    "Breads": ("#D97706", [
        ("Butter Naan", "Leavened bread from the tandoor, brushed with butter.", 59, True, 5, []),
        ("Garlic Naan", "Naan topped with garlic and coriander.", 79, True, 5, []),
        ("Laccha Paratha", "Flaky layered whole-wheat paratha.", 69, True, 6, []),
    ]),
    "Beverages": ("#0EA5E9", [
        ("Masala Chaas", "Spiced buttermilk with roasted cumin.", 79, True, 3, []),
        ("Sweet Lassi", "Thick churned yoghurt drink.", 109, True, 3, ["size"]),
        ("Fresh Lime Soda", "Sweet, salted or mixed.", 89, True, 3, ["size"]),
        ("Masala Chai", "Ginger and cardamom tea.", 49, True, 4, []),
    ]),
    "Desserts": ("#DB2777", [
        ("Gulab Jamun (2 pcs)", "Warm milk dumplings in rose-cardamom syrup.", 119, True, 5, []),
        ("Rasmalai", "Soft chenna discs in saffron milk.", 139, True, 5, []),
        ("Kulfi Falooda", "Malai kulfi with vermicelli, basil seeds and rose syrup.", 169, True, 5, []),
    ]),
}

ADDONS = {
    "spice": ("Spice level", True, False, [("Mild", 0), ("Medium", 0), ("Hot", 0)]),
    "extras": ("Add extras", False, True, [("Extra butter", 30), ("Extra cheese", 40), ("Extra gravy", 50)]),
    "size": ("Size", True, False, [("Regular", 0), ("Large", 40)]),
}

STAFF = [
    # username, first, last, role
    ("manager", "Neha", "Kapoor", "MANAGER"),
    ("waiter", "Ravi", "Kumar", "WAITER"),
    ("waiter2", "Sana", "Ali", "WAITER"),
    ("kitchen", "Arjun", "Singh", "KITCHEN"),
    ("kitchen2", "Meena", "Iyer", "KITCHEN"),
]


def _font(size):
    for path in (
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/Library/Fonts/Arial Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except OSError:
            continue
    return ImageFont.load_default()


def make_tile(title, colour, size=(600, 450)):
    """A simple branded placeholder photo; owners replace these with real photos."""
    img = Image.new("RGB", size, colour)
    draw = ImageDraw.Draw(img)
    # soft diagonal bands for texture
    w, h = size
    for k in range(-h, w, 60):
        draw.line([(k, 0), (k + h, h)], fill=_shade(colour, 0.08), width=24)
    draw.ellipse([w * 0.18, h * 0.12, w * 0.82, h * 0.88], fill=_shade(colour, -0.10))
    font = _font(44)
    words, lines, line = title.split(), [], ""
    for word in words:
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) > w * 0.6 and line:
            lines.append(line)
            line = word
        else:
            line = trial
    lines.append(line)
    total_h = len(lines) * 54
    y = (h - total_h) / 2
    for ln in lines:
        tw = draw.textlength(ln, font=font)
        draw.text(((w - tw) / 2, y), ln, font=font, fill="white")
        y += 54
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return ContentFile(buf.getvalue())


def _shade(hex_colour, amount):
    hex_colour = hex_colour.lstrip("#")
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (0, 2, 4))
    if amount >= 0:
        r, g, b = (int(c + (255 - c) * amount) for c in (r, g, b))
    else:
        r, g, b = (int(c * (1 + amount)) for c in (r, g, b))
    return (r, g, b)


class Command(BaseCommand):
    help = "Create a fully populated demo restaurant (menu, tables, staff, orders) for pitching."

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="Delete the demo restaurant first.")
        parser.add_argument("--password", default="demo1234")

    @transaction.atomic
    def handle(self, *args, **opts):
        password = opts["password"]
        rnd = random.Random(42)

        if opts["reset"]:
            Restaurant.objects.filter(name=RESTAURANT_NAME).delete()
            User.objects.filter(username__in=["owner"] + [s[0] for s in STAFF]).delete()

        if Restaurant.objects.filter(name=RESTAURANT_NAME).exists():
            self.stdout.write("Demo restaurant already exists. Use --reset to rebuild it.")
            return

        # --- platform super admin (you, the SaaS operator) ---
        admin, created = User.objects.get_or_create(
            username="admin",
            defaults=dict(role="SUPERADMIN", is_staff=True, is_superuser=True, first_name="Platform", last_name="Admin"),
        )
        if created:
            admin.set_password(password)
            admin.save()

        # --- restaurant owner + restaurant ---
        owner = User.objects.create(
            username="owner", first_name="Vikram", last_name="Mehta", role="RESTAURANT_ADMIN",
            email="owner@spiceroute.example", phone_number="9876500000",
        )
        owner.set_password(password)
        owner.save()

        restaurant = Restaurant.objects.create(
            owner=owner,
            name=RESTAURANT_NAME,
            address="12, Food Street, Indiranagar, Bengaluru 560038",
            phone="080-4000-1234",
            upi_id="spiceroute@upi",
            slug="spiceroute-demo",
        )

        for username, first, last, role in STAFF:
            u = User.objects.create(
                username=username, first_name=first, last_name=last, role=role, restaurant=restaurant,
                phone_number=f"98{rnd.randint(10000000, 99999999)}",
            )
            u.set_password(password)
            u.save()

        # --- add-ons ---
        groups = {}
        for key, (name, required, multiple, options) in ADDONS.items():
            g = AddOnGroup.objects.create(restaurant=restaurant, name=name, is_required=required, is_multiple=multiple)
            for opt_name, price in options:
                AddOnOption.objects.create(group=g, name=opt_name, price=price)
            groups[key] = g

        # --- menu ---
        items = []
        for cat_name, (colour, dishes) in MENU.items():
            cat = Category.objects.create(restaurant=restaurant, name=cat_name)
            cat.image.save(f"{cat_name.lower().replace(' ', '_')}.jpg", make_tile(cat_name, colour), save=True)
            for name, desc, price, veg, prep, addon_keys in dishes:
                item = MenuItem(
                    category=cat, name=name, description=desc, price=Decimal(price),
                    is_veg=veg, preparation_time=prep,
                )
                slug = "".join(c for c in name.lower() if c.isalnum() or c == " ").replace(" ", "_")
                item.image.save(f"{slug}.jpg", make_tile(name, colour), save=True)
                item.addon_groups.set([groups[k] for k in addon_keys])
                items.append(item)

        # --- tables (QR codes are generated on save) ---
        tables = [Table.objects.create(restaurant=restaurant, table_number=f"T{n}") for n in range(1, 11)]

        # --- order history: last 21 days of paid orders ---
        now = timezone.now()
        methods = ["CASH", "QR_SCAN", "UPI", "CARD"]
        for days_ago in range(21, 0, -1):
            weekend = (now - timedelta(days=days_ago)).weekday() >= 4
            for _ in range(rnd.randint(14, 22) if weekend else rnd.randint(8, 14)):
                created = (now - timedelta(days=days_ago)).replace(
                    hour=rnd.choice([12, 13, 13, 14, 19, 20, 20, 21, 22]), minute=rnd.randint(0, 59)
                )
                self._make_order(restaurant, rnd.choice(tables), items, rnd, created, paid=True,
                                 method=rnd.choice(methods))

        # --- today: some paid, some live in each stage of the pipeline ---
        today_base = now - timedelta(hours=3)
        for i in range(9):
            self._make_order(restaurant, tables[i % 10], items, rnd, today_base + timedelta(minutes=i * 12),
                             paid=True, method=rnd.choice(methods))
        live = [("RECEIVED", tables[0]), ("RECEIVED", tables[3]), ("PREPARING", tables[5]),
                ("PREPARING", tables[6]), ("READY", tables[8]), ("SERVED", tables[9])]
        for idx, (status, table) in enumerate(live):
            self._make_order(restaurant, table, items, rnd, now - timedelta(minutes=30 - idx * 4),
                             paid=False, status=status)

        self.stdout.write(self.style.SUCCESS(
            f"\nDemo ready: {RESTAURANT_NAME}\n"
            f"  {len(items)} dishes, {len(tables)} tables, {Order.objects.filter(restaurant=restaurant).count()} orders\n\n"
            f"  Logins (password: {password})\n"
            f"    admin    - platform super admin (all restaurants)\n"
            f"    owner    - restaurant owner dashboard\n"
            f"    manager  - manager\n"
            f"    kitchen  - kitchen display\n"
            f"    waiter   - waiter / billing\n\n"
            f"  Guest menu (Table T1): /menu/{restaurant.slug}/{tables[0].unique_id}/\n"
        ))

    def _make_order(self, restaurant, table, items, rnd, created, paid, method=None, status=None):
        order = Order.objects.create(restaurant=restaurant, table=table, status=status or "COMPLETED",
                                     payment_status=paid)
        subtotal = Decimal(0)
        for item in rnd.sample(items, rnd.randint(2, 5)):
            qty = rnd.choice([1, 1, 1, 2, 2, 3])
            addons = []
            price = item.price
            for g in item.addon_groups.all():
                opts = list(g.options.all())
                if g.is_required or rnd.random() < 0.3:
                    o = rnd.choice(opts)
                    addons.append(o.name)
                    price += o.price
            OrderItem.objects.create(
                order=order, food_item=item, quantity=qty, price=price, customizations=addons,
                quantity_cooked=qty if (paid or status in ("READY", "SERVED")) else 0,
                is_prepared=paid or status in ("READY", "SERVED"),
            )
            subtotal += price * qty
        total = (subtotal * Decimal("1.05")).quantize(Decimal("0.01"))
        fields = dict(total_amount=total, created_at=created)
        if paid:
            fields.update(payment_method=method, transaction_id=f"{method}-{order.pk}",
                          payer_name="Walk-in Customer" if method == "CASH" else "Guest")
        # bypass auto_now / auto_now_add so history lands on the right dates
        Order.objects.filter(pk=order.pk).update(updated_at=created, **fields)
        OrderItem.objects.filter(order=order).update(created_at=created)
