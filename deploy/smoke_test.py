"""Check a running shop from the outside, the way a visitor's browser would. Standard library only.

    python deploy/smoke_test.py https://avenzonet.com
    python deploy/smoke_test.py https://avenzonet.com --via http://127.0.0.1:8020   (local rehearsal: requests go to
        the given server, dressed as HTTPS requests for the domain, the way Nginx passes them on)
    python deploy/smoke_test.py https://NAME.onrender.com --preview   (a PREVIEW_MODE website: also checks the
        banner, that search engines are told to stay away, and that checkout refuses orders)

Read-only apart from one thing: it puts one item in a new, anonymous shopping bag (no order is placed, no payment,
no account). Exit code 0 = every check passed.
"""
import argparse
import http.client
import re
import socket
import ssl
import sys
import time
import urllib.parse
from datetime import datetime, timezone

MOBILE_UA = ("Mozilla/5.0 (iPhone; CPU iPhone OS 17_5 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "
             "Version/17.5 Mobile/15E148 Safari/604.1")
DESKTOP_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131 Safari/537.36"


class Site:
    def __init__(self, base, via=None):
        self.base = base.rstrip("/")
        parts = urllib.parse.urlsplit(self.base)
        self.scheme, self.host = parts.scheme, parts.hostname
        self.via = urllib.parse.urlsplit(via) if via else None
        self.cookies = {}
        self.results = []

    def request(self, method, url, body=None, headers=None, ua=DESKTOP_UA):
        """One request, redirects NOT followed. url may be a path or a full URL."""
        if url.startswith("/"):
            url = self.base + url
        parts = urllib.parse.urlsplit(url)
        path = parts.path + (f"?{parts.query}" if parts.query else "")
        head = {"User-Agent": ua, "Accept": "text/html,*/*", "Host": parts.netloc, **(headers or {})}
        if self.cookies:
            head["Cookie"] = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
        if self.via:  # local rehearsal: talk to the given server, as Nginx would
            conn = http.client.HTTPConnection(self.via.hostname, self.via.port or 80, timeout=30)
            head.update({"X-Forwarded-Proto": parts.scheme, "X-Forwarded-For": "203.0.113.10"})
        elif parts.scheme == "https":
            conn = http.client.HTTPSConnection(parts.hostname, parts.port or 443, timeout=30,
                                               context=ssl.create_default_context())
        else:
            conn = http.client.HTTPConnection(parts.hostname, parts.port or 80, timeout=30)
        started = time.perf_counter()
        conn.request(method, path, body=body, headers=head)
        resp = conn.getresponse()
        data = resp.read()
        resp.elapsed_ms = (time.perf_counter() - started) * 1000
        resp.text = data.decode("utf-8", "replace")
        resp.body = data
        for name, value in resp.getheaders():
            if name.lower() == "set-cookie":
                key, _, rest = value.partition("=")
                self.cookies[key.strip()] = rest.split(";", 1)[0]
        conn.close()
        return resp

    def check(self, name, passed, detail=""):
        self.results.append((name, bool(passed), detail))
        print(f"{'PASS' if passed else 'FAIL'}  {name}{('  - ' + detail) if detail else ''}")
        return passed


