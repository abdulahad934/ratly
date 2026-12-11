from django.conf import settings
from django.db import models
from django.utils import timezone


class AuditLog(models.Model):
    """Who changed what in the dashboard. Rows are never edited or deleted from the dashboard."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="+")
    user_label = models.CharField("staff member", max_length=254, blank=True)
    action = models.CharField(max_length=40, db_index=True)
    object_type = models.CharField(max_length=60, blank=True)
    object_id = models.CharField(max_length=40, blank=True)
    summary = models.CharField(max_length=250)
    changes = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["object_type", "object_id"], name="audit_object")]
        # Business permissions that do not belong to one table.
        permissions = [
            ("view_reports", "See sales figures and reports"),
            ("view_finance", "See costs, profit and expenses"),
            ("export_data", "Download reports and lists"),
            ("export_customers", "Download customer contact details"),
            ("manage_settings", "Change store settings and pages"),
            ("manage_couriers", "Book couriers and record courier payments"),
        ]

    def __str__(self):
        return self.summary


class LoginEvent(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name="+")
    email = models.CharField(max_length=254, blank=True)
    success = models.BooleanField(db_index=True)
    detail = models.CharField(max_length=60, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ["-created_at", "-id"]


class TwoFactor(models.Model):
    """An authenticator app linked to a staff account (time-based codes, RFC 6238)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="two_factor")
    secret = models.CharField(max_length=200, help_text="Encrypted.")
    confirmed = models.BooleanField(default=False)
    backup_codes = models.JSONField(default=list, help_text="Hashes of unused one-time backup codes.")
    last_step = models.BigIntegerField(default=0, help_text="Stops the same code being used twice.")
    created_at = models.DateTimeField(auto_now_add=True)


class Job(models.Model):
    """Work done in the background: large exports, email campaigns, courier checks, backups."""
    class Status(models.TextChoices):
        QUEUED = "queued", "Waiting"
        RUNNING = "running", "Running"
        DONE = "done", "Finished"
        FAILED = "failed", "Failed"

    kind = models.CharField(max_length=30)
    params = models.JSONField(default=dict, blank=True)
    status = models.CharField(max_length=8, choices=Status, default=Status.QUEUED)
    result = models.CharField(max_length=500, blank=True)
    file = models.CharField(max_length=200, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    run_after = models.DateTimeField(default=timezone.now)
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["status", "run_after"], name="job_due")]

    def __str__(self):
        return f"{self.kind} ({self.get_status_display()})"


class AdminGoogleAccess(models.Model):
    """The admin Google allowlist: a staff member may use "Sign in with Google" on the admin page only while a
    Super Admin has approved it here. Revoking deletes the row (the audit log keeps the history)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="admin_google")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="+")
    approved_at = models.DateTimeField(default=timezone.now)
    last_used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "admin Google access"
        verbose_name_plural = "admin Google access"

    def __str__(self):
        return f"Google sign-in for {self.user}"


class DashboardLayout(models.Model):
    """Each staff member's own choice of overview widgets: their order and which ones are hidden."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="dashboard_layout")
    order = models.JSONField(default=list, blank=True)
    hidden = models.JSONField(default=list, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Dashboard layout of {self.user}"
