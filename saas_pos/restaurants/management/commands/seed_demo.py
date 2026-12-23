"""Populate a realistic demo restaurant for sales pitches.

    python manage.py seed_demo            # create demo data (idempotent: skips if it exists)
    python manage.py seed_demo --reset    # wipe the demo restaurant and rebuild it

All demo logins use the password given by --password (default: demo1234).
"""

import os
import random
from datetime import timedelta
from decimal import Decimal
from io import BytesIO

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from PIL import Image, ImageDraw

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


# dish -> (style, main colour). Used to draw a simple top-down plate illustration.
DISH_ART = {
    "Paneer Tikka": ("chunks", "#F08A24"), "Hara Bhara Kebab": ("patties", "#4E8B2E"),
    "Chicken 65": ("chunks", "#C8361B"), "Tandoori Chicken (Half)": ("leg", "#C2410C"),
    "Dal Makhani": ("curry", "#6B3A1E"), "Paneer Butter Masala": ("curry", "#E0631F"),
    "Butter Chicken": ("curry", "#D9531E"), "Hyderabadi Veg Biryani": ("rice", "#F2B53A"),
    "Chicken Dum Biryani": ("rice", "#E59E2C"), "Butter Naan": ("bread", "#E9C48A"),
    "Garlic Naan": ("bread", "#E2BB7C"), "Laccha Paratha": ("paratha", "#D9A45E"),
    "Masala Chaas": ("drink", "#EEF0E2"), "Sweet Lassi": ("drink", "#FFF6E0"),
    "Fresh Lime Soda": ("drink", "#D8F0B8"), "Masala Chai": ("chai", "#B07848"),
    "Gulab Jamun (2 pcs)": ("balls", "#5A2612"), "Rasmalai": ("discs", "#F7E6C4"),
    "Kulfi Falooda": ("falooda", "#F3B6C2"),
}


def _hex(c):
    c = c.lstrip("#")
    return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))


