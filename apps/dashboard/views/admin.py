"""Reports, store settings, staff, audit log, sign-ins, backups and jobs."""
import secrets

from django import forms
from django.contrib import messages
from django.contrib.auth.models import Group, Permission
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.models import User
from apps.core.models import SiteSettings
from apps.core.site import COLOR_KEYS, load_settings

from .. import reports
from ..access import staff, superuser
from ..audit import audit, diff, snapshot
from ..backup import backup_files
from ..common import badge, dates, link, page, records, search, select, tab
from ..exports import respond
from ..filters import date_range, get
from ..jobs import enqueue
from ..models import AdminGoogleAccess, AuditLog, Job, LoginEvent
from ..roles import DESCRIPTIONS, ROLES, SUPER_ADMIN


# --- Reports ---

@staff("dashboard.view_reports")
def report_index(request):
    name = get(request.GET, "report") or "sales"
    if name not in reports.REPORTS:
        name = "sales"
    title, fn, perm = reports.REPORTS[name]
    if not request.user.has_perm(perm):
        raise PermissionDenied
    if fmt := get(request.GET, "export"):
        if not request.user.has_perm("dashboard.export_data"):
            raise PermissionDenied
        return respond(request, "report", name, request.GET.dict(), fmt) or redirect("dashboard:downloads")
    result = reports.run_report(name, {**request.GET.dict(), "_costs": request.user.has_perm("dashboard.view_finance")})
    context = {"result": result, "name": name, "title": title, "start": result["start"], "end": result["end"],
               "tabs": [(key, t) for key, (t, _, p) in reports.REPORTS.items() if request.user.has_perm(p)],
               "can_export": request.user.has_perm("dashboard.export_data"),
               "groups": [(key, label.replace(" starting", "")) for key, (label, _) in reports.GROUPS.items()]}
    if name == "sales":
        from .. import charts
        rows = reports.daily(result["start"], result["end"], previous=True)["rows"]
        context["chart"] = charts.line_chart(rows, title="Sales by day")
        context["summary"] = reports.summary(result["start"], result["end"])
        context["top"] = reports.top_products(result["start"], result["end"])
        context["methods"] = reports.by_method(result["start"], result["end"])
    if name == "traffic":
        from apps.marketing.models import DailyVisit
        from .. import charts
        context["sources"] = DailyVisit.Source.choices
        context["source_name"] = DailyVisit.Source(result["source"]).label
        for key, label in (("visitors", "Unique visitors per day"), ("views", "Page views per day")):
            context[f"{key}_chart"] = charts.bar_chart([{"day": r["day"], "value": r[key] or 0} for r in result["days"]],
                                                        title=label)
    return page(request, "dashboard/reports.html", "reports", "Reports", context, [("Reports", None)])


@staff("dashboard.view_reports")
def report_csv(request):
    """Kept for old links: the sales orders list as CSV."""
    if not request.user.has_perm("dashboard.export_data"):
        raise PermissionDenied
    from django.http import HttpResponse
    from ..exports import safe_cell
    import csv
    start, end = reports.report_range(request.GET)
    response = HttpResponse("﻿", content_type="text/csv; charset=utf-8")
    response["Content-Disposition"] = f'attachment; filename="sales-{start}-to-{end}.csv"'
    writer = csv.writer(response)
    writer.writerow(["Order", "Date", "Customer", "Mobile", "District", "Status", "Payment method", "Payment status",
                     "Subtotal", "Discount", "Delivery", "Total"])
    for o in reports.sales(start, end).order_by("created_at"):
        writer.writerow([safe_cell(v) for v in (
            o.number, o.created_at, o.full_name, o.phone, o.district, o.get_status_display(),
            o.get_payment_method_display(), o.get_payment_status_display(), o.subtotal, o.discount,
            o.delivery_charge, o.total)])
    audit(request, "export", f"Downloaded sales CSV {start} to {end}")
    return response


# --- Store settings ---

