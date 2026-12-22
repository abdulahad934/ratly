"""Customer contact with the store: messages and product inquiries, quotation requests (RFQ) and samples.

The store sells every product itself. Staff with the marketplace.answer_buyers permission answer for the store.
"""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import F, Q
from django.urls import reverse
from django.utils import timezone

from apps.core.fields import validate_image

from .storage import message_storage

ATTACHMENT_TYPES = ["jpg", "jpeg", "png", "webp", "pdf"]
ATTACHMENT_MAX_MB = 10


def validate_attachment(f):
    """A real image or PDF (checked by its content), up to ATTACHMENT_MAX_MB."""
    if getattr(f, "_committed", False):
        return
    if f.size > ATTACHMENT_MAX_MB * 1024 * 1024:
        raise ValidationError(f"The file is too large (maximum {ATTACHMENT_MAX_MB} MB).")
    f.seek(0)
    head = f.read(5)
    f.seek(0)
    if f.name.lower().endswith(".pdf"):
        if head != b"%PDF-":
            raise ValidationError("This is not a valid PDF file.")
    else:
        validate_image(f)


def answers_for_store(user):
    """Staff who may answer customers for the store (messages, quotations and samples)."""
    return bool(user.is_authenticated and user.is_staff and user.has_perm("marketplace.answer_buyers"))


def store_name():
    from apps.core.site import site
    return site()["BRAND"]["name"]


WAITING_VERSION_KEY = "marketplace:waiting:version"


