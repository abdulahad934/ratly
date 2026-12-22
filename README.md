# Fashion e-commerce website

A Django online shop for Bangladesh: catalogue, bag, checkout, cash on delivery, bKash and Nagad integration,
customer accounts and a management dashboard.

## Run it on your computer

1. Double-click **`create_admin.bat`** once and choose your email and password.
2. Double-click **`start.bat`**. The shop opens at <http://127.0.0.1:8000>.
3. Manage the shop at <http://127.0.0.1:8000/dashboard/>. Staff sign in at <http://127.0.0.1:8000/dashboard/login/>
   (customer accounts are refused there). To choose a new password for any account, double-click
   **`set_admin_password.bat`**: the password is typed in that window, hidden, and never stored in plain text.

Close the black window to stop the website.

Prefer the VS Code terminal? Use `.venv\Scripts\python.exe manage.py serve`. It also runs the background jobs
(daily backups, large exports, courier checks, sale start and end, emails).

## Change your brand

Dashboard > **Settings**: name, logo, browser-tab icon, colours, announcement bar, contact details, social links,
search-engine text, delivery charges, return period, VIP level, Facebook Pixel / Google Analytics and text-message
options. Changes show in the shop straight away. `store_config.py` only holds the first-run defaults.

About, Privacy, Returns, Delivery and Terms pages: Dashboard > **Pages**. Until you publish your own text there, the
built-in wording from `templates/core/` is shown. Have the policies checked before launch.

## Everyday tasks (dashboard)

Press **Ctrl K** anywhere to search orders, products and customers. Press **?** to see all shortcuts.

| Task | Where |
|---|---|
| Today's figures | Dashboard (real orders only, with the period before for comparison) |
| Confirm, pack, ship, deliver, cancel | Orders (tick several for bulk changes, invoices and labels) |
| Book Steadfast, Pathao or RedX | Open the order > Book a courier |
| Returns and refunds | Open the order > Receive returned items / Record a refund |
| Products, photos, sizes, colours, SEO | Products (Import and Export for spreadsheets) |
| Stock counts, damage, warehouses | Stock levels, Adjust stock, Stock history, Damaged goods |
| Buying from suppliers | Suppliers, Purchase orders (receiving adds the stock and updates the cost price) |
| Customers, VIPs, notes, blocking | Customers |
| Money | Online payments, Refunds, Courier payments, Expenses |
| Sales, coupons, emails | Sales and flash sales, Coupons, Email campaigns, Abandoned carts |
| Reports | Reports (sales, products, stock value, profit and loss, couriers...) with CSV, Excel and print |
| Staff | Staff and roles (Super Admin only) |

### Website traffic
Dashboard > Website Traffic and Reports > Sales & reports > Website traffic show unique visitors and page views for today, the
last 7 days and the last 30 days. A visitor is one browser, counted once per period; only the date of its last visit is
kept, in a cookie. Robots and background requests are not counted.

Every count belongs to one website, and the dashboard shows the public store only:
- **This computer (local)**: `DEBUG=True`, or an address such as `localhost` or `192.168...`
- **Preview website**: `PREVIEW_MODE=True`, or an address that is not the shop's own
- **Public store**: the addresses in `CUSTOM_DOMAINS` (or `SITE_URL` if that is empty), with or without `www.`

### Staff and security

- Roles: Super Admin, Store Manager, Order Manager, Inventory Manager, Accounts Manager, Marketing Manager and
  Customer Support. Each role's permissions can be changed under Staff and roles > Roles and permissions.
- Every change made in the dashboard is written to the **Audit log**. Sign-ins are listed under **Sign-in activity**.
- Turn on **two-step sign-in** from your account menu (top right). Recommended for everyone.
- Cost prices and profit are shown only to roles with finance access.
- The technical Django admin (`/admin/`) is still there for Super Admins as a fallback.
- Database backups are made every day in `backups/automatic` (14 kept). Copy them somewhere else regularly.