SECTIONS = [
    ("Brand", ["brand_name", "slogan", "description", "logo", "favicon", "order_prefix"]),
    ("Colours", [f"color_{k}" for k in COLOR_KEYS]),
    ("Storefront text", ["announcements", "footer_text"]),
    ("Homepage", ["hero_autoplay", "app_store_url", "play_store_url"]),
    ("Contact and social media", ["contact_phone", "contact_email", "contact_address", "contact_hours", "facebook",
                                  "instagram", "youtube", "tiktok", "whatsapp"]),
    ("Search engines", ["seo_title", "seo_description", "share_image"]),
    ("Delivery and returns", ["delivery_inside_dhaka", "delivery_outside_dhaka", "free_delivery_over",
                              "inside_dhaka_days", "outside_dhaka_days", "return_days", "unpaid_order_minutes"]),
    ("Customers", ["vip_spend"]),
    ("Advertising tracking", ["facebook_pixel_id", "google_analytics_id"]),
    ("Text messages", ["sms_order_placed", "sms_order_shipped", "sms_order_delivered"]),
]


class SettingsForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = [f for _, fields in SECTIONS for f in fields]
        widgets = {**{f"color_{k}": forms.TextInput(attrs={"type": "color"}) for k in COLOR_KEYS},
                   "announcements": forms.Textarea(attrs={"rows": 4}), "description": forms.Textarea(attrs={"rows": 2}),
                   "seo_description": forms.Textarea(attrs={"rows": 2})}


@staff("dashboard.manage_settings")
def store_settings(request):
    from apps.marketing.sms import is_configured
    instance = load_settings()
    before = snapshot(instance, SettingsForm.Meta.fields)
    form = SettingsForm(request.POST or None, request.FILES or None, instance=instance)
    if request.method == "POST" and form.is_valid():
        form.save()
        audit(request, "settings", "Changed store settings", instance, diff(before, snapshot(instance,
                                                                                            SettingsForm.Meta.fields)))
        messages.success(request, "Settings saved. The shop shows the changes straight away.")
        return redirect("dashboard:settings")
    sections = [(title, [form[f] for f in fields]) for title, fields in SECTIONS]
    return page(request, "dashboard/settings.html", "settings", "Store settings", {
        "form": form, "sections": sections, "sms_ready": is_configured()}, [("Store settings", None)])


# --- Staff ---

class StaffForm(forms.Form):
    email = forms.EmailField()
    first_name = forms.CharField(max_length=150, required=False)
    last_name = forms.CharField(max_length=150, required=False)
    role = forms.ChoiceField(choices=[])
    is_active = forms.BooleanField(label="Can sign in", required=False, initial=True)
    google = forms.BooleanField(
        label="Allow \"Sign in with Google\"", required=False,
        help_text="Only for the Google account with exactly this email address, verified by Google. Untick to revoke.")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["role"].choices = [(name, f"{name}: {DESCRIPTIONS.get(name, '')}")
                                       for name in Group.objects.order_by("name").values_list("name", flat=True)]


def people_tabs(current):
    return [tab("Staff", reverse("dashboard:staff"), current == "staff", User.objects.filter(is_staff=True).count()),
            tab("Roles and permissions", reverse("dashboard:roles"), current == "roles", Group.objects.count())]


def log_tabs(user, current):
    """Notifications, the activity log and sign-ins, as far as this person may open them."""
    out = [tab("Needs attention", reverse("dashboard:notifications_page"), current == "notes")]
    if user.has_perm("dashboard.view_auditlog"):
        out.append(tab("Activity log", reverse("dashboard:audit"), current == "audit"))
    if user.is_superuser:
        out.append(tab("Sign-ins", reverse("dashboard:logins"), current == "logins"))
    return out


@superuser
def staff_list(request):
    found = User.objects.filter(is_staff=True).select_related("admin_google").prefetch_related("groups").order_by(
        "-is_superuser", "email")
    return records(
        request, active="staff", title="Staff", queryset=found, tabs=people_tabs("staff"),
        columns=[("Staff member", None, ""), ("Name", None, ""), ("Role", None, ""), ("Two-step sign-in", None, ""),
                 ("Google sign-in", None, ""), ("Last sign-in", None, ""), ("Status", None, "")],
        row=lambda u: [link(u.email, reverse("dashboard:staff_edit", args=[u.pk]), panel=True), u.get_full_name() or "-",
                       SUPER_ADMIN if u.is_superuser else ", ".join(g.name for g in u.groups.all()) or "No role",
                       "On" if hasattr(u, "two_factor") and u.two_factor.confirmed else "Off",
                       "Approved" if hasattr(u, "admin_google") else "Off", u.last_login or "Never",
                       badge("active" if u.is_active else "blocked", "Active" if u.is_active else "Blocked")],
        actions=[{"label": "Add staff member", "url": reverse("dashboard:staff_new"), "icon": "plus", "panel": True}],
        intro="Each person signs in with their own email and password and sees only what their role allows. "
              "Customers who later become staff keep their account.")