class Conversation(models.Model):
    """A customer talking to the store about one product. The product's details are copied in when the conversation
    starts, so it still shows what was asked about if the product changes or is deleted later."""
    class Kind(models.TextChoices):
        CHAT = "chat", "Chat"
        INQUIRY = "inquiry", "Product inquiry"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="conversations")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    kind = models.CharField(max_length=10, choices=Kind, default=Kind.CHAT)
    subject = models.CharField(max_length=150)
    quantity = models.PositiveIntegerField("quantity wanted", null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.OPEN, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="assigned_conversations", limit_choices_to={"is_staff": True})
    # Copied when the conversation starts (see snapshot()).
    buyer_name = models.CharField(max_length=150, blank=True)
    buyer_email = models.EmailField(blank=True)
    product_name = models.CharField(max_length=150, blank=True)
    product_sku = models.CharField(max_length=60, blank=True)
    product_image = models.ImageField(max_length=255, blank=True)
    product_price = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    product_moq = models.PositiveIntegerField(null=True, blank=True)
    product_url = models.CharField(max_length=255, blank=True)
    # A former seller who answered before the store sold everything itself. Empty means the store, which is always
    # shown under its current name (see seller_name).
    supplier_name = models.CharField("answered by", max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(default=timezone.now, db_index=True)
    last_from_buyer = models.BooleanField(default=True, help_text="True while the buyer is waiting for a reply.")
    first_response_at = models.DateTimeField(null=True, blank=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    buyer_seen_at = models.DateTimeField(null=True, blank=True)
    seller_seen_at = models.DateTimeField(null=True, blank=True)
    staff_seen_at = models.DateTimeField(null=True, blank=True)
    # Goes up with every sent, edited or deleted message, so an open chat can ask for what changed since.
    revision = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        ordering = ["-updated_at"]
        permissions = [("answer_buyers", "Can answer buyers for the store (messages, quotations and samples)")]

    def __str__(self):
        return self.subject

    def get_absolute_url(self):
        return reverse("marketplace:thread", args=[self.pk])

    @property
    def seller_name(self):
        return self.supplier_name or store_name()

    @property
    def awaiting_reply(self):
        return self.status == self.Status.OPEN and self.last_from_buyer

    def save(self, *args, **kwargs):
        super().save(*args, **kwargs)
        # Any change can alter the "waiting for a reply" badge: start a fresh cached count.
        from django.core.cache import cache
        cache.set(WAITING_VERSION_KEY, timezone.now().timestamp(), None)

    def snapshot(self, buyer, product):
        """Copy the buyer's and the product's details into the conversation."""
        self.buyer_name = (buyer.get_full_name() or buyer.label)[:150]
        self.buyer_email = buyer.email
        if product is not None:
            photo = product.primary_image
            self.product_name, self.product_sku = product.name[:150], product.sku
            self.product_image = photo.image.name if photo and photo.image else ""
            self.product_price, self.product_moq = product.current_price, product.moq
            self.product_url = product.get_absolute_url()

    def next_revision(self):
        """Call inside a transaction: the update holds this conversation's row, so revisions appear in order."""
        Conversation.objects.filter(pk=self.pk).update(revision=F("revision") + 1)
        self.revision = Conversation.objects.values_list("revision", flat=True).get(pk=self.pk)
        return self.revision

    @transaction.atomic
    def edit_message(self, message, body):
        """Change the text. Returns False when the message was deleted in the meantime."""
        revision = self.next_revision()
        message.refresh_from_db()
        if message.deleted_at:
            return False
        if body != message.body:
            message.body = body
            message.full_clean(exclude=["conversation", "sender", "attachment"])
            message.edited_at, message.revision = timezone.now(), revision
            message.save(update_fields=["body", "edited_at", "revision"])
        return True

    @transaction.atomic
    def delete_message(self, message):
        """Soft delete: the row stays, both sides see "Message deleted" and the content is no longer sent to anyone."""
        revision = self.next_revision()
        message.refresh_from_db()
        if message.deleted_at:
            return
        message.deleted_at, message.revision = timezone.now(), revision
        message.save(update_fields=["deleted_at", "revision"])
        # Who is waiting for whom follows from the messages that are left.
        last = self.messages.filter(deleted_at=None).order_by("-created_at", "-id").first()
        self.last_from_buyer = bool(last and last.from_buyer)
        self.save(update_fields=["last_from_buyer"])

    @transaction.atomic
    def add_message(self, sender, body, *, from_buyer, by_staff=False, attachment=None):
        """Save a message, update who is waiting for whom, and notify the other side."""
        now = timezone.now()
        message = Message(conversation=self, sender=sender, from_buyer=from_buyer, by_staff=by_staff, body=body)
        if attachment:
            message.attachment = attachment
            message.attachment_name = attachment.name[:150]
        message.full_clean(exclude=["conversation", "sender"])
        message.revision = self.next_revision()
        message.save()
        self.updated_at, self.last_from_buyer = now, from_buyer
        fields = ["updated_at", "last_from_buyer"]
        if not from_buyer and self.first_response_at is None:
            self.first_response_at = now
            fields.append("first_response_at")
        if from_buyer and self.status == self.Status.RESOLVED:  # a new question reopens it
            self.status, self.resolved_at = self.Status.OPEN, None
            fields += ["status", "resolved_at"]
        seen = "buyer_seen_at" if from_buyer else ("staff_seen_at" if by_staff else "seller_seen_at")
        setattr(self, seen, now)
        fields.append(seen)
        if by_staff:  # staff answer for the store, so the store has seen it too
            self.seller_seen_at = now
            fields.append("seller_seen_at")
        self.save(update_fields=fields)
        MessageNotification.notify(self, message)
        return message

    def seen_by_other_side(self, message):
        """Read receipt for one message: has the other side opened the conversation since it was sent?"""
        if message.from_buyer:
            times = [t for t in (self.seller_seen_at, self.staff_seen_at) if t]
        else:
            times = [self.buyer_seen_at] if self.buyer_seen_at else []
        return any(t >= message.created_at for t in times)

    def unread_for(self, user):
        """Messages from the other side newer than this person's last visit."""
        mine = self.buyer_id == user.pk
        seen = self.buyer_seen_at if mine else self.seller_seen_at
        found = self.messages.filter(from_buyer=not mine, deleted_at=None)
        return found.filter(created_at__gt=seen).count() if seen else found.count()


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="messages")
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    from_buyer = models.BooleanField()
    by_staff = models.BooleanField(default=False, help_text="Written by store staff.")
    body = models.TextField(max_length=2000, blank=True)
    attachment = models.FileField(upload_to="%Y/%m", storage=message_storage, blank=True, max_length=255,
                                  validators=[FileExtensionValidator(ATTACHMENT_TYPES), validate_attachment])
    attachment_name = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True, editable=False)
    deleted_at = models.DateTimeField(null=True, blank=True, editable=False)
    revision = models.PositiveIntegerField(default=0, editable=False)  # the conversation's revision at its last change

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return self.preview[:60]

    @property
    def preview(self):
        """One line for conversation lists."""
        return "Message deleted" if self.deleted_at else self.body or self.attachment_name

    def clean(self):
        if not self.body.strip() and not self.attachment:
            raise ValidationError("Write a message or attach a file.")

    @property
    def is_image(self):
        return self.attachment_name.lower().rsplit(".", 1)[-1] in ("jpg", "jpeg", "png", "webp")

    @property
    def author_label(self):
        if self.from_buyer:
            return self.conversation.buyer_name or "Buyer"
        if self.by_staff:
            from apps.core.site import site
            return f"{site()['BRAND']['name']} support"
        return self.conversation.seller_name