### Is a sign-in button "not available"?

`.venv\Scripts\python.exe manage.py check_sign_in` shows which settings Django loaded (Present or Missing, never the
values) and the callback addresses to register. Add `--online` to ask Google and Facebook whether they accept the ID and
secret. While `runserver` is on, saving `.env` is enough: the shop restarts by itself.
For Facebook on your own computer, open the shop at `http://localhost:8000`, not `127.0.0.1`.

### Log In / Sign Up popup and SMS codes

Log In, Sign Up and a guest's Add to Cart open a popup. It works with email and password straight away. For
codes by SMS, put these in `.env` (never in code or chat) and restart the shop:
`SMS_API_KEY=...`, `SMS_SENDER_ID=...` (the approved sender name) and, for a provider other than BulkSMSBD with the same
kind of API, `SMS_API_URL=...`. `SMS_CODE_DAILY_LIMIT` (300) caps the codes sent in a day.

- A code works for 5 minutes, once, for 5 tries; a new one can be asked for after 60 seconds, at most 5 an hour.
- Only a number proven with an SMS code opens an account. A contact number typed into a profile never does.

### Sign in with Google

Customers get **Continue with Google** on the sign-in and create-account pages; staff get **Sign in with Google**
on `/dashboard/login/`. Until Google credentials are added the shop shows the button as unavailable:

1. Go to https://console.cloud.google.com/ and create (or pick) a project.
2. **APIs & Services > OAuth consent screen**: choose *External*, fill in the app name, support email and logo.
   Scopes: only `openid`, `.../auth/userinfo.email` and `.../auth/userinfo.profile` (no others are needed).
   While it is in *Testing*, add your own Gmail under *Test users*.
3. **APIs & Services > Credentials > Create credentials > OAuth client ID > Web application**.
   *Authorized JavaScript origins* (needed for One Tap): `http://localhost`, `http://localhost:8000` and
   `http://127.0.0.1:8000` (later also `https://YOUR-DOMAIN`).
   *Authorized redirect URIs*: `http://127.0.0.1:8000/account/google/callback/` and
   `http://localhost:8000/account/google/callback/` (later also `https://YOUR-DOMAIN/account/google/callback/`).
4. Put the two values in `.env` (never in code or chat), then restart the shop:
   `GOOGLE_CLIENT_ID=...` and `GOOGLE_CLIENT_SECRET=...`

How it behaves:
- A guest who presses Add to Cart keeps the item in a guest cart, goes to Log In and lands on the cart page after
  signing in by email, Sign Up or Google. The items move into the account once.
- Google One Tap shows on Log In and Sign Up only to customers who used Google in that browser before. It always needs
  a tap, and stays away after Logout until the browser is closed. Open the shop as `http://localhost:8000` to try it.
- A new Google email creates a customer account (name and profile picture copied, no password, never staff).
- An email that already has a password account is not taken over: sign in with the password once, then
  **My account > My details > Connect Google**.
- Staff can use Google only after a Super Admin ticks **Allow "Sign in with Google"** on their staff page
  (untick, or remove the staff member, to revoke). Two-step sign-in still applies. Every approval and revocation is
  in the Audit log; every Google sign-in and refusal is in Sign-in activity.

## Homepage and menu

| To change | Do this |
|---|---|
| Top announcement messages | `ANNOUNCEMENTS` in `store_config.py` |
| Large menu | Categories: "menu heading" groups the links, the two photos appear on the right |
| Trending categories | Categories: tick "trending" and add a photo |
| Seasonal link in the menu | The first collection marked "show on homepage" |
| Big banners | Banners: hero slide, editorial panel (pairs) or seasonal banner |
| Popular products | Automatic, from real orders and wishlist saves |
| Best sellers, new arrivals, sale | Tick the box, or set a discount price, on each product |

## Remove the demo products