@superuser
def staff_edit(request, pk=None):
    member = get_object_or_404(User, pk=pk, is_staff=True) if pk else None
    initial = {}
    if member:
        initial = {"email": member.email, "first_name": member.first_name, "last_name": member.last_name,
                   "role": SUPER_ADMIN if member.is_superuser else (member.groups.values_list("name", flat=True).first()
                                                                    or ""), "is_active": member.is_active,
                   "google": AdminGoogleAccess.objects.filter(user=member).exists()}
    form = StaffForm(request.POST or None, initial=initial)
    temporary = None
    if request.method == "POST" and form.is_valid():
        d = dict(form.cleaned_data)  # a copy: add_error() below removes fields from cleaned_data
        email = d["email"].strip().lower()
        if member is None:
            existing = User.objects.filter(email__iexact=email).first()
            if existing and existing.is_staff:
                form.add_error("email", "This person is already staff.")
        if member and member.pk == request.user.pk and (d["role"] != SUPER_ADMIN or not d["is_active"]):
            form.add_error("role", "You cannot remove your own Super Admin access. Ask another Super Admin.")
        if member and member.is_superuser and d["role"] != SUPER_ADMIN and \
                not User.objects.filter(is_superuser=True, is_active=True).exclude(pk=member.pk).exists():
            form.add_error("role", "The shop needs at least one active Super Admin.")
        if not form.errors:
            with transaction.atomic():
                if member is None:
                    member = User.objects.filter(email__iexact=email).first()
                    if member is None:
                        temporary = secrets.token_urlsafe(12)
                        member = User.objects.create_user(email, temporary)
                member.email = email
                member.first_name, member.last_name = d["first_name"], d["last_name"]
                member.is_staff, member.is_active = True, d["is_active"]
                member.is_superuser = d["role"] == SUPER_ADMIN
                member.save()
                member.groups.set(Group.objects.filter(name=d["role"]))
                had_google = AdminGoogleAccess.objects.filter(user=member).exists()
                if d["google"] and not had_google:
                    AdminGoogleAccess.objects.create(user=member, approved_by=request.user)
                elif not d["google"] and had_google:
                    AdminGoogleAccess.objects.filter(user=member).delete()
            audit(request, "staff_save", f"{'Added' if not pk else 'Changed'} staff member {email} ({d['role']})",
                  member, {"role": (initial.get("role", ""), d["role"]),
                           "active": (str(initial.get("is_active", "")), str(d["is_active"])),
                           "google_sign_in": ("Approved" if had_google else "Off", "Approved" if d["google"] else "Off")})
            if d["google"] != had_google:
                audit(request, "google_approve" if d["google"] else "google_revoke",
                      f"{'Approved' if d['google'] else 'Revoked'} Google sign-in for {email}", member)
            if temporary:
                return page(request, "dashboard/staff_created.html", "staff", "Staff member added", {
                    "member": member, "password": temporary}, [("Staff", reverse("dashboard:staff")), ("Added", None)])
            messages.success(request, "Saved.")
            return redirect("dashboard:staff")
    return page(request, "dashboard/form.html", "staff", member.email if member else "Add staff member", {
        "form": form, "submit": "Save", "cancel": reverse("dashboard:staff"),
        "remove": {"url": reverse("dashboard:staff_remove", args=[member.pk]), "label": "Remove staff access",
                   "confirm": f"Remove staff access from {member.email}? Their customer account remains."}
        if member and member.pk != request.user.pk else None,
        "intro": "" if member else "A new person gets a one-time password to give them in person. They change it "
                                   "after signing in. If the email already has a customer account, it becomes staff "
                                   "and keeps its password."},
        [("Staff", reverse("dashboard:staff")), (member.email if member else "Add", None)])


