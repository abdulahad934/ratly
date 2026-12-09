# Tasks

## Before launch

- [x] Owner account made Super Admin (9 Dec 2026)
- [ ] Turn on two-step sign-in (avatar menu > Sign-in security)
- [ ] Choose the brand name and logo (Dashboard > Settings)
- [ ] Confirm delivery charges, free delivery level, return period and VIP level
- [ ] Remove demo data, add real products, photos and cost prices
- [ ] Add panjabi products and switch the Panjabi category on; replace the size guide with your measurements
- [ ] Write or have checked the Privacy, Returns, Delivery and Terms pages (Dashboard > Pages)
- [ ] Get bKash and Nagad merchant credentials, run sandbox tests
- [ ] Get Steadfast / Pathao / RedX API keys, book one test parcel with each
- [ ] Choose an SMS provider and an email (SMTP) service
- [ ] Add staff accounts with the right roles
- [ ] Create a Google OAuth client, add `GOOGLE_CLIENT_ID` / `GOOGLE_CLIENT_SECRET` to `.env`, test a real Google sign-in
      (customer, and staff after approval); add the live domain's callback URL before launch
- [ ] Temporary preview: GitHub private repository, then Render Blueprint (`deploy/render/RENDER.md`)
- [ ] Deploy to the Hostinger VPS with `deploy/DEPLOY.md` (Ubuntu 24.04, SSH key, scripts 01-06, DNS A record)
- [ ] Decide: move current data (demo products, test orders) to the server, or start empty
- [ ] Turn on Hostinger VPS backups and download backup copies off the server weekly
- [ ] Place one real order with each payment method and courier

## Ideas for later

- [ ] Bangla language option
- [ ] Courier area lists (Pathao city/zone, RedX area) as drop-downs instead of ID boxes
- [ ] Edit items on a placed order (add or remove products)
- [ ] Bulk SMS campaigns
