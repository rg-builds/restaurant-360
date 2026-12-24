# Restaurant 360

QR table ordering, a kitchen display and UPI billing for Indian cafés and restaurants, built with Django.

**Live demo:** https://restaurant-360.duckdns.org. Use the one-tap Owner, Kitchen or Waiter login on the login page.

- **Guests** scan the QR code on their table and order from their phone, with no app to download. They can search, filter veg dishes, choose options like spice level, add a note for the kitchen, track the order and ask for the bill.
- **Kitchen** sees tickets in New, Cooking and Ready columns. Tickets change colour as they age, new orders chime, and every tap can be undone.
- **Waiters** see food that's ready and tables asking for the bill. Bills come with a UPI QR with the exact amount filled in, or can be settled in cash.
- **Owners** see today's revenue against yesterday, a 7-day trend, top sellers and live tables, and can mark a dish sold out with one switch.
- **Platform admin** manages every restaurant on the platform, with reports.

## Run it locally

```bash
cd saas_pos
./run_demo.sh   # installs dependencies, migrates, seeds a demo restaurant, serves on http://127.0.0.1:8001
```

Demo logins use the password `demo1234`: `owner`, `manager`, `kitchen`, `waiter` and `admin`.

## Docs

- [DEMO.md](DEMO.md): a 5-minute pitch walkthrough, settings, and what's still missing
- [saas_pos/deploy/DEPLOY.md](saas_pos/deploy/DEPLOY.md): how the live server is set up and redeployed

## License

MIT. Based on [pawansharma-python/saas-restaurant-pos-system](https://github.com/pawansharma-python/saas-restaurant-pos-system). See [LICENSE](LICENSE).