class MessageNotification(models.Model):
    """Notification history: a new inquiry or message for someone to read."""
    class Kind(models.TextChoices):
        INQUIRY = "inquiry", "New inquiry"
        MESSAGE = "message", "New message"
        REPLY = "reply", "New reply"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="message_notifications")
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name="notifications")
    kind = models.CharField(max_length=10, choices=Kind)
    text = models.CharField(max_length=200)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["user", "read_at"], name="msgnote_user_unread")]

    def __str__(self):
        return self.text

    @classmethod
    def notify(cls, conversation, message):
        """Tell the other side. Customers hear about replies; the assigned staff member (or, if nobody is
        assigned, every staff member who answers customers) hears about new inquiries and messages."""
        about = conversation.product_name or conversation.subject
        if message.from_buyer:
            first = not conversation.messages.exclude(pk=message.pk).exists()
            kind = cls.Kind.INQUIRY if first else cls.Kind.MESSAGE
            text = f"{'New inquiry' if first else 'New message'} from {conversation.buyer_name}: {about}"
            if conversation.assigned_to_id:
                people = {conversation.assigned_to_id}
            else:
                people = set(answering_staff().values_list("pk", flat=True))
        else:
            kind, text = cls.Kind.REPLY, f"New reply from {message.author_label}: {about}"
            people = {conversation.buyer_id}
        people.discard(message.sender_id)
        cls.objects.bulk_create([cls(user_id=pk, conversation=conversation, kind=kind, text=text[:200])
                                 for pk in people if pk])


def answering_staff():
    """Active staff who may answer buyers for the store."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Permission
    perm = Permission.objects.filter(codename="answer_buyers", content_type__app_label="marketplace").first()
    User = get_user_model()
    found = User.objects.filter(is_active=True, is_staff=True)
    return found.filter(Q(is_superuser=True) | Q(user_permissions=perm) | Q(groups__permissions=perm)).distinct()


class QuotationRequest(models.Model):
    """A customer asking the store for a price: about one product, or a general request for anything."""
    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CLOSED = "closed", "Closed"

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="quotation_requests")
    product = models.ForeignKey("catalog.Product", null=True, blank=True, on_delete=models.SET_NULL, related_name="+")
    open_to_all = models.BooleanField("general request", default=False, help_text="Not about one product.")
    title = models.CharField("what do you need?", max_length=150)
    details = models.TextField("details", max_length=3000,
                               help_text="Model, specifications, colours, packaging, branding, certificates...")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1), MaxValueValidator(10_000_000)])
    unit = models.CharField(max_length=10, default="piece")
    target_price = models.DecimalField("target unit price (BDT)", max_digits=10, decimal_places=2, null=True,
                                       blank=True, validators=[MinValueValidator(0)])
    deliver_to = models.CharField("deliver to", max_length=120, help_text="City and country.")
    needed_by = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.OPEN, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "quotation request"

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("marketplace:rfq", args=[self.pk])


class Quote(models.Model):
    rfq = models.ForeignKey(QuotationRequest, on_delete=models.CASCADE, related_name="quotes")
    # Empty for the store's quote. Quotes sent before the store sold everything itself keep the sender's name.
    from_name = models.CharField("sent by", max_length=150, blank=True)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+")
    unit_price = models.DecimalField("unit price (BDT)", max_digits=10, decimal_places=2,
                                     validators=[MinValueValidator(0)])
    lead_time_days = models.PositiveSmallIntegerField("ready in (days)", validators=[MaxValueValidator(365)])
    valid_until = models.DateField(null=True, blank=True)
    note = models.TextField(max_length=2000, blank=True)
    accepted = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["unit_price", "created_at"]
        constraints = [models.UniqueConstraint(fields=["rfq"], condition=Q(from_name=""), name="one_store_quote")]

    def __str__(self):
        return f"Quote for {self.rfq}"

    @property
    def seller_name(self):
        return self.from_name or store_name()

    @property
    def total(self):
        return self.unit_price * self.rfq.quantity


class SampleRequest(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        ACCEPTED = "accepted", "Accepted, preparing"
        SHIPPED = "shipped", "Shipped"
        DELIVERED = "delivered", "Delivered"
        DECLINED = "declined", "Declined"
        CANCELLED = "cancelled", "Cancelled by buyer"

    NEXT = {"requested": ["accepted", "declined"], "accepted": ["shipped", "declined"], "shipped": ["delivered"]}

    buyer = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="sample_requests")
    product = models.ForeignKey("catalog.Product", null=True, on_delete=models.SET_NULL, related_name="+")
    variant = models.ForeignKey("catalog.ProductVariant", null=True, blank=True, on_delete=models.SET_NULL,
                                related_name="+")
    product_name = models.CharField(max_length=150)
    options = models.CharField(max_length=200, blank=True)
    quantity = models.PositiveSmallIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField("sample price (BDT)", max_digits=10, decimal_places=2)
    phone = models.CharField(max_length=20)
    address = models.CharField("delivery address", max_length=250)
    note = models.TextField(max_length=1000, blank=True)
    status = models.CharField(max_length=10, choices=Status, default=Status.REQUESTED, db_index=True)
    seller_note = models.TextField("message to the buyer", max_length=1000, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Sample of {self.product_name}"

    @property
    def total(self):
        return self.unit_price * self.quantity

    @property
    def next_statuses(self):
        return [(s, self.Status(s).label) for s in self.NEXT.get(self.status, [])]
