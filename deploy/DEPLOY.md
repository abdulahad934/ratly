# Putting the shop online: Hostinger VPS, https://avenzonet.com

This folder has everything needed to run the shop on a Hostinger VPS with Ubuntu, PostgreSQL, Gunicorn and Nginx,
with free HTTPS. The scripts never print or upload your passwords, and they never delete a database.

Layout on the server:

| What | Where |
|---|---|
| Code (one folder per release, the last 5 kept) | `/srv/shop/releases/…`, live one: `/srv/shop/app` |
| Settings and secrets | `/etc/shop/shop.env` (readable only by root and the shop) |
| Uploaded photos | `/var/lib/shop/media` |
| Backups | `/var/lib/shop/backups` |
| Services | `shop-web` (website), `shop-worker` (background jobs), `shop-backup.timer`, `nginx`, `postgresql`, `redis-server` |

---

## 1. Audit (9 Dec 2026)

| Area | Finding | Status |
|---|---|---|
| Django settings | Secrets come from the environment; `DEBUG` is off unless set; HTTPS cookies, redirect and HSTS switch on automatically when `SITE_URL` starts with `https://`. Added for the server: folder paths from the environment, error logging, error emails (`ADMIN_EMAILS`), optional Sentry. | Ready |
| `check --deploy` | Run with the production values: no errors. Two notes left off on purpose: HSTS for subdomains and preload (both hard to undo; switch on later if every subdomain has HTTPS). | Ready |
| Requirements | Gunicorn was missing (it does not run on Windows): added in `requirements-server.txt` with `sentry-sdk`. | Ready |
| Database | Runs on SQLite today. The whole test suite (78 tests) passes on **PostgreSQL 16** (Ubuntu 24.04's version). Moving the current data was rehearsed: all 50 tables identical, original IDs kept, stock ledger consistent. | Ready |
| Customer data | 2 accounts (your Super Admin, 1 customer), 5 orders (all placed from your own account), 66 products (demo), 70 MB of photos. | **Your decision**: see step 3 |
| Sign-in and admin | Customer and staff sign-in, roles, two-step sign-in and sign-in history work. Nginx adds a second limit on sign-in attempts. | Ready; turn on two-step sign-in |
| Google sign-in | Code complete and tested with a simulated Google. Needs the OAuth client, and `https://avenzonet.com/account/google/callback/` added as a redirect URI. | Waiting for credentials |
| Static files | 277 files build without errors; Nginx serves them with year-long caching (the file names change when the content does). | Ready |
| Uploads | Images only: checked with Pillow, at most 8 MB, no SVG. Nginx serves `/media/` as plain files that can never run as scripts or pages. | Ready |
| Payments | Cash on Delivery works. bKash and Nagad are written against their official APIs and only mark an order paid after the gateway confirms the amount and reference to the server; **not yet tried against their sandboxes**. They stay switched off until their credentials are in `shop.env`. | Waiting for merchant accounts |
| Email | Not configured: on the server, password-reset and order emails would not be sent. | **Needed before launch** |
| Background jobs | Run by the `shop-worker` service (exports, emails, unpaid-order checks, daily database backup). | Ready |
| Sign-in limits | Need one shared memory between the website's processes: Redis, installed by the scripts. | Ready |
| Backups | Daily database copy (`pg_dump`) plus daily photo archive. Backup and **restore** were tested on PostgreSQL: the restored copy matched row for row. | Ready; also keep copies off the server |
| Domain | `avenzonet.com` is on Hostinger's parking nameservers and points at Hostinger's parking page (2.57.91.91); `www` follows it. | Change the A record in step 5 |

### Production checklist

- [ ] VPS created with plain **Ubuntu 24.04** (step 1)
- [ ] SSH key added; signing in with the key works (step 2)
- [ ] Decide: move current data, or start with an empty shop (step 3)
- [ ] Scripts 01 to 04 finished without "STOPPED" (step 4)
- [ ] DNS A record points at the VPS (step 5)
- [ ] HTTPS certificate issued: script 05 (step 5)
- [ ] Daily backups on: script 06 (step 6)
- [ ] Email (SMTP) filled in, `ADMIN_EMAILS` set (step 7)
- [ ] Google redirect URI for the domain added; `GOOGLE_*` filled in (step 7)
- [ ] `smoke_test.py https://avenzonet.com`: all checks pass (step 8)
- [ ] Super Admin: two-step sign-in turned on
- [ ] Password sign-in for SSH turned off: script 07 (step 9)
- [ ] Hostinger VPS backups on; a backup copy downloaded to your computer
- [ ] bKash / Nagad sandbox tests, then live credentials with `*_SANDBOX=False`
- [ ] One real order with each payment method and courier

---

## 2. Step by step

### Step 1: the VPS (hPanel)

1. hPanel > **VPS** > your server > **OS & Panel** > **Operating system**: choose plain **Ubuntu 24.04** (not a
   template with a control panel or OpenLiteSpeed; these scripts use Nginx). Only do this on a new, empty VPS:
   changing the OS erases the server.
2. Note the server's **IPv4 address** (VPS overview page). Below it is written as `SERVER_IP`.
3. If hPanel's **Firewall** for the VPS is switched on, allow ports 22, 80 and 443. The server also gets its own
   firewall in script 01.

### Step 2: SSH key (sign in to the server without a password)

On your computer, in PowerShell:

```powershell
ssh-keygen -t ed25519 -C "avenzonet-vps"
```

Press Enter for the default place, and choose a passphrase. This makes two files in the `.ssh` folder of your Windows user folder:

- `id_ed25519`: your **private** key. Never send it to anyone, including me or Hostinger support.
- `id_ed25519.pub`: the **public** key. This one is safe to share.

Show the public key with `Get-Content $HOME\.ssh\id_ed25519.pub`, copy the whole line, and in hPanel go to
**VPS > Settings > SSH keys > Add SSH key** and paste it. Then sign in:

```powershell
ssh root@SERVER_IP
```

The first time, type `yes` to trust the server. You should get a `root@...:~#` prompt without being asked for
the root password.

### Step 3: package the shop (on your computer)

**Decision needed.** Your current database has demo products and 5 test orders from your own account. Choose:

- **Move everything** (accounts, orders, products, settings, photos): then remove the demo products and test orders
  in the dashboard later; or
- **Start empty** (recommended if all orders so far were tests): only your Super Admin account is created on the
  server.

In the project folder:

```powershell
.venv\Scripts\python deploy\make_release.py --with-data   # move everything
.venv\Scripts\python deploy\make_release.py               # start empty (code only)
```

Upload what it made (the exact file names are printed):

```powershell
scp dist\shop-release-XXXX.tar.gz root@SERVER_IP:/root/
scp dist\shop-data-XXXX.json dist\shop-media-XXXX.tar.gz root@SERVER_IP:/root/   # only when moving data
```

The data file contains customer details and password hashes: after the upload, delete it from `dist`.

### Step 4: install (on the server)

```bash
ssh root@SERVER_IP
mkdir -p /root/setup && tar -xzf /root/shop-release-XXXX.tar.gz -C /root/setup
cd /root/setup/deploy/scripts
bash 01-system.sh                                    # packages, user, firewall, security updates
bash 02-database.sh                                  # PostgreSQL database with a random password
bash 03-app.sh /root/shop-release-XXXX.tar.gz        # code, Python packages, migrations, static files
bash import-data.sh /root/shop-data-XXXX.json /root/shop-media-XXXX.tar.gz   # only when moving data
shop-manage createsuperuser                          # only when starting empty
bash 04-web.sh                                       # website, worker and Nginx
```

Each script stops with a red **STOPPED** message if something is wrong; nothing is half-changed. Send me that
message (never the contents of `/etc/shop/shop.env`).

### Step 5: point the domain at the server, then HTTPS

hPanel > **Domains** > avenzonet.com > **DNS / Nameservers** > **DNS records**:

- Edit the **A** record with name **@**: set it to `SERVER_IP` (it now points at the parking page 2.57.91.91).
- **www**: keep the CNAME to `avenzonet.com` (or add an A record `www` -> `SERVER_IP`).
- Delete any other **A** or **AAAA** record for `@` or `www` that points elsewhere.

Wait until `nslookup avenzonet.com` on your computer shows `SERVER_IP` (minutes, sometimes a few hours). Then on the
server:

```bash
bash 05-https.sh your-email@example.com
```

This gets the certificate for both names and switches Nginx to HTTPS:

- `https://avenzonet.com` is the main address;
- `http://` and `https://www.` addresses redirect to it;
- the certificate renews itself.

### Step 6: backups

```bash
bash 06-backups.sh
```

This gives a daily database copy and photo archive in `/var/lib/shop/backups`. Those copies stay on the same
server, so also:

- In hPanel, turn on the VPS's automatic backups / snapshots.
- Every week, download copies to your computer:
  `scp root@SERVER_IP:/var/lib/shop/backups/db-*.dump .`

To restore a database backup (this replaces the live data, so only after asking):

```bash
systemctl stop shop-web shop-worker
runuser -u postgres -- pg_restore --clean --if-exists --no-owner --role=shop -d shop /var/lib/shop/backups/db-XXXX.dump
systemctl start shop-web shop-worker
```

### Step 7: settings (`/etc/shop/shop.env`)

```bash
nano /etc/shop/shop.env        # Ctrl+O, Enter to save; Ctrl+X to close
systemctl restart shop-web shop-worker
```

Fill in, typing them on the server (never in chat):

- **Email.** If your domain has Hostinger email: `EMAIL_HOST=smtp.hostinger.com`, port 587, the mailbox address and
  its password, and `DEFAULT_FROM_EMAIL`. Also set `ADMIN_EMAILS` to get server error reports.
- **Google.** In Google Cloud Console, add `https://avenzonet.com/account/google/callback/` to the OAuth client's
  redirect URIs and `avenzonet.com` to the consent screen's authorized domains. Then publish the consent screen so
  every customer can use it, and fill in `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.
- **bKash / Nagad.**
  - Keep `*_SANDBOX=True` with sandbox credentials, place test payments, then switch to live credentials and `False`.
  - The gateways send customers back to `https://avenzonet.com/payments/callback/...`.
  - Ask Nagad whether they need your server's IP address on their allow-list.
- **Couriers, SMS**: as in the main README.

### Step 8: test the live site

On your computer:

```powershell
python deploy\smoke_test.py https://avenzonet.com
```

It checks:

- HTTPS, the redirects and the certificate;
- security headers;
- home, listing and product pages;
- photos and static files;
- adding to the bag and opening checkout (no order is placed);
- customer, Google and admin sign-in pages, and that the admin pages and payment callback refuse strangers;
- 404 page, sitemap and the mobile layout.

All checks must pass. Then sign in at `https://avenzonet.com/dashboard/login/` and place one Cash on Delivery order
yourself.

### Step 9: lock SSH to your key (recommended)

```bash
bash 07-ssh-hardening.sh
```

It refuses to run unless your key is installed. Keep your current window open and test a new `ssh root@SERVER_IP`
from a second window before closing the first.

---

## 3. Everyday server tasks

| Task | Command (on the server) |
|---|---|
| Is everything running? | `systemctl status shop-web shop-worker nginx postgresql --no-pager` |
| Website log (errors, requests) | `journalctl -u shop-web -n 100 --no-pager` |
| Worker log | `journalctl -u shop-worker -n 100 --no-pager` |
| Restart after editing settings | `systemctl restart shop-web shop-worker` |
| Django commands | `shop-manage check_stock`, `shop-manage changepassword you@example.com` |
| Backup now | `/usr/local/sbin/shop-backup` |
| Disk space | `df -h /` |

**Updating the shop.**

1. On your computer, run `make_release.py` (without `--with-data`) and upload the new `.tar.gz` file.
2. On the server:

```bash
rm -rf /root/setup && mkdir /root/setup && tar -xzf /root/shop-release-NEW.tar.gz -C /root/setup
bash /root/setup/deploy/scripts/03-app.sh /root/shop-release-NEW.tar.gz
```

This backs up the database first, then migrates and restarts. If something is wrong:
`bash /root/setup/deploy/scripts/rollback.sh`.

---

## 4. What was tested, and what can only be tested on the server

Tested on this computer:

- The whole test suite: 78 tests on SQLite and on PostgreSQL 16.
- The data move (identical counts, original IDs kept), and a second import being refused.
- `check --deploy` and `collectstatic`.
- A production rehearsal (`DEBUG=False`, PostgreSQL, built static files, HTTPS headers as Nginx sends them):
  `smoke_test.py` passed 28 of 28.
- `pg_dump` backup and restore.
- All shell scripts checked with `bash -n` and ShellCheck.

Only possible on the VPS:

- Running the scripts on Ubuntu, Gunicorn, the Nginx configuration (`nginx -t` runs inside the scripts) and
  Let's Encrypt.
- The live HTTPS test.

The site is not called "deployed" until `smoke_test.py https://avenzonet.com` passes.
