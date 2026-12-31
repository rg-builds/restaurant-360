"""Voice waiter: a speech-driven ordering agent for a table.

The browser does speech-to-text and text-to-speech (Web Speech API), so the server only sees text turns.
Each turn runs a small tool-calling loop against an LLM. The tools edit the same session cart the
tap-to-order menu uses, and `place_order` sends it to the kitchen display through create_order_from_cart.

LLM provider is chosen by env:
  VOICE_LLM_PROVIDER=bedrock  (default) uses AWS Bedrock Converse. VOICE_MODEL_ID, AWS_REGION, and either
                              AWS_BEARER_TOKEN_BEDROCK or normal AWS credentials.
  VOICE_LLM_PROVIDER=openai   any OpenAI-compatible /chat/completions endpoint. VOICE_OPENAI_BASE_URL,
                              VOICE_OPENAI_API_KEY, VOICE_MODEL_ID.
"""
import json
import logging
import os
import time
from decimal import Decimal

import requests
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_POST

from .models import AddOnOption, Category, MenuItem, Table
from .views import TAX_RATE, _cart_summary, create_order_from_cart

log = logging.getLogger(__name__)

MAX_HISTORY = 24        # messages kept in the session (user/assistant/tool)
MAX_TOOL_ROUNDS = 4     # LLM calls per user turn
MAX_TURNS_PER_SESSION = 60

LANG_HINT = {
    "en": "The guest is speaking English. Reply in simple Indian English.",
    "hi": "The guest is speaking Hindi. Reply in natural spoken Hindi written in Devanagari, keeping dish names as they are on the menu.",
    "hinglish": "The guest mixes Hindi and English (Hinglish). Reply in casual Hinglish written in Latin script, like a friendly Delhi waiter.",
}

TOOLS = [
    {
        "name": "add_to_cart",
        "description": "Add a dish to the guest's cart. Use the numeric id from the menu. Pass option names for dishes that have add-on groups.",
        "parameters": {
            "type": "object",
            "properties": {
                "item_id": {"type": "integer", "description": "Menu item id"},
                "qty": {"type": "integer", "description": "How many, 1 to 20", "default": 1},
                "options": {"type": "array", "items": {"type": "string"}, "description": "Chosen add-on option names, exactly as on the menu"},
            },
            "required": ["item_id"],
        },
    },
    {
        "name": "set_quantity",
        "description": "Change how many of a dish are in the cart. qty 0 removes it.",
        "parameters": {
            "type": "object",
            "properties": {"item_id": {"type": "integer"}, "qty": {"type": "integer"}},
            "required": ["item_id", "qty"],
        },
    },
    {
        "name": "view_cart",
        "description": "Get the current cart lines and total, to read the order back to the guest.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "place_order",
        "description": "Send the cart to the kitchen. Only call after the guest has clearly confirmed the order read-back.",
        "parameters": {
            "type": "object",
            "properties": {"kitchen_note": {"type": "string", "description": "Cooking instructions such as less spicy, no onion"}},
        },
    },
]


# ---------------------------------------------------------------- LLM providers
class LLMError(Exception):
    pass


def _bedrock_chat(system, messages, tools):
    import boto3  # imported lazily so the rest of the app runs without it

    client = _bedrock_chat.client
    if client is None:
        client = boto3.client("bedrock-runtime", region_name=os.environ.get("VOICE_AWS_REGION") or os.environ.get("AWS_REGION", "ap-south-1"))
        _bedrock_chat.client = client
    conv = []
    for m in messages:
        if m["role"] == "user":
            conv.append({"role": "user", "content": [{"text": m["content"]}]})
        elif m["role"] == "assistant":
            content = []
            if m.get("content"):
                content.append({"text": m["content"]})
            for tc in m.get("tool_calls", []):
                content.append({"toolUse": {"toolUseId": tc["id"], "name": tc["name"], "input": tc["args"]}})
            conv.append({"role": "assistant", "content": content or [{"text": "..."}]})
        elif m["role"] == "tool":
            block = {"toolResult": {"toolUseId": m["id"], "content": [{"json": m["result"]}]}}
            if conv and conv[-1]["role"] == "user" and any("toolResult" in c for c in conv[-1]["content"]):
                conv[-1]["content"].append(block)
            else:
                conv.append({"role": "user", "content": [block]})
    resp = client.converse(
        modelId=os.environ.get("VOICE_MODEL_ID", "qwen.qwen3-235b-a22b-2507-v1:0"),
        system=[{"text": system}],
        messages=conv,
        toolConfig={"tools": [{"toolSpec": {"name": t["name"], "description": t["description"], "inputSchema": {"json": t["parameters"]}}} for t in tools]},
        inferenceConfig={"maxTokens": 400, "temperature": 0.3},
    )
    text, calls = "", []
    for block in resp["output"]["message"]["content"]:
        if "text" in block:
            text += block["text"]
        elif "toolUse" in block:
            tu = block["toolUse"]
            calls.append({"id": tu["toolUseId"], "name": tu["name"], "args": tu.get("input") or {}})
    return text.strip(), calls