@require_POST
@superuser
def staff_remove(request, pk):
    member = get_object_or_404(User, pk=pk, is_staff=True)
    if member.pk == request.user.pk:
        messages.error(request, "You cannot remove yourself.")
        return redirect("dashboard:staff_edit", pk)
    member.is_staff = member.is_superuser = False
    member.save(update_fields=["is_staff", "is_superuser"])
    member.groups.clear()
    AdminGoogleAccess.objects.filter(user=member).delete()  # their admin Google sign-in goes too
    audit(request, "staff_remove", f"Removed staff access from {member.email}", member)
    messages.success(request, "Staff access removed. Their customer account remains.")
    return redirect("dashboard:staff")


def _pk(value):
    """A posted id, or 0 when it is missing or not a number (no server error on tampered forms)."""
    return int(value) if str(value or "").isdecimal() else 0


AREAS = [  # app, heading, what it covers
    ("orders", "Orders", "Orders, refunds and coupons"), ("catalog", "Products", "Products, categories, sizes, stock figures and reviews"),
    ("stock", "Inventory", "Stock changes, warehouses, suppliers and purchase orders"),
    ("marketplace", "Messages and requests", "Conversations, quotation requests and sample requests"),
    ("couriers", "Shipping", "Shipments and courier payments"), ("payments", "Payments", "Online payments"),
    ("finance", "Expenses", "Running costs"), ("marketing", "Marketing", "Campaigns and sales"),
    ("accounts", "Customers", "Customer accounts, groups and notes"),
    ("core", "Website content", "Banners, pages, gallery, contact messages and subscribers"),
    ("cart", "Bags", "Abandoned carts and wishlists"), ("dashboard", "Reports and settings", "Reports, exports, settings and the activity log")]


@superuser
def roles(request):
    groups = list(Group.objects.order_by("name").prefetch_related("permissions"))
    apps = [app for app, _, _ in AREAS]
    perms = list(Permission.objects.filter(content_type__app_label__in=apps).select_related("content_type").order_by(
        "content_type__app_label", "content_type__model", "codename"))
    if request.method == "POST" and request.POST.get("action") == "create":
        name = " ".join(request.POST.get("name", "").split())[:150]
        if not name or Group.objects.filter(name__iexact=name).exists():
            messages.error(request, "Give the role a new, unused name.")
            return redirect("dashboard:roles")
        group = Group.objects.create(name=name)
        source = Group.objects.filter(pk=_pk(request.POST.get("copy"))).exclude(name=SUPER_ADMIN).first()
        if source:
            group.permissions.set(source.permissions.all())
        audit(request, "role_create", f"Created role {name}" + (f" (copied from {source.name})" if source else ""), group)
        messages.success(request, f"Role {name} created. Tick its permissions below.")
        return redirect(reverse("dashboard:roles") + f"?role={group.pk}")
    if request.method == "POST" and request.POST.get("action") == "delete":
        group = get_object_or_404(Group, pk=_pk(request.POST.get("group")))
        if group.name in ROLES or group.user_set.exists():
            messages.error(request, "Only custom roles without staff members can be deleted.")
        else:
            audit(request, "role_delete", f"Deleted role {group.name}", group)
            group.delete()
            messages.success(request, "Role deleted.")
        return redirect("dashboard:roles")
    if request.method == "POST":
        group = get_object_or_404(Group, pk=_pk(request.POST.get("group")))
        if group.name == SUPER_ADMIN:
            messages.error(request, "Super Admin always has every permission.")
            return redirect("dashboard:roles")
        chosen = {int(p) for p in request.POST.getlist("perms") if p.isdecimal()}
        before = set(group.permissions.values_list("codename", flat=True))
        listed = {p.pk for p in perms}  # permissions this page does not show stay as they are
        group.permissions.set([p for p in perms if p.pk in chosen] + [
            p for p in group.permissions.all() if p.pk not in listed])
        after = set(group.permissions.values_list("codename", flat=True))
        audit(request, "role_change", f"Changed permissions of role {group.name}", group,
              {"added": ("", ", ".join(sorted(after - before))), "removed": ("", ", ".join(sorted(before - after)))})
        messages.success(request, f"{group.name} saved.")
        return redirect(reverse("dashboard:roles") + f"?role={group.pk}")
    current = next((g for g in groups if str(g.pk) == get(request.GET, "role")), groups[0] if groups else None)
    has = set(current.permissions.values_list("pk", flat=True)) if current else set()
    areas = [{"name": label, "text": text, "perms": found, "on": sum(1 for _, ticked in found if ticked)}
             for app, label, text in AREAS
             if (found := [(p, p.pk in has) for p in perms if p.content_type.app_label == app])]
    sizes = dict(User.objects.filter(is_staff=True).values_list("groups").annotate(n=Count("pk")))
    for g in groups:
        g.members = User.objects.filter(is_superuser=True).count() if g.name == SUPER_ADMIN else sizes.get(g.pk, 0)
    return page(request, "dashboard/roles.html", "roles", "Roles and permissions", {
        "groups": groups, "current": current, "areas": areas, "descriptions": DESCRIPTIONS,
        "tabs": people_tabs("roles"), "custom": bool(current) and current.name not in ROLES,
        "members": User.objects.filter(groups=current, is_staff=True).count() if current else 0},
        [("Staff", reverse("dashboard:staff")), ("Roles", None)])