```
.venv\Scripts\python.exe manage.py seed_demo --clear
```

This deletes demo products, the `WELCOME10` coupon and **all** banners, collections and gallery photos.
Run it before adding your own. `manage.py seed_demo` loads the demo again into an empty shop.

## Turn on bKash and Nagad

Both stay switched off ("Coming soon") until their credentials are in the `.env` file.

1. **bKash**: ask for *Tokenized Checkout* with your merchant account. Fill in `BKASH_APP_KEY`, `BKASH_APP_SECRET`,
   `BKASH_USERNAME` and `BKASH_PASSWORD`.
2. **Nagad**: ask for *online payment API* access. Fill in the four `NAGAD_` values. Nagad also needs to approve your
   server's IP address.
3. Set `SITE_URL` to your public `https://` address. The gateways send customers back to it.
4. Test with `BKASH_SANDBOX=True` / `NAGAD_SANDBOX=True` and sandbox credentials first, then use live ones with `False`.
5. Unpaid online orders are checked with the gateway every 10 minutes by the background jobs in `manage.py serve`
   (or `run_worker`), then cancelled and their stock released.

An order is marked paid only after the gateway confirms the amount and reference directly to the server.
Refunds are made in the merchant portal, then recorded on the order page.

Never share the `.env` file or put it on GitHub.

## Turn on couriers and text messages

Couriers show "Pending configuration" until their keys are in `.env`; nothing is sent to them before that.

- **Steadfast**: `STEADFAST_API_KEY`, `STEADFAST_SECRET_KEY` (merchant panel > API).
- **Pathao**: `PATHAO_CLIENT_ID`, `PATHAO_CLIENT_SECRET`, `PATHAO_USERNAME`, `PATHAO_PASSWORD`, `PATHAO_STORE_ID`.
  Keep `PATHAO_SANDBOX=True` for the first tests.
- **RedX**: `REDX_API_TOKEN`, with `REDX_SANDBOX=True` first.
- **Text messages**: `SMS_API_KEY` and `SMS_SENDER_ID` from an SMS provider with a BulkSMSBD-style API (change
  `SMS_API_URL` for another provider). Then tick the messages you want under Settings > Text messages.

Restart the website after editing `.env`. Book one test parcel per courier before using it for real orders.

## Temporary preview on Render (free)

A shareable preview with the demo catalogue: orders and payments switched off, hidden from search engines. Your
own database and customers stay on this computer. Guide: [deploy/render/RENDER.md](deploy/render/RENDER.md).

## Put it online

The complete guide for the Hostinger VPS (Ubuntu, PostgreSQL, Gunicorn, Nginx, HTTPS for avenzonet.com) is in
[deploy/DEPLOY.md](deploy/DEPLOY.md), with ready-made scripts in `deploy/scripts`. In short:

1. On your computer: `.venv\Scripts\python deploy\make_release.py` and upload the file to the server.
2. On the server: run the scripts 01 to 06 in order (system, database, app, web, HTTPS, backups).
3. Check: `python deploy\smoke_test.py https://avenzonet.com`.

Never use `manage.py serve` or `runserver` on the public server: it is for this computer only.

## For developers

- `apps/core` shared tools, pages, banners; `apps/accounts` users and addresses; `apps/catalog` products and stock;
  `apps/cart` bag and wishlist; `apps/orders` pricing and order rules (`services.py`); `apps/payments` gateways;
  `apps/dashboard` management screens; `apps/stock` warehouses and the stock ledger; `apps/couriers`;
  `apps/finance`; `apps/marketing`.
- Every stock change goes through `apps/stock/services.py` and is recorded as a `StockMovement`.
  `python manage.py check_stock` compares the ledger with the stock totals.
- Speed test on a throw-away database: set `SQLITE_PATH`, run `migrate`, then `python manage.py benchmark`.
- Tests: `python manage.py test`
- Read-only catalogue API: `/api/products/`