def run(site, with_tls_checks, preview=False):
    c = site.check
    home = site.request("GET", "/")
    c("Home page", home.status == 200, f"{home.status}, {home.elapsed_ms:.0f} ms")
    h = {k.lower(): v for k, v in home.getheaders()}
    if site.scheme == "https":
        c("HTTPS enforced by browsers (HSTS)", "max-age=" in h.get("strict-transport-security", ""),
          h.get("strict-transport-security", "missing"))
    c("Security headers", "script-src 'self'" in h.get("content-security-policy", "") and
      h.get("x-content-type-options") == "nosniff" and h.get("x-frame-options") == "DENY")
    c("No server error details shown", "Traceback" not in home.text and "DEBUG = True" not in home.text)

    if with_tls_checks:
        r = site.request("GET", f"http://{site.host}/")
        c("http:// redirects to https://", r.status == 301 and r.getheader("Location", "").startswith(site.base),
          f"{r.status} -> {r.getheader('Location')}")
        r = site.request("GET", f"https://www.{site.host}/new-arrivals/?x=1")
        c("www redirects to the main address", r.status == 301 and
          r.getheader("Location") == f"{site.base}/new-arrivals/?x=1", f"{r.status} -> {r.getheader('Location')}")
        cert = ssl.create_default_context().wrap_socket(socket.create_connection((site.host, 443), timeout=15),
                                                        server_hostname=site.host).getpeercert()
        expires = datetime.strptime(cert["notAfter"], "%b %d %H:%M:%S %Y %Z").replace(tzinfo=timezone.utc)
        days = (expires - datetime.now(timezone.utc)).days
        c("HTTPS certificate valid", days > 7, f"{days} days left, issued by {dict(x[0] for x in cert['issuer'])['organizationName']}")

    listing = site.request("GET", "/new-arrivals/")
    c("Product listing", listing.status == 200, f"{listing.status}, {listing.elapsed_ms:.0f} ms")
    slugs = re.findall(r'href="/product/([\w-]+)/"', listing.text) or re.findall(r'href="/product/([\w-]+)/"', home.text)
    product = None
    if c("Products are listed", bool(slugs), f"{len(set(slugs))} on the page"):
        product = site.request("GET", f"/product/{slugs[0]}/")
        c("Product page", product.status == 200, f"/product/{slugs[0]}/ {product.status}, {product.elapsed_ms:.0f} ms")

    css = re.search(r'href="(/static/[^"]+\.css)"', home.text)
    if c("Stylesheet linked", css):
        r = site.request("GET", css.group(1))
        c("Static files served", r.status == 200 and len(r.body) > 1000, f"{css.group(1)} {r.status}, "
          f"cache: {r.getheader('Cache-Control')}")
    img = re.search(r'(?:src|srcset)="(/media/[^" ]+)', home.text + (product.text if product else ""))
    if c("Uploaded photos linked", img):
        r = site.request("GET", img.group(1))
        c("Uploaded photos served", r.status == 200 and r.getheader("Content-Type", "").startswith("image/"),
          f"{img.group(1)} {r.status} {r.getheader('Content-Type')}")

    # Cart: add one in-stock item to a new anonymous bag, then open the bag and the checkout (no order is placed).
    if product is not None and product.status == 200:
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', product.text)
        variants = re.findall(r'&quot;id&quot;:(\d+),[^}]*?&quot;stock&quot;:(\d+)', product.text)
        in_stock = [v for v, s in variants if int(s) > 0]
        if c("Product has an option in stock", token and in_stock, f"{len(in_stock)} of {len(variants)}"):
            body = urllib.parse.urlencode({"csrfmiddlewaretoken": token.group(1), "variant": in_stock[0],
                                           "quantity": 1})
            r = site.request("POST", "/cart/add/", body, {
                "Content-Type": "application/x-www-form-urlencoded", "Origin": site.base,
                "Referer": f"{site.base}/product/{slugs[0]}/"})
            c("Add to bag", r.status in (200, 302), str(r.status))
    cart = site.request("GET", "/cart/")
    c("Shopping bag", cart.status == 200 and "/product/" in cart.text, f"{cart.status}")
    checkout = site.request("GET", "/checkout/")
    c("Checkout page", checkout.status == 200 and "Cash on delivery" in checkout.text.replace("Cash on Delivery",
                                                                                             "Cash on delivery"),
      f"{checkout.status}, {checkout.elapsed_ms:.0f} ms")

    for path, name in (("/account/login/", "Customer sign-in"), ("/account/register/", "Create account"),
                       ("/dashboard/login/", "Admin sign-in")):
        r = site.request("GET", path)
        google = "shown" if 'class="gsi"' in r.text else "hidden"
        c(name, r.status == 200, f"{r.status}, Google button {google}")
    r = site.request("GET", "/account/google/callback/?code=forged&state=forged")
    c("Google callback refuses a forged answer", r.status == 302 and "/account/login/" in r.getheader("Location", ""),
      f"{r.status} -> {r.getheader('Location')}")
    for path in ("/dashboard/", "/dashboard/orders/", "/dashboard/staff/"):
        r = site.request("GET", path)
        c(f"Admin page {path} needs sign-in", r.status == 302 and "/dashboard/login/" in r.getheader("Location", ""),
          f"{r.status} -> {r.getheader('Location')}")
    r = site.request("GET", "/admin/")
    c("Django admin needs sign-in", r.status == 302, f"{r.status} -> {r.getheader('Location')}")
    r = site.request("GET", "/payments/callback/NOT-A-REAL-PAYMENT/?status=success&paymentID=fake")
    c("Payment callback rejects a fake payment", r.status in (302, 400, 403, 404) and r.status < 500, str(r.status))

    r = site.request("GET", "/robots.txt")
    if preview:
        blocked = any(line.strip() == "Disallow: /" for line in r.text.splitlines())
        c("robots.txt keeps search engines away", r.status == 200 and blocked, str(r.status))
        c("Preview banner shown", "Preview website" in home.text)
        c("Pages marked noindex", "noindex" in h.get("x-robots-tag", ""), h.get("x-robots-tag", "missing"))
        page = site.request("GET", "/checkout/")
        token = re.search(r'name="csrfmiddlewaretoken" value="([^"]+)"', page.text)
        # An empty form: even on a real shop this could never create an order.
        r = site.request("POST", "/checkout/", urllib.parse.urlencode(
            {"csrfmiddlewaretoken": token.group(1) if token else ""}), {
            "Content-Type": "application/x-www-form-urlencoded", "Origin": site.base, "Referer": f"{site.base}/checkout/"})
        c("Checkout refuses orders", r.status == 302 and "/cart/" in r.getheader("Location", ""),
          f"{r.status} -> {r.getheader('Location')}")
    else:
        c("robots.txt", r.status == 200 and "Sitemap" in r.text, str(r.status))
    r = site.request("GET", "/sitemap.xml")
    c("sitemap.xml", r.status == 200 and "<urlset" in r.text, str(r.status))
    r = site.request("GET", "/this-page-does-not-exist/")
    c("Missing page shows 404", r.status == 404, str(r.status))
    r = site.request("GET", "/", ua=MOBILE_UA)
    c("Phone visitors get the mobile layout", r.status == 200 and 'name="viewport"' in r.text and
      "width=device-width" in r.text, str(r.status))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("url", help="the shop's address, for example https://avenzonet.com")
    parser.add_argument("--via", help="send the requests to this local server instead (rehearsal)")
    parser.add_argument("--preview", action="store_true", help="the site runs with PREVIEW_MODE=True")
    args = parser.parse_args()
    site = Site(args.url, args.via)
    print(f"Checking {site.base}" + (f" through {args.via}" if args.via else "") + "\n")
    try:
        run(site, with_tls_checks=not args.via and site.scheme == "https" and not args.preview, preview=args.preview)
    except (OSError, ssl.SSLError) as exc:
        site.check("Connection", False, str(exc))
    failed = [r for r in site.results if not r[1]]
    print(f"\n{len(site.results) - len(failed)} of {len(site.results)} checks passed.")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