def _mix(c, other, t):
    a, b = _hex(c) if isinstance(c, str) else c, _hex(other) if isinstance(other, str) else other
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def make_dish(name, fallback_colour="#F08A24", size=600):
    """Top-down 'food photo' illustration: tabletop, plate and a stylised dish. No text."""
    from PIL import ImageFilter

    rnd = random.Random(name)
    style, col = DISH_ART.get(name, ("curry", fallback_colour))
    S = size * 2  # supersample for smooth edges
    bg_top, bg_bot = _hex("#F4E6D4"), _hex("#E6CBAE")
    img = Image.new("RGB", (S, S), bg_top)
    d = ImageDraw.Draw(img)
    for y in range(S):  # tabletop gradient
        d.line([(0, y), (S, y)], fill=_mix(bg_top, bg_bot, y / S))
    for k in range(-S, S, 90):  # faint linen weave
        d.line([(k, 0), (k + S, S)], fill=_mix(bg_top, bg_bot, 0.55), width=3)

    cx, cy, R = S // 2, S // 2 + 10, int(S * 0.40)
    shadow = Image.new("L", (S, S), 0)
    ImageDraw.Draw(shadow).ellipse([cx - R + 20, cy - R + 40, cx + R + 20, cy + R + 40], fill=110)
    shadow = shadow.filter(ImageFilter.GaussianBlur(40))
    img.paste(Image.new("RGB", (S, S), _mix(bg_bot, (60, 40, 25), 0.5)), (0, 0), shadow)
    d = ImageDraw.Draw(img)

    deep = style in ("curry", "balls", "discs", "chai", "falooda", "drink")
    plate = (252, 250, 246)
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=plate)
    d.ellipse([cx - R, cy - R, cx + R, cy + R], outline=(226, 220, 210), width=6)
    inner = int(R * (0.78 if deep else 0.86))
    d.ellipse([cx - inner, cy - inner, cx + inner, cy + inner], outline=(236, 231, 222), width=4)

    def blob(x, y, r, fill, squash=1.0):
        d.ellipse([x - r, y - r * squash, x + r, y + r * squash], fill=fill)

    green = (74, 140, 52)
    if style in ("curry", "balls", "discs", "falooda", "chai", "drink"):
        rr = int(R * 0.70)
        if style == "drink":
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(210, 225, 230), outline=(190, 205, 212), width=8)
            rr2 = rr - 26
            blob(cx, cy, rr2, _hex(col))
            for _ in range(4):
                x, y, w = cx + rnd.randint(-rr2 // 2, rr2 // 3), cy + rnd.randint(-rr2 // 2, rr2 // 3), rnd.randint(46, 64)
                d.rounded_rectangle([x, y, x + w, y + w], radius=10, fill=(240, 250, 252), outline=(214, 232, 238), width=3)
            if "Lime" in name:
                blob(cx - rr2 // 3, cy - rr2 // 3, 56, (180, 214, 70)); blob(cx - rr2 // 3, cy - rr2 // 3, 40, (226, 240, 160))
            if "Chaas" in name:
                for _ in range(14):
                    blob(cx + rnd.randint(-rr2 + 30, rr2 - 30), cy + rnd.randint(-rr2 + 30, rr2 - 30), 7, green)
            d.line([(cx + rr2 // 2, cy - rr2 // 2), (cx + rr + 90, cy - rr - 90)], fill=(232, 67, 15), width=22)
        else:
            d.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], fill=(250, 246, 240), outline=(140, 120, 100), width=10)
            rr2 = rr - 22
            base = _hex(col) if style != "balls" else (232, 180, 110)
            if style == "discs":
                base = (250, 226, 170)
            blob(cx, cy, rr2, base)
            if style == "curry":
                d.arc([cx - rr2 // 2, cy - rr2 // 2, cx + rr2 // 2, cy + rr2 // 2], 200, 520, fill=(255, 246, 228), width=18)
                for _ in range(16):
                    blob(cx + rnd.randint(-rr2 + 40, rr2 - 40), cy + rnd.randint(-rr2 + 40, rr2 - 40), rnd.randint(8, 13), green)
                if "Paneer" in name:
                    for _ in range(7):
                        x, y = cx + rnd.randint(-rr2 // 2, rr2 // 2), cy + rnd.randint(-rr2 // 2, rr2 // 2)
                        d.rounded_rectangle([x, y, x + 54, y + 54], radius=10, fill=(255, 246, 224))
                if "Chicken" in name:
                    for _ in range(7):
                        blob(cx + rnd.randint(-rr2 // 2, rr2 // 2), cy + rnd.randint(-rr2 // 2, rr2 // 2), 34, _mix(col, (120, 40, 10), 0.35))
            elif style == "balls":
                for dx, dy in ((-80, -20), (80, 20)):
                    blob(cx + dx, cy + dy, 92, _hex(col)); blob(cx + dx - 28, cy + dy - 30, 20, _mix(col, (255, 255, 255), 0.25))
                for _ in range(10):
                    blob(cx + rnd.randint(-160, 160), cy + rnd.randint(-160, 160), 7, (126, 160, 60))
            elif style == "discs":
                for dx, dy in ((-90, -40), (70, -60), (0, 90)):
                    blob(cx + dx, cy + dy, 86, (255, 250, 238), 0.85)
                for _ in range(26):
                    blob(cx + rnd.randint(-rr2 + 30, rr2 - 30), cy + rnd.randint(-rr2 + 30, rr2 - 30), 6, (226, 120, 20))
                for _ in range(12):
                    blob(cx + rnd.randint(-rr2 + 40, rr2 - 40), cy + rnd.randint(-rr2 + 40, rr2 - 40), 9, (130, 170, 70))
            elif style == "falooda":
                blob(cx, cy, rr2, (250, 214, 222))
                for _ in range(40):
                    x, y = cx + rnd.randint(-rr2 + 30, rr2 - 30), cy + rnd.randint(-rr2 + 30, rr2 - 30)
                    d.arc([x - 30, y - 18, x + 30, y + 18], rnd.randint(0, 180), rnd.randint(200, 360), fill=(255, 250, 240), width=5)
                blob(cx + 30, cy - 20, 110, (246, 238, 214)); blob(cx + 30, cy - 20, 80, (240, 226, 190))
                for _ in range(30):
                    blob(cx + rnd.randint(-rr2 + 30, rr2 - 30), cy + rnd.randint(-rr2 + 30, rr2 - 30), 5, (40, 40, 40))
            elif style == "chai":
                blob(cx, cy, rr2, _hex(col)); blob(cx - 40, cy - 40, rr2 // 3, _mix(col, (255, 240, 220), 0.4))
                d.arc([cx + rr - 20, cy - 60, cx + rr + 110, cy + 60], 270, 90, fill=(250, 246, 240), width=26)
    elif style == "rice":
        for _ in range(900):
            r = rnd.randint(int(R * 0.05), int(R * 0.72))
            import math
            a = rnd.random() * 6.283
            x, y = cx + int(r * math.cos(a)), cy + int(r * math.sin(a))
            fill = rnd.choice([_hex(col), (255, 248, 230), (255, 252, 240), _mix(col, (200, 90, 10), 0.3)])
            d.ellipse([x - 13, y - 5, x + 13, y + 5], fill=fill)
        for _ in range(16):
            blob(cx + rnd.randint(-R // 2, R // 2), cy + rnd.randint(-R // 2, R // 2), rnd.randint(9, 14), green)
        for _ in range(6):
            blob(cx + rnd.randint(-R // 2, R // 2), cy + rnd.randint(-R // 2, R // 2), 22, (120, 60, 30))
    elif style in ("bread", "paratha"):
        for i, (dx, dy, rot) in enumerate(((-60, -40, 0), (50, 30, 1))):
            w, h = int(R * 0.62), int(R * 0.42)
            layer = Image.new("RGBA", (w * 2 + 40, h * 2 + 40), (0, 0, 0, 0))
            ld = ImageDraw.Draw(layer)
            ld.ellipse([20, 20, 20 + w * 2, 20 + h * 2], fill=_hex(col) + (255,), outline=_mix(col, (120, 70, 20), 0.4) + (255,), width=6)
            for _ in range(22):
                x, y = rnd.randint(60, w * 2 - 40), rnd.randint(60, h * 2 - 40)
                ld.ellipse([x - 14, y - 10, x + 14, y + 10], fill=_mix(col, (110, 60, 20), 0.55) + (255,))
            if style == "paratha":
                for k in range(4):
                    ld.ellipse([20 + k * 30, 20 + k * 22, 20 + w * 2 - k * 30, 20 + h * 2 - k * 22], outline=_mix(col, (150, 90, 30), 0.4) + (255,), width=4)
            if "Garlic" in name:
                for _ in range(30):
                    x, y = rnd.randint(60, w * 2 - 40), rnd.randint(60, h * 2 - 40)
                    ld.ellipse([x - 6, y - 6, x + 6, y + 6], fill=green + (255,))
            layer = layer.rotate(25 if rot else -15, expand=True, resample=Image.BICUBIC)
            img.paste(layer, (cx + dx - layer.width // 2, cy + dy - layer.height // 2), layer)
        d = ImageDraw.Draw(img)
    else:  # chunks / patties / leg (dry starters)
        for _ in range(5):  # onion rings
            x, y, r = cx + rnd.randint(-R // 2, R // 2), cy + rnd.randint(-R // 2, R // 2), rnd.randint(40, 60)
            d.ellipse([x - r, y - r, x + r, y + r], outline=(214, 120, 160), width=8)
        pieces = 4 if style == "leg" else 7
        for _ in range(pieces):
            x, y = cx + rnd.randint(-R // 2, R // 2), cy + rnd.randint(-R // 2, R // 2)
            c = _mix(col, (rnd.randint(90, 140), 30, 10), rnd.random() * 0.35)
            if style == "patties":
                blob(x, y, 70, c, 0.8); blob(x - 18, y - 16, 18, _mix(col, (255, 255, 255), 0.25))
            elif style == "leg":
                d.ellipse([x - 110, y - 64, x + 70, y + 64], fill=c); d.line([(x + 50, y), (x + 140, y + 30)], fill=(250, 240, 220), width=26)
            else:
                d.rounded_rectangle([x - 52, y - 46, x + 52, y + 46], radius=20, fill=c)
            for _ in range(5):
                blob(x + rnd.randint(-40, 40), y + rnd.randint(-30, 30), 9, (70, 30, 15))
        blob(cx + R // 2, cy - R // 2 + 20, 64, (246, 224, 70)); blob(cx + R // 2, cy - R // 2 + 20, 46, (252, 244, 160))
        for _ in range(14):
            blob(cx + rnd.randint(-R + 60, R - 60), cy + rnd.randint(-R + 60, R - 60), 10, green)

    img = img.resize((size, size), Image.LANCZOS)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=86, optimize=True)
    return ContentFile(buf.getvalue())


def make_tile(title, colour, size=(600, 450)):
    """Category cover: simple colour field (categories show as chips in the new UI)."""
    img = Image.new("RGB", size, colour)
    buf = BytesIO()
    img.save(buf, format="JPEG", quality=80)
    return ContentFile(buf.getvalue())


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
        # On a public server, DEMO_ADMIN_PASSWORD keeps the platform admin private.
        admin_password = os.environ.get("DEMO_ADMIN_PASSWORD")
        if created or admin_password:
            admin.set_password(admin_password or password)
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
                item.image.save(f"{slug}.jpg", make_dish(name, colour), save=True)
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
