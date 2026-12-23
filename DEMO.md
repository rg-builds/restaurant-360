# Demo guide

## Start it

```bash
cd saas_pos
./run_demo.sh          # installs deps, migrates, seeds "Spice Route Kitchen", starts on port 8001
```

Laptop: http://127.0.0.1:8001/login/. Phones on the same Wi-Fi (or the laptop's hotspot) can scan the table QR codes.

Rebuild the demo data at any time (for example, after a pitch where you placed test orders):

```bash
PORT=8001 .venv/bin/python manage.py seed_demo --reset
```

## Logins (password `demo1234`)

| Username | Role | What it shows |
|---|---|---|
| `owner` | Restaurant owner | Revenue, 7-day trend, top sellers, menu, tables/QR, staff, add-ons |
| `kitchen` | Kitchen staff | Live kitchen display: New → Cooking → Ready → Served |
| `waiter` | Waiter | Floor view: "needs you now" alerts (food ready, bill asked), bills, UPI QR with amount, receipt |
| `manager` | Manager | Same management screens as the owner |
| `admin` | Platform super admin (you) | Every restaurant on the platform, with revenue, orders, menu, staff |

The demo restaurant has 19 dishes, 10 tables, 3 weeks of order history, and 6 live orders spread across the kitchen stages.

## 5-minute pitch walkthrough

The login page has one-tap demo buttons (Owner, Kitchen, Waiter, Platform), so you can switch roles quickly in front of the owner.

1. **Landing page** (`/`): open it on your phone and hand it over. "Try the demo" opens the guest menu for a real table.
2. **Guest orders from the table** (on a phone): search, tap **Veg** to filter, tap **ADD**. Dishes with options open a bottom sheet (spice level, extras, quantity) with a live price. A green bar shows the cart total. Add a note for the kitchen and send it. The guest then sees a live tracker (Received → Cooking → Ready → Served) and can **Order more** or **Ask for bill**.
3. **Kitchen display** (`kitchen`, best on a laptop or tablet): the order appears in **New** with a chime. Tickets turn amber, then red with a LATE label, as they age. Tap **Start cooking**, then **Mark ready**. Every tap has an Undo. On a phone, swipe between the columns.
4. **Floor** (`waiter`): "Needs you now" shows food that's ready and tables that asked for the bill. Open the bill: the UPI QR already has the exact amount. Enter the UTR or tap **Cash received**, then show the receipt.
5. **Owner dashboard** (`owner`, on a phone): today's revenue vs yesterday, average bill, live tables, 7-day trend, top sellers. Under **Menu**, flip a dish to sold out with one switch; guests see it straight away.
6. **Tables & QR**: print every table's QR card in one go.
7. **Onboarding** (optional): **Get started** on the landing page creates a restaurant in about 30 seconds. This shows it's self-serve SaaS.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `BRAND_NAME` | `SaaS POS` | Your product name: landing page, nav, login, signup, footer |
| `DEMO_MODE` | `1` | Shows the demo logins on the login page and the demo links on the landing page. Set it to `0` for real customers |
| `SITE_URL` | *(LAN IP:PORT)* | Public base URL baked into table QR codes, e.g. `https://pos.example.com`. After changing it, run `manage.py regenerate_qr` |
| `PORT` | `8000` | Port used in the QR fallback URL when `SITE_URL` is unset |
| `DJANGO_SECRET_KEY` | dev key | **Must be set in production** |
| `DJANGO_DEBUG` | `1` | Set to `0` in production |
| `DJANGO_ALLOWED_HOSTS` | `*` | Comma-separated hostnames |
| `DJANGO_TIME_ZONE` | `Asia/Kolkata` | |

Production: `DJANGO_DEBUG=0 gunicorn config.wsgi -b 0.0.0.0:8000` after running `manage.py collectstatic`.

## Design system

- The UI is mobile-first. Staff screens use a bottom tab bar on phones and a sidebar on desktop. Guest screens are single-column with a sticky action bar in thumb reach.
- Styles are Tailwind CSS v4. The source is `saas_pos/static/src/app.css`; the compiled `static/css/app.css` is committed, so the server needs no Node. After changing templates or CSS, run `./build_css.sh` (it needs Node and `npm install` in `saas_pos/`).
- Icons are inline Lucide SVGs: `{% icon 'flame' 'size-5' %}`. Money uses Indian grouping: `{{ amount|inr }}` gives ₹1,23,456.
- Interactions are progressive enhancement in `static/js/app.js`, through `data-*` attributes. Pages still work without JavaScript.

## What changed from the upstream repo (branch `pitch-ready`)

- Settings come from environment variables. The hardcoded secret key was removed, along with the leftover Razorpay test keys in comments.
- WhiteNoise serves static files; media is served when `DEBUG` is off.
- Table QR codes use `SITE_URL` instead of an auto-detected LAN IP on port 8000. Added the `regenerate_qr` command.
- Removed the unused OpenCV and NumPy imports and dependencies (a much faster install).
- Bills, payments, and guest menus are now scoped to the correct restaurant. Before, staff at one restaurant could open or settle another restaurant's orders.
- Fixed: "Payment Received via QR" was recorded as CASH.
- The UPI QR is generated locally with proper URL encoding. Before, it relied on a third-party QR site and the restaurant name wasn't encoded.
- The owner dashboard replaces the dead attendance widgets with average order value, a 7-day revenue trend, and top sellers. Money is formatted properly.
- The guest menu shows sold-out items as SOLD OUT, and the server rejects them. Cart prices are formatted, and guests no longer see a "Login" link.
- The waiter screen auto-refreshes every 15s. Owners get Open menu links on the Tables page plus Kitchen and Billing quick actions.
- Added the `seed_demo` command and `run_demo.sh`.
- **Full redesign** of every screen, mobile-first:
  - New landing page.
  - Guest menu with search, veg filter, category tabs and a customize sheet.
  - Live order tracker with "ask for bill".
  - Colour-aged kitchen tickets with sound and undo.
  - Waiter "needs you now" view.
  - New owner dashboard.
  - One-switch sold-out.
  - Printable QR cards.
  - Redesigned platform admin reports.
- New features from the redesign: kitchen notes, guest bill requests, and soft delete for dishes with order history.
- The platform security report no longer shows password hashes.

## Gaps to close before charging real restaurants

- **SaaS billing for you**: there are no subscription plans, trials, or invoices for restaurants, and nothing suspends a restaurant that doesn't pay.
- **Database**: SQLite is fine for demos. Use Postgres in production and set up backups.
- **Secrets**: each restaurant's Razorpay key secret is stored in plain text in the database.
- **Real-time updates**: the kitchen, waiter and guest screens poll every 8 to 10 seconds and update in place. That works, but it isn't instant like WebSockets.
- **India compliance and ops**: the bill has no GSTIN, there's no KOT or thermal-printer printing, no inventory, and no cancellation or refund flow.
- **Abuse**: anyone with a table QR can place orders, because the geo-fence fields exist but aren't enforced. Signup has no email verification.
- **Not tested**: the Razorpay card/netbanking gateway, which needs real test keys.
