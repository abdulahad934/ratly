"""
============================================================
  STORE CONFIGURATION - the ONE file to edit for your brand
============================================================
Change the name, logo, slogan, colours, contact details and delivery
charges here, then restart the website. Nothing else needs editing.
"""

BRAND = {
    "name": "AVENZO",
    "slogan": "Gadgets, electronics and consumer products, sold directly by AVENZO",
    # Optional logo image: put it in static/img/ and write e.g. "img/logo.svg".
    # Leave empty to show the brand name as text.
    "logo": "img/avenzo-logo.svg",
    "description": ("Smart gadgets, electronics, shoes, bags, watches and innovative consumer products, "
                    "at retail and wholesale prices, delivered across Bangladesh."),
    # Order numbers start with this (letters only, keep it short).
    "order_prefix": "FS",
}

COLORS = {
    "brand": "#123c31",       # announcement bar, main buttons, footer
    "ink": "#14201b",         # headings
    "ivory": "#ffffff",       # page background
    "beige": "#f2f4ef",       # soft background for alternate sections
    "sand": "#d8ddd5",        # borders
    "gold": "#f4ae1a",        # marigold accent: sale, badges, highlights
    "gold_dark": "#855600",   # accent text on light backgrounds
    "text": "#27312c",
    "muted": "#5d6862",
}

# Short messages that take turns in the bar at the very top. Add or remove lines freely.
ANNOUNCEMENTS = [
    "Free delivery on orders over ৳5,000",
    "Cash on Delivery in all 64 districts",
    "Changed your mind? Return it within 7 days",
]

CONTACT = {
    # PLACEHOLDERS: replace with your real details before launch.
    "phone": "+880 1XXX-XXXXXX",
    "email": "hello@example.com",
    "address": "Dhaka, Bangladesh",
    "hours": "Saturday to Thursday, 10am - 8pm",
    # Links left empty are hidden on the website.
    "facebook": "",
    "instagram": "",
    "whatsapp": "",
}

DELIVERY = {
    "inside_dhaka": 80,             # BDT
    "outside_dhaka": 130,           # BDT
    "free_over": 5000,              # free delivery from this order value; 0 = never free
    "inside_dhaka_days": "1-2 working days",
    "outside_dhaka_days": "3-5 working days",
}

RETURN_DAYS = 7

# Unpaid bKash/Nagad orders are cancelled (and stock released) after this time
# whenever "python manage.py expire_unpaid_orders" runs.
UNPAID_ORDER_MINUTES = 60
