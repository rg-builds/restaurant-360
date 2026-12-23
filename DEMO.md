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
| `waiter` | Waiter | Active tables, bills, UPI QR with amount, cash/QR settlement, receipt |
| `manager` | Manager | Same management screens as the owner |
| `admin` | Platform super admin (you) | Every restaurant on the platform, with revenue, orders, menu, staff |

The demo restaurant has 19 dishes, 10 tables, 3 weeks of order history, and 6 live orders spread across the kitchen stages.

## 5-minute pitch walkthrough

1. **Owner dashboard** (`owner`): today's revenue, order count, average order value, the last 7 days, top sellers. "This is what you see on your phone at the end of the day."
2. **Tables**: every table has its own QR code. Tap **Open menu** (or scan T2 with your phone).
3. **Guest orders from the table** (on a phone): browse, customize (spice level, extras), add to cart, place the order. No app download and no waiter needed to take the order.
4. **Kitchen display** (`kitchen`, or Quick Actions → Kitchen Display): the new order appears with its customizations. Tap Start Cooking, then Mark Ready.
5. **Billing** (`waiter`): open the table and generate the bill. The UPI QR already has the exact amount in it. Tap Payment Received to print or download the receipt.
6. **Back to the owner dashboard**: the revenue has gone up.
7. **Onboarding** (optional): **Register New Restaurant** on the login page creates a new restaurant in about 30 seconds. This shows it's self-serve SaaS.

## Configuration (environment variables)

| Variable | Default | Purpose |
|---|---|---|
| `BRAND_NAME` | `SaaS POS` | Product name in the nav, login, and signup pages |
| `SITE_URL` | *(LAN IP:PORT)* | Public base URL baked into table QR codes, e.g. `https://pos.example.com`. After changing it, run `manage.py regenerate_qr` |
| `PORT` | `8000` | Port used in the QR fallback URL when `SITE_URL` is unset |
| `DJANGO_SECRET_KEY` | dev key | **Must be set in production** |
| `DJANGO_DEBUG` | `1` | Set to `0` in production |
| `DJANGO_ALLOWED_HOSTS` | `*` | Comma-separated hostnames |
| `DJANGO_TIME_ZONE` | `Asia/Kolkata` | |

Production: `DJANGO_DEBUG=0 gunicorn config.wsgi -b 0.0.0.0:8000` after running `manage.py collectstatic`.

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

## Gaps to close before charging real restaurants

- **SaaS billing for you**: there are no subscription plans, trials, or invoices for restaurants, and nothing suspends a restaurant that doesn't pay.
- **Database**: SQLite is fine for demos. Use Postgres in production and set up backups.
- **Secrets**: each restaurant's Razorpay key secret is stored in plain text in the database.
- **Real-time updates**: the kitchen and waiter screens refresh by reloading the page every few seconds. That works, but it isn't instant.
- **India compliance and ops**: the bill has no GSTIN, there's no KOT or thermal-printer printing, no inventory, and no cancellation or refund flow.
- **Abuse**: anyone with a table QR can place orders, because the geo-fence fields exist but aren't enforced. Signup has no email verification.
- **Not tested**: the Razorpay card/netbanking gateway, which needs real test keys.