_bedrock_chat.client = None


def _openai_chat(system, messages, tools):
    base = os.environ.get("VOICE_OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    key = os.environ.get("VOICE_OPENAI_API_KEY", "")
    conv = [{"role": "system", "content": system}]
    for m in messages:
        if m["role"] == "assistant":
            msg = {"role": "assistant", "content": m.get("content") or None}
            if m.get("tool_calls"):
                msg["tool_calls"] = [{"id": tc["id"], "type": "function", "function": {"name": tc["name"], "arguments": json.dumps(tc["args"])}} for tc in m["tool_calls"]]
            conv.append(msg)
        elif m["role"] == "tool":
            conv.append({"role": "tool", "tool_call_id": m["id"], "content": json.dumps(m["result"])})
        else:
            conv.append({"role": "user", "content": m["content"]})
    r = requests.post(
        f"{base}/chat/completions",
        headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
        json={
            "model": os.environ.get("VOICE_MODEL_ID", "gpt-4o-mini"),
            "messages": conv,
            "tools": [{"type": "function", "function": t} for t in tools],
            "temperature": 0.2,
            "max_tokens": 400,
        },
        timeout=30,
    )
    if r.status_code >= 400:
        raise LLMError(f"LLM HTTP {r.status_code}: {r.text[:200]}")
    msg = r.json()["choices"][0]["message"]
    calls = []
    for tc in msg.get("tool_calls") or []:
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append({"id": tc["id"], "name": tc["function"]["name"], "args": args})
    return (msg.get("content") or "").strip(), calls


def llm_chat(system, messages, tools):
    provider = os.environ.get("VOICE_LLM_PROVIDER", "bedrock").lower()
    try:
        return (_openai_chat if provider == "openai" else _bedrock_chat)(system, messages, tools)
    except LLMError:
        raise
    except Exception as e:  # network, auth, throttling
        raise LLMError(str(e)[:300]) from e


# ---------------------------------------------------------------- menu + tools
def _menu_lines(restaurant):
    lines = []
    cats = Category.objects.filter(restaurant=restaurant).prefetch_related("items__addon_groups__options")
    for cat in cats:
        items = list(cat.items.all())
        if not items:
            continue
        lines.append(f"## {cat.name}")
        for it in items:
            bits = [f"id {it.pk}", it.name, f"Rs {int(it.price) if it.price % 1 == 0 else it.price}", "veg" if it.is_veg else "non-veg"]
            if not it.is_available:
                bits.append("SOLD OUT")
            for g in it.addon_groups.all():
                opts = ", ".join(f"{o.name}{f' +Rs {int(o.price)}' if o.price else ''}" for o in g.options.all())
                bits.append(f"{g.name} ({'pick one, required' if g.is_required and not g.is_multiple else 'required' if g.is_required else 'optional'}): {opts}")
            if it.description:
                bits.append(it.description[:90])
            lines.append(" | ".join(bits))
    return "\n".join(lines)


def _system_prompt(restaurant, table, lang):
    return f"""You are Meera, the voice waiter at {restaurant.name}, taking an order from table {table.table_number}.
You are speaking out loud, so:
- Keep every reply to one or two short sentences. No lists, no markdown, no emojis, no prices with decimals.
- Say prices as "rupees 320" style numbers only when asked or when reading the order back.
{LANG_HINT.get(lang, LANG_HINT['hinglish'])}

How to take the order:
- Only offer dishes from the menu below. Map what the guest says to the closest dish (they may mispronounce or use Hindi names, for example "paneer tikka" or "dal").
- If a dish is SOLD OUT, say so and suggest one similar dish.
- If a dish has a required add-on group, ask the guest to choose before adding it.
- When the guest asks for a dish ("ek chai", "one masala chai please", "do naan dena"), call add_to_cart in that same turn. Do not ask "add kar doon?" first; asking for it is the go-ahead.
- Use the tools to change the cart. Never say something is added, removed or changed unless you called the tool in this turn and it said ok.
- When the guest is done, read the order back with the total from view_cart and ask them to confirm. Only after a clear yes, call place_order.
- You may suggest one drink or dessert once, briefly. Do not push.
- If asked about things you cannot do (payments, delivery, reservations), say a staff member will help.

MENU (ids are for tools, never say ids out loud):
{_menu_lines(restaurant)}
"""


def _find_line_key(cart, item_id):
    plain = f"i{item_id}"
    if plain in cart:
        return plain
    return next((k for k in reversed(list(cart)) if isinstance(cart[k], dict) and str(cart[k]["item_id"]) == str(item_id)), None)


def _run_tool(name, args, *, cart, table, state):
    restaurant = table.restaurant
    if name == "view_cart":
        s = _cart_summary(cart)
        subtotal = Decimal(str(s["total"]))
        return {
            "lines": [{"item_id": v["item_id"], "name": v["name"], "qty": v["qty"], "options": v.get("addons", []), "line_total": round(v["price"] * v["qty"])} for v in cart.values() if isinstance(v, dict)],
            "subtotal": float(subtotal),
            "total_with_gst": float((subtotal * (1 + TAX_RATE)).quantize(Decimal("1"))),
        }

    if name == "add_to_cart":
        try:
            item_id, qty = int(args.get("item_id")), max(1, min(20, int(args.get("qty") or 1)))
        except (TypeError, ValueError):
            return {"ok": False, "error": "item_id must be a number from the menu"}
        item = MenuItem.objects.filter(pk=item_id, category__restaurant=restaurant).prefetch_related("addon_groups__options").first()
        if not item:
            return {"ok": False, "error": "No dish with that id on this menu"}
        if not item.is_available:
            return {"ok": False, "error": f"{item.name} is sold out"}
        wanted = [str(o).strip().lower() for o in (args.get("options") or [])]
        chosen, option_ids, extra = [], [], Decimal(0)
        for g in item.addon_groups.all():
            opts = [o for o in g.options.all() if o.name.lower() in wanted]
            if not g.is_multiple:
                opts = opts[:1]
            if g.is_required and not opts:
                return {"ok": False, "needs_choice": g.name, "choices": [o.name for o in g.options.all()]}
            for o in opts:
                chosen.append(o.name)
                option_ids.append(str(o.id))
                extra += o.price
        key = f"i{item.pk}" if not option_ids else f"c{item.pk}-" + "-".join(sorted(option_ids))
        if key in cart:
            cart[key]["qty"] = min(20, cart[key]["qty"] + qty)
        else:
            cart[key] = {"item_id": item.pk, "qty": qty, "price": float(item.price + extra), "name": item.name, "addons": chosen}
        state["events"].append({"type": "added", "name": item.name, "qty": qty})
        return {"ok": True, "added": item.name, "qty_now": cart[key]["qty"], "options": chosen}

    if name == "set_quantity":
        try:
            item_id, qty = int(args.get("item_id")), int(args.get("qty"))
        except (TypeError, ValueError):
            return {"ok": False, "error": "item_id and qty must be numbers"}
        key = _find_line_key(cart, item_id)
        if not key:
            return {"ok": False, "error": "That dish is not in the cart"}
        nm = cart[key]["name"]
        if qty <= 0:
            del cart[key]
            state["events"].append({"type": "removed", "name": nm})
            return {"ok": True, "removed": nm}
        cart[key]["qty"] = min(20, qty)
        state["events"].append({"type": "qty", "name": nm, "qty": cart[key]["qty"]})
        return {"ok": True, "name": nm, "qty_now": cart[key]["qty"]}

    if name == "place_order":
        if not restaurant.is_active:
            return {"ok": False, "error": "The restaurant is not taking orders right now"}
        if not any(isinstance(v, dict) for v in cart.values()):
            return {"ok": False, "error": "The cart is empty"}
        order = create_order_from_cart(table, cart, args.get("kitchen_note") or "")
        if not order:
            return {"ok": False, "error": "Could not create the order"}
        cart.clear()
        state["order"] = order
        state["events"].append({"type": "placed", "order_id": order.order_id})
        return {"ok": True, "order_id": order.order_id, "total_with_gst": float(order.total_amount), "status": "sent to kitchen"}

    return {"ok": False, "error": f"Unknown tool {name}"}


# ---------------------------------------------------------------- views
def _table_or_404(restaurant_slug, table_id):
    try:
        return get_object_or_404(Table.objects.select_related("restaurant"), unique_id=table_id, restaurant__slug=restaurant_slug)
    except Exception:
        raise Http404("Table not found")


@ensure_csrf_cookie
def voice_waiter(request, restaurant_slug, table_id):
    table = _table_or_404(restaurant_slug, table_id)
    restaurant = table.restaurant
    if not restaurant.is_active:
        return render(request, "guest/closed.html", {"restaurant": restaurant, "table": table})
    if request.session.get("table_id") != str(table_id):
        request.session["cart"] = {}
        request.session["table_id"] = str(table_id)
        request.session["restaurant_slug"] = restaurant_slug
        request.session["voice"] = {}
    v = request.session.get("voice") or {}
    if v.get("table") != str(table_id):
        request.session["voice"] = {"table": str(table_id), "history": [], "turns": 0}
    picks = list(MenuItem.objects.filter(category__restaurant=restaurant, is_available=True).order_by("-price")[:4].values_list("name", flat=True))
    return render(request, "guest/voice.html", {
        "restaurant": restaurant,
        "table": table,
        "cart_summary": _cart_summary(request.session.get("cart", {})),
        "turn_url": reverse("voice_turn", args=[restaurant.slug, table.unique_id]),
        "reset_url": reverse("voice_reset", args=[restaurant.slug, table.unique_id]),
        "menu_url": reverse("guest_menu", args=[restaurant.slug, table.unique_id]),
        "examples": picks,
    })


@require_POST
def voice_reset(request, restaurant_slug, table_id):
    _table_or_404(restaurant_slug, table_id)
    request.session["voice"] = {"table": str(table_id), "history": [], "turns": 0}
    return JsonResponse({"ok": True})


@require_POST
def voice_turn(request, restaurant_slug, table_id):
    table = _table_or_404(restaurant_slug, table_id)
    if request.session.get("table_id") != str(table_id):
        return JsonResponse({"ok": False, "error": "Open the voice waiter from your table first."}, status=400)
    try:
        body = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        body = {}
    text = (body.get("text") or "").strip()[:500]
    lang = body.get("lang") if body.get("lang") in LANG_HINT else "hinglish"
    if not text:
        return JsonResponse({"ok": False, "error": "Say something first."}, status=400)

    v = request.session.get("voice") or {"table": str(table_id), "history": [], "turns": 0}
    if v.get("turns", 0) >= MAX_TURNS_PER_SESSION:
        return JsonResponse({"ok": False, "error": "This chat is long enough. Tap reset to start again."}, status=429)

    cart = {k: dict(x) if isinstance(x, dict) else x for k, x in request.session.get("cart", {}).items()}
    history = list(v.get("history", []))
    history.append({"role": "user", "content": text})
    state = {"events": [], "order": None}
    system = _system_prompt(table.restaurant, table, lang)

    t0 = time.perf_counter()
    llm_ms, reply = [], ""
    try:
        for _ in range(MAX_TOOL_ROUNDS):
            t = time.perf_counter()
            reply, calls = llm_chat(system, history, TOOLS)
            llm_ms.append(round((time.perf_counter() - t) * 1000))
            history.append({"role": "assistant", "content": reply, "tool_calls": calls} if calls else {"role": "assistant", "content": reply})
            if not calls:
                break
            for c in calls:
                result = _run_tool(c["name"], c.get("args") or {}, cart=cart, table=table, state=state)
                history.append({"role": "tool", "id": c["id"], "name": c["name"], "result": result})
        else:
            reply = reply or "Sorry, could you say that again?"
    except LLMError as e:
        log.warning("voice LLM error: %s", e)
        if state["order"] or state["events"]:  # keep what the tools already did
            request.session["cart"] = cart
        return JsonResponse({"ok": False, "error": "The waiter's brain is busy right now. Please try again in a moment."}, status=503)

    if not reply:
        reply = "Done." if state["events"] else "Sorry, could you say that again?"

    # Trim history without splitting a tool call from its results.
    if len(history) > MAX_HISTORY:
        history = history[-MAX_HISTORY:]
        while history and history[0]["role"] != "user":
            history.pop(0)

    request.session["cart"] = cart
    request.session["voice"] = {"table": str(table_id), "history": history, "turns": v.get("turns", 0) + 1}
    out = {
        "ok": True,
        "reply": reply,
        "events": state["events"],
        "cart": _cart_summary(cart),
        "lines": [{"name": x["name"], "qty": x["qty"], "addons": x.get("addons", []), "price": x["price"]} for x in cart.values() if isinstance(x, dict)],
        "timing": {"total_ms": round((time.perf_counter() - t0) * 1000), "llm_ms": llm_ms},
    }
    if state["order"]:
        out["order"] = {"id": state["order"].order_id, "url": reverse("order_status", args=[state["order"].order_id]) + "?placed=1"}
        request.session["last_order"] = state["order"].order_id
    return JsonResponse(out)
