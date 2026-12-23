from decimal import Decimal, InvalidOperation

from django import template
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from .icon_data import ICONS

register = template.Library()


@register.filter
def get_item(dictionary, key):
    return dictionary.get(str(key))


@register.simple_tag
def icon(name, css="size-5", stroke="2"):
    """Inline Lucide icon: {% icon 'flame' 'size-4 text-brand-600' %}"""
    inner = ICONS.get(name)
    if inner is None:
        return ""
    return mark_safe(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
        f'stroke="currentColor" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round" class="{css}" aria-hidden="true">{inner}</svg>'
    )


def _indian_group(int_part: str) -> str:
    if len(int_part) <= 3:
        return int_part
    head, tail = int_part[:-3], int_part[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join(groups) + "," + tail


@register.filter
def inr(value, decimals=0):
    """Indian rupee formatting: 123456.5 -> ₹1,23,457 ; |inr:2 -> ₹1,23,456.50"""
    try:
        d = Decimal(str(value or 0))
    except (InvalidOperation, ValueError):
        return value
    decimals = int(decimals)
    q = Decimal(1).scaleb(-decimals) if decimals else Decimal(1)
    d = d.quantize(q)
    sign = "-" if d < 0 else ""
    s = f"{abs(d):.{decimals}f}"
    int_part, _, frac = s.partition(".")
    out = _indian_group(int_part)
    return f"{sign}₹{out}" + (f".{frac}" if decimals else "")


@register.filter
def inr2(value):
    return inr(value, 2)


STATUS_STYLE = {
    "RECEIVED": ("badge-red", "New"),
    "PREPARING": ("badge-amber", "Cooking"),
    "READY": ("badge-green", "Ready"),
    "SERVED": ("badge-blue", "Served"),
    "PAID": ("badge-gray", "Paid"),
    "COMPLETED": ("badge-gray", "Paid"),
    "CANCELLED": ("badge-gray", "Cancelled"),
}


@register.simple_tag
def status_badge(status):
    css, label = STATUS_STYLE.get(status, ("badge-gray", status.title() if status else "-"))
    return format_html('<span class="badge {}">{}</span>', css, label)


@register.simple_tag
def food_mark(is_veg, size="size-4"):
    """Indian veg / non-veg symbol (square with dot / triangle)."""
    if is_veg:
        return format_html(
            '<span class="food-mark veg {}" title="Veg" aria-label="Veg"><span></span></span>', size
        )
    return format_html(
        '<span class="food-mark nonveg {}" title="Non-veg" aria-label="Non-veg"><span></span></span>', size
    )


@register.filter
def initials(user_or_name):
    name = getattr(user_or_name, "get_full_name", None)
    name = name() if callable(name) else str(user_or_name or "")
    if not name.strip():
        name = getattr(user_or_name, "username", "") or "?"
    parts = name.split()
    return "".join(p[0] for p in parts[:2]).upper()


@register.filter
def add_class(field, css):
    return field.as_widget(attrs={"class": f"{field.field.widget.attrs.get('class', '')} {css}".strip()})


@register.filter
def mul(value, arg):
    try:
        return Decimal(str(value)) * Decimal(str(arg))
    except (InvalidOperation, ValueError):
        return ""
