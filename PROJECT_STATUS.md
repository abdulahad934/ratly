# Project status

Last updated: 9 December 2026

## Working

- Shop: all requested pages, mega menu, search, filters, quick view, bag, wishlist, checkout for guests and
  customers, 64 districts, coupons, order tracking, reviews, password reset, flash-sale end times
- Stock that cannot be oversold, now recorded in a stock ledger with warehouses
- **Admin panel** at `/dashboard/` (black sidebar, light and dark mode, Ctrl K search, shortcuts, notifications):
  - Dashboard with real figures only: revenue, orders, average order, net profit, expenses, conversion, customers,
    stock alerts, sales trend against the previous period, best sellers, payment methods
  - Orders: 10 statuses, bulk changes, edits with history, staff notes, invoices and shipping labels with barcodes,
    courier booking, returns (good and damaged), part and full refunds, CSV and Excel export
  - Products: add, edit, duplicate, archive, delete, photos with drag and drop, sizes and colours, SKU, barcode, cost
    and margin, SEO text, bulk changes, CSV import (check first, all-or-nothing) and export
  - Stock: levels, alerts, counts, found, lost, damaged, moves between warehouses, history, suppliers, purchase
    orders, stock value, stock-count import
  - Customers: profiles, lifetime value, segments, VIP, groups, notes, addresses, blocking, no-COD list, export
  - Finance: online payments with gateway check, refunds, courier cash settlements, expenses, profit and loss
  - Marketing: coupons, scheduled sales and flash sales, email campaigns (subscribers only, unsubscribe link),
    abandoned bag reminders, Facebook Pixel and Google Analytics, campaign results
  - Content: brand, logo, favicon, colours, banners, collections, gallery, categories, menu, announcement bar,
    footer, contact, social links, SEO, policy pages
  - Reports: sales, products, stock value, top customers, profit and loss, expenses, payments, couriers, returns,
    campaigns, with CSV, Excel and print
  - Staff: 7 roles, editable permissions, audit log, sign-in activity, two-step sign-in, idle sign-out, sign-in rate
    limits, daily backups
- Separate admin sign-in page at `/dashboard/login/` (staff only, rate-limited, two-step codes); customers are refused
- 64 automated tests pass (shop, admin sign-in, stock ledger, refunds, edits, roles, two-step sign-in, import, export,
  query counts)
- All 511 dashboard pages reachable from the menu were opened without errors; all 74 form targets exist
- Every dashboard page was opened as an admin and as each role, and checked in Chrome on desktop and phone sizes

## Measured speed

Made-up data: 20,000 orders, 5,000 customers, 2,000 products. SQLite on this PC, nothing cached, 5 runs each,
median: order list 29 ms, products 51 ms, stock 45 ms, customers 192 ms, VIP customers 277 ms, dashboard 285 ms,
12-month chart 435 ms, sales report 158 ms, search 16 ms. Every page uses at most 22 database queries, however many
rows there are. Re-run with `manage.py benchmark` (see README). Not measured yet: PostgreSQL and Redis on a server.

## Built but waiting for you

- **bKash and Nagad**: code complete, tested only against simulated answers. Need merchant credentials and a
  sandbox test.
- **Steadfast, Pathao, RedX**: written from each courier's published API, marked "Pending configuration". Need
  API keys and a test parcel each; field names may need small changes after the sandbox test.
- **Text messages**: need an SMS provider account.
- **Email**: printed in the terminal until SMTP details are added (campaigns and reminders need this).
- **PostgreSQL**: the full test suite passes on PostgreSQL 16; moving the current data, and backup plus restore,
  were rehearsed locally. **Redis**: supported, used on the server.
- **Render preview** (`render.yaml`, `deploy/render/`): demo-only preview mode, build and start commands,
  demo snapshot. Rehearsed locally on PostgreSQL (31 of 31 checks). Not yet created on Render; needs a GitHub
  private repository and a Render account.
- **Server deployment** (`deploy/`): scripts, Gunicorn, Nginx, systemd and backups are written and checked
  (ShellCheck, a local production rehearsal passing 28 of 28 checks), but not yet run on the Hostinger VPS.
  avenzonet.com still points at Hostinger's parking page.
- **Google sign-in**: complete and tested end to end against a simulated Google (state, PKCE, signed ID token,
  nonce, verified email, customer sign-up and linking, staff approval and refusal: 14 tests). Not yet tried with
  real Google credentials: needs an OAuth client from Google Cloud Console (see README).

## Choices made

- No Alpine.js: its normal version needs `unsafe-eval`, which the site's security policy blocks. htmx (stored in
  the project) and a small script do the same jobs.
- No Celery: background jobs are stored in the database and run by `manage.py serve` (or `run_worker`), so no extra
  service is needed on Windows.
- Logos must be PNG, JPG or WebP; SVG uploads are refused because they can carry scripts.
- Placed orders keep their items; only contact, address and delivery details can be edited before shipping.
- The customer list covers people with accounts; guest buyers appear under Orders.
- Google sign-in uses Authlib (OpenID Connect) rather than django-allauth, so the existing sign-in pages, rate limits,
  two-step codes and sign-in log stay as they are. Existing password accounts are never linked to Google
  automatically; the owner connects Google after signing in.

## Placeholders

- Brand name (FASHION STORE), logo, phone, email and address: change in Dashboard > Settings
- Demo products and Unsplash photos; the size guide's general measurements
- Delivery charges (৳80 / ৳130, free from ৳5,000), 7-day returns and the VIP level (৳20,000) are assumptions