# --- Audit and sign-ins ---

@staff("dashboard.view_auditlog")
def audit_log(request):
    term, action = get(request.GET, "q"), get(request.GET, "action")
    found = date_range(AuditLog.objects.all(), request.GET)
    if term:
        found = found.filter(Q(summary__icontains=term) | Q(user_label__icontains=term) | Q(object_id=term))
    if action:
        found = found.filter(action=action)
    actions = AuditLog.objects.order_by().values_list("action", flat=True).distinct()
    return records(
        request, active="audit", title="Activity log", queryset=found, tabs=log_tabs(request.user, "audit"),
        columns=[("When", None, ""), ("Who", None, ""), ("What", None, ""), ("Details", None, ""), ("IP", None, "")],
        row=lambda a: [a.created_at, a.user_label, a.summary,
                       {"changes": a.changes} if a.changes else "-", a.ip or "-"],
        filters=[search(term, "Text or staff email"), select("action", "Action", [(x, x.replace("_", " ")) for x in
                                                                                  sorted(actions)], action),
                 *dates(request.GET)],
        intro="Every change made in the dashboard, with who made it and when. Entries cannot be edited or deleted.",
        size=50)


@superuser
def logins(request):
    result = get(request.GET, "result")
    found = date_range(LoginEvent.objects.all(), request.GET)
    if result in ("ok", "failed"):
        found = found.filter(success=result == "ok")
    if term := get(request.GET, "q"):
        found = found.filter(Q(email__icontains=term) | Q(ip=term) if "." in term or ":" in term else
                             Q(email__icontains=term))
    return records(
        request, active="logins", title="Sign-in activity", queryset=found, tabs=log_tabs(request.user, "logins"),
        columns=[("When", None, ""), ("Email", None, ""), ("Result", None, ""), ("IP address", None, ""),
                 ("Device", None, "")],
        row=lambda e: [e.created_at, e.email, badge("delivered" if e.success else "cancelled",
                                                    ("Signed in with " + e.detail) if e.success and e.detail
                                                    else "Signed in" if e.success else e.detail or "Failed"),
                       e.ip or "-", {"muted": e.user_agent[:70]}],
        filters=[search(get(request.GET, "q"), "Email or IP"),
                 select("result", "Result", [("ok", "Signed in"), ("failed", "Failed")], result), *dates(request.GET)],
        intro="Successful and failed sign-ins. Many failures for one email can mean someone is guessing passwords; "
              "the sign-in page slows them down automatically.", size=50)


# --- Backups and jobs ---

@superuser
def backups(request):
    if request.method == "POST":
        enqueue("backup", {}, request.user)
        audit(request, "backup", "Started a database backup")
        messages.success(request, "Backup started. Refresh in a moment to see it.")
        return redirect("dashboard:backups")
    files = [{"name": f.name, "size": f.stat().st_size, "time": f.stat().st_mtime} for f in backup_files()]
    jobs = Job.objects.select_related("created_by")[:40]
    return page(request, "dashboard/backups.html", "backups", "Backups and background jobs", {
        "files": files, "jobs": jobs}, [("Backups and jobs", None)])
