"""Sneakers, the first department of the footwear store (2026-12), and its twelve brand-neutral style subcategories.

Used by the footwear_store command (a new shop) and mirrored in migration 0012 (an existing footwear shop). Only adds:
a category that already has one of these web addresses is left exactly as the owner set it, and no product is moved.
"""
DEPARTMENT = {"slug": "sneakers", "name": "Sneakers", "description": "Court, canvas, suede, skate, basketball and "
              "running sneakers in EU sizes."}
STYLES = [  # (web address, name, menu heading)
    ("sneakers-retro-court-gum-sole", "Retro Court & Gum-Sole", "Court & classic"),
    ("sneakers-classic-court-leather", "Classic Court & Leather", "Court & classic"),
    ("sneakers-suede", "Suede Sneakers", "Court & classic"),
    ("sneakers-canvas", "Canvas Sneakers", "Court & classic"),
    ("sneakers-platform", "Platform Sneakers", "Statement"),
    ("sneakers-chunky-layered", "Chunky & Layered Sneakers", "Statement"),
    ("sneakers-skate", "Skate Sneakers", "Sport"),
    ("sneakers-basketball", "Basketball Sneakers", "Sport"),
    ("sneakers-running-mesh", "Running & Mesh Sneakers", "Sport"),
    ("sneakers-walking-training", "Walking & Training Sneakers", "Sport"),
    ("sneakers-slip-on", "Slip-On Sneakers", "Everyday"),
    ("sneakers-everyday", "Everyday Sneakers", "Everyday"),
]


def add_sneakers(Category, note=lambda text: None):
    """Creates what is missing. Category: the model (the real one, or the historical one in a migration)."""
    department = Category.objects.filter(slug=DEPARTMENT["slug"]).first()
    if department is None:
        department = Category.objects.create(
            slug=DEPARTMENT["slug"], name=DEPARTMENT["name"], description=DEPARTMENT["description"],
            needs_size=True, is_active=True, order=0)
        note(f"new department: {department.name}")
    for order, (slug, name, group) in enumerate(STYLES, 1):
        if not Category.objects.filter(slug=slug).exists():
            Category.objects.create(slug=slug, name=name, parent=department, group=group, style="sneakers",
                                    is_active=True, order=order)
            note(f"new subcategory: {department.name} / {name}")
    return department
