# Deploying Restaurant 360

Live: https://restaurant-360.duckdns.org. It runs on the same EC2 server as Accountimate (13.126.151.248, Mumbai).

## How it's wired

- **Code:** the server has a git clone of https://github.com/rg-builds/restaurant-360 at `~/restaurant-360`. Deploys pull `main` from GitHub.
- **App:** the POS runs as one Docker container, `restaurant360-web` (gunicorn, 2 workers, about 115 MB), built from `~/restaurant-360/saas_pos`. The compose project name is fixed to `restaurant360`, so the data volume keeps its name whichever folder it runs from.
- **Data:** the SQLite database and uploaded photos are in the Docker volume `restaurant360_pos-data`, mounted at `/data`. They survive rebuilds.
- **Web server:** Accountimate's nginx container owns ports 80 and 443. It includes every `*.conf` in `/srv/nginx-sites` on the host. `deploy/nginx-site.conf` is installed there as `restaurant360.conf`. The POS container joins Accountimate's Docker network (`master-ocr-platform_default`), so nginx reaches it by name.
- **HTTPS:** Let's Encrypt certificate named `restaurant360`, from certbot on the host (webroot `/var/www/certbot`). It renews automatically, and the existing certbot deploy hook reloads nginx.
- **Settings:** `~/restaurant-360/saas_pos/.env` on the server (mode 600, never committed; template in `deploy/env.example`). It holds the secret key and the private platform admin password.

## Common tasks

SSH in first: `ssh -i ~/.ssh/master-ocr-key.pem ubuntu@13.126.151.248`.

| Task | Command |
|---|---|
| Show the platform admin password | `grep DEMO_ADMIN_PASSWORD ~/restaurant-360/saas_pos/.env` |
| Fresh demo data before a pitch (rebuilds Spice Route Kitchen, wipes test orders, makes "today" numbers current) | `cd ~/restaurant-360/saas_pos && docker compose exec -T web python manage.py seed_demo --reset` |
| Bring the demo back after deleting it (also removes its leftover logins first) | same command as above |
| Logs | `cd ~/restaurant-360/saas_pos && docker compose logs -f web` |
| Restart | `cd ~/restaurant-360/saas_pos && docker compose restart web` |

The container creates the demo restaurant on its first start only (marker file `/data/.demo-seeded`), so deleting it isn't undone by a restart. Seeding with `--reset` gives the tables new IDs, which changes their QR codes. Don't reset after you've printed QR cards for a real restaurant.

## Redeploy after code changes

1. Commit and push to `main` on GitHub. If you changed templates or CSS, run `./build_css.sh` in `saas_pos/` and commit the rebuilt `static/css/app.css` too.
2. On the server:

```bash
ssh -i ~/.ssh/master-ocr-key.pem ubuntu@13.126.151.248 '~/restaurant-360/saas_pos/deploy/redeploy.sh'
```

The script pulls `main`, rebuilds the container and restarts it. The settings file and the data are left alone, and a redeploy never re-creates the demo restaurant.

## Notes

- Don't remove the `include /etc/nginx/sites/*.conf;` line, or the `/srv/nginx-sites` mount, from Accountimate's `deploy/nginx-tls.conf` and `docker-compose.tls.yml`. The include must stay at the end of the http block, so Accountimate remains the default for the bare IP.
- When you change the nginx site file: `cd ~/master-ocr-platform && docker compose exec nginx nginx -t && docker compose exec nginx nginx -s reload`.
- To move to a real domain, point it at 13.126.151.248. Then update `server_name` in `/srv/nginx-sites/restaurant360.conf`, and `DJANGO_ALLOWED_HOSTS` and `SITE_URL` in `.env`. Run certbot for the new name and restart the container, which regenerates the QR codes.
