"""
Data model for the Bhotekoshi Group Vehicle Management System.

Layout
------
DocumentType      catalogue of trackable documents (Tax, Insurance, Permit, ...)
Vehicle           the vehicle itself + driver details
VehicleDocument   one row per (vehicle, document type) holding renewal/expiry dates
DocumentRenewal   append-only renewal history for a document
Tyre              individual tyre records with fitment history
Attachment        photos / scans of documents
ActivityLog       append-only "what changed, when, by whom" audit trail
SMSSettings       singleton gateway configuration (API token lives here)
AlertRecipient    phone numbers that receive expiry reminders
SMSLog            every message we attempted, with a de-duplication key
"""
from datetime import date, timedelta

from django.conf import settings
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone

PHONE_VALIDATOR = RegexValidator(
    regex=r'^\+?[0-9\s\-()]{7,20}$',
    message='Enter a valid phone number (7-20 digits, optional leading +).',
)


def alert_days_default():
    return getattr(settings, 'VMS_ALERT_DAYS', 15)


# --------------------------------------------------------------------------
# Document catalogue
# --------------------------------------------------------------------------
class DocumentType(models.Model):
    """A kind of document we track expiry for.

    Seeded with the five originals (Tax, Insurance, Permit, Jach Pass,
    Pollution). New types can be added from the admin without touching code:
    the dashboard table renders one column per type with ``show_in_table``.
    """

    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80, help_text='Label shown in the form, e.g. "Tax Payment".')
    short_name = models.CharField(max_length=40, help_text='Table column header, e.g. "Tax Expiry".')
    order = models.PositiveIntegerField(default=0)
    show_in_table = models.BooleanField(
        default=True, help_text='Show a column for this document on the fleet inventory table.'
    )
    alert_days = models.PositiveIntegerField(
        default=alert_days_default,
        help_text='Days before expiry that this document starts warning.',
    )
    default_validity_months = models.PositiveIntegerField(
        default=12,
        help_text='How long this document normally lasts. Entering a renewal date '
                  'suggests an expiry this many months later - always overridable. '
                  'Set 0 to never suggest.',
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ('order', 'name')

    def __str__(self):
        return self.name


# --------------------------------------------------------------------------
# Vehicle
# --------------------------------------------------------------------------
class Vehicle(models.Model):
    STATUS_ACTIVE = 'active'
    STATUS_EXPIRING = 'expiring'
    STATUS_EXPIRED = 'expired'

    veh_no = models.CharField('vehicle number', max_length=40, unique=True)
    model = models.CharField(max_length=120, blank=True)
    chassis = models.CharField('chassis number', max_length=80, blank=True)
    engine = models.CharField('engine number', max_length=80, blank=True)

    # Driver details
    driver_name = models.CharField(max_length=120, blank=True)
    driver_phone = models.CharField(max_length=20, blank=True, validators=[PHONE_VALIDATOR])
    driver_licence = models.CharField('driver licence no.', max_length=60, blank=True)
    driver_licence_expiry = models.DateField(null=True, blank=True)

    owner_name = models.CharField(max_length=120, blank=True)
    odometer_km = models.PositiveIntegerField(null=True, blank=True)
    remarks = models.TextField(blank=True)

    is_active = models.BooleanField(
        default=True, help_text='Untick to retire a vehicle without deleting its history.'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='vehicles_created',
    )

    class Meta:
        ordering = ('veh_no',)

    def __str__(self):
        return self.veh_no

    def save(self, *args, **kwargs):
        self.veh_no = (self.veh_no or '').strip().upper()
        super().save(*args, **kwargs)

    # -- status helpers ----------------------------------------------------
    def status(self, today=None):
        """Worst status across all of this vehicle's documents."""
        today = today or timezone.localdate()
        worst = self.STATUS_ACTIVE
        for doc in self.documents.all():
            state = doc.status(today)
            if state == self.STATUS_EXPIRED:
                return self.STATUS_EXPIRED
            if state == self.STATUS_EXPIRING:
                worst = self.STATUS_EXPIRING
        return worst

    def documents_by_code(self):
        return {d.doc_type.code: d for d in self.documents.all()}

    @property
    def active_tyre_count(self):
        return self.tyres.filter(status=Tyre.STATUS_ACTIVE).count()


# --------------------------------------------------------------------------
# Documents
# --------------------------------------------------------------------------
class VehicleDocument(models.Model):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name='documents')
    doc_type = models.ForeignKey(DocumentType, on_delete=models.PROTECT, related_name='documents')

    document_number = models.CharField(max_length=80, blank=True)
    issued_by = models.CharField(
        max_length=120, blank=True, help_text='Insurance company / tax office / issuing authority.'
    )
    renewal_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('vehicle', 'doc_type')
        ordering = ('doc_type__order',)

    def __str__(self):
        return f'{self.vehicle.veh_no} - {self.doc_type.name}'

    @property
    def alert_days(self):
        return self.doc_type.alert_days or alert_days_default()

    def days_left(self, today=None):
        if not self.expiry_date:
            return None
        today = today or timezone.localdate()
        return (self.expiry_date - today).days

    def status(self, today=None):
        days = self.days_left(today)
        if days is None:
            return 'unset'
        if days < 0:
            return Vehicle.STATUS_EXPIRED
        if days <= self.alert_days:
            return Vehicle.STATUS_EXPIRING
        return Vehicle.STATUS_ACTIVE

    @property
    def has_data(self):
        return bool(self.renewal_date or self.expiry_date or self.document_number or self.notes)


class DocumentRenewal(models.Model):
    """One row per renewal, so a document keeps its full history."""

    document = models.ForeignKey(VehicleDocument, on_delete=models.CASCADE, related_name='renewals')
    previous_renewal_date = models.DateField(null=True, blank=True)
    previous_expiry_date = models.DateField(null=True, blank=True)
    renewal_date = models.DateField(null=True, blank=True)
    expiry_date = models.DateField(null=True, blank=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    note = models.TextField(blank=True)
    recorded_at = models.DateTimeField(default=timezone.now)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='renewals_recorded',
    )

    class Meta:
        ordering = ('-recorded_at', '-id')

    def __str__(self):
        return f'{self.document} renewed -> {self.expiry_date}'


# --------------------------------------------------------------------------
# Tyres
# --------------------------------------------------------------------------
class Tyre(models.Model):
    STATUS_ACTIVE = 'active'
    STATUS_SPARE = 'spare'
    STATUS_REMOVED = 'removed'
    STATUS_CHOICES = [
        (STATUS_ACTIVE, 'Fitted / In use'),
        (STATUS_SPARE, 'Spare'),
        (STATUS_REMOVED, 'Removed / Scrapped'),
    ]

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name='tyres')
    position = models.CharField(
        max_length=40, blank=True, help_text='e.g. Front Left, Rear Right Outer, Spare 1.'
    )
    serial_number = models.CharField(max_length=80, blank=True)
    brand = models.CharField(max_length=80, blank=True)
    size = models.CharField(max_length=40, blank=True, help_text='e.g. 1000-20, 295/80R22.5')
    fitted_date = models.DateField(null=True, blank=True)
    fitted_km = models.PositiveIntegerField(null=True, blank=True)
    removed_date = models.DateField(null=True, blank=True)
    removed_km = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default=STATUS_ACTIVE)
    price = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('vehicle__veh_no', 'position', 'id')

    def __str__(self):
        label = self.serial_number or self.position or f'Tyre #{self.pk}'
        return f'{self.vehicle.veh_no} - {label}'

    @property
    def run_km(self):
        if self.fitted_km is not None and self.removed_km is not None:
            return max(self.removed_km - self.fitted_km, 0)
        return None

    @property
    def label(self):
        parts = [p for p in (self.position, self.serial_number) if p]
        return ' / '.join(parts) or f'Tyre #{self.pk}'


class TyreChange(models.Model):
    """A tyre being replaced on the vehicle - the event, not the tyre.

    Recording one retires the old tyre (removal date, odometer, outcome) and
    fits the new one in the same position, keeping both linked so a position's
    whole tyre history can be read back later.
    """

    REASON_CHOICES = [
        ('worn', 'Worn out / tread finished'),
        ('puncture', 'Puncture'),
        ('burst', 'Burst / blowout'),
        ('damage', 'Sidewall or casing damage'),
        ('uneven', 'Uneven wear'),
        ('rotation', 'Rotation / repositioning'),
        ('upgrade', 'Upgrade or size change'),
        ('other', 'Other'),
    ]

    OUTCOME_SCRAPPED = 'scrapped'
    OUTCOME_SPARE = 'spare'
    OUTCOME_RETREAD = 'retread'
    OUTCOME_SOLD = 'sold'
    OUTCOME_CHOICES = [
        (OUTCOME_SCRAPPED, 'Scrapped'),
        (OUTCOME_SPARE, 'Kept as spare'),
        (OUTCOME_RETREAD, 'Sent for retreading'),
        (OUTCOME_SOLD, 'Sold'),
    ]

    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name='tyre_changes')
    position = models.CharField(max_length=40, blank=True)

    old_tyre = models.ForeignKey(
        Tyre, null=True, blank=True, on_delete=models.SET_NULL, related_name='changed_out'
    )
    new_tyre = models.ForeignKey(
        Tyre, null=True, blank=True, on_delete=models.SET_NULL, related_name='changed_in'
    )
    # Snapshots, so the record still reads properly if a tyre row is deleted.
    old_label = models.CharField(max_length=120, blank=True)
    new_label = models.CharField(max_length=120, blank=True)

    changed_date = models.DateField(help_text='The day the tyre was actually changed.')
    odometer_km = models.PositiveIntegerField(null=True, blank=True)
    run_km = models.PositiveIntegerField(
        null=True, blank=True, help_text='How far the old tyre ran before coming off.'
    )
    reason = models.CharField(max_length=20, choices=REASON_CHOICES, default='worn')
    old_tyre_outcome = models.CharField(
        max_length=20, choices=OUTCOME_CHOICES, default=OUTCOME_SCRAPPED
    )
    narration = models.TextField(
        blank=True, help_text='What happened, where it was done, who did it, cost.'
    )
    cost = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)

    recorded_at = models.DateTimeField(default=timezone.now)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='tyre_changes_recorded',
    )

    class Meta:
        ordering = ('-changed_date', '-recorded_at', '-id')
        verbose_name = 'tyre change'
        verbose_name_plural = 'tyre changes'

    def __str__(self):
        return (f'{self.vehicle.veh_no} {self.position or "tyre"}: '
                f'{self.old_label or "-"} -> {self.new_label or "-"}')


# --------------------------------------------------------------------------
# Attachments
# --------------------------------------------------------------------------
def attachment_path(instance, filename):
    veh = instance.vehicle.veh_no.replace(' ', '_') if instance.vehicle_id else 'unassigned'
    stamp = timezone.now().strftime('%Y%m%d%H%M%S')
    return f'vehicles/{veh}/{stamp}_{filename}'


class Attachment(models.Model):
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name='attachments')
    document = models.ForeignKey(
        VehicleDocument, null=True, blank=True, on_delete=models.SET_NULL,
        related_name='attachments',
    )
    file = models.FileField(upload_to=attachment_path)
    caption = models.CharField(max_length=200, blank=True)
    uploaded_at = models.DateTimeField(auto_now_add=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='attachments_uploaded',
    )

    class Meta:
        ordering = ('-uploaded_at',)

    def __str__(self):
        return self.caption or self.file.name

    @property
    def is_image(self):
        return self.file.name.lower().endswith(('.jpg', '.jpeg', '.png', '.gif', '.webp', '.bmp'))


@receiver(post_delete, sender=Attachment)
def _delete_attachment_file(sender, instance, **kwargs):
    """Remove the file from disk whenever its Attachment row goes away.

    Django deletes the database row but never the underlying FileField file, so
    without this a deleted photo/scan is orphaned in media/. Covering it with a
    post_delete signal catches every path - the single "remove photo" button,
    the cascade when a whole vehicle is deleted, admin deletes, and bulk
    queryset deletes alike. Storage.delete() swallows a missing file, so this is
    safe even when the file was already removed.
    """
    if instance.file:
        instance.file.delete(save=False)


# --------------------------------------------------------------------------
# Audit trail
# --------------------------------------------------------------------------
class ActivityLog(models.Model):
    ACTION_CREATED = 'created'
    ACTION_UPDATED = 'updated'
    ACTION_DELETED = 'deleted'
    ACTION_RENEWED = 'renewed'
    ACTION_NOTE = 'note'
    ACTION_SMS = 'sms'
    ACTION_CHOICES = [
        (ACTION_CREATED, 'Created'),
        (ACTION_UPDATED, 'Updated'),
        (ACTION_DELETED, 'Deleted'),
        (ACTION_RENEWED, 'Renewed'),
        (ACTION_NOTE, 'Note'),
        (ACTION_SMS, 'SMS'),
    ]

    vehicle = models.ForeignKey(
        Vehicle, null=True, blank=True, on_delete=models.CASCADE, related_name='logs'
    )
    vehicle_label = models.CharField(
        max_length=40, blank=True, help_text='Kept so history survives vehicle deletion.'
    )
    action = models.CharField(max_length=16, choices=ACTION_CHOICES, default=ACTION_UPDATED)
    entity = models.CharField(max_length=30, blank=True, help_text='vehicle / document / tyre / photo')
    entity_label = models.CharField(max_length=120, blank=True)
    field = models.CharField(max_length=60, blank=True)
    old_value = models.TextField(blank=True)
    new_value = models.TextField(blank=True)
    note = models.TextField(blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True,
        on_delete=models.SET_NULL, related_name='activity',
    )
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ('-created_at', '-id')
        verbose_name = 'activity log entry'
        verbose_name_plural = 'activity log'

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.vehicle_label} {self.action} {self.field}'

    @property
    def summary(self):
        if self.field and (self.old_value or self.new_value):
            old = self.old_value or '—'
            new = self.new_value or '—'
            return f'{self.field}: {old} → {new}'
        return self.note or self.get_action_display()


# --------------------------------------------------------------------------
# SMS / notifications
# --------------------------------------------------------------------------
class SMSSettings(models.Model):
    """Singleton row (pk=1) holding the SMS gateway configuration.

    ``api_token`` is intentionally left blank on a fresh install - paste the
    token from your provider into the Notifications screen and the gateway
    switches from "log only" to live sending.
    """

    PROVIDER_CONSOLE = 'console'
    PROVIDER_SPARROW = 'sparrow'
    PROVIDER_GENERIC = 'generic'
    PROVIDER_CHOICES = [
        (PROVIDER_CONSOLE, 'Log only (no token yet / dry run)'),
        (PROVIDER_SPARROW, 'Sparrow SMS (Nepal)'),
        (PROVIDER_GENERIC, 'Generic HTTP gateway'),
    ]

    DEFAULT_TEMPLATE = (
        '{veh_no}: {document} {state} on {expiry} ({days}). '
        'Please renew. - Bhotekoshi Group VMS'
    )

    enabled = models.BooleanField(
        default=False, help_text='Master switch for automatic expiry reminders.'
    )
    provider = models.CharField(max_length=20, choices=PROVIDER_CHOICES, default=PROVIDER_CONSOLE)

    # ---- gateway credentials (PLACEHOLDERS until you paste your own) ----
    api_url = models.CharField(
        max_length=300, blank=True, default='http://api.sparrowsms.com/v2/sms/',
        help_text='Gateway endpoint URL.',
    )
    api_token = models.CharField(
        max_length=255, blank=True, default='',
        help_text='PLACEHOLDER - paste your SMS provider API token here.',
    )
    sender_id = models.CharField(
        max_length=60, blank=True, default='TheAlert',
        help_text='Approved sender / "from" identity.',
    )
    http_method = models.CharField(
        max_length=4, choices=[('GET', 'GET'), ('POST', 'POST')], default='POST'
    )
    token_param = models.CharField(max_length=40, default='token')
    sender_param = models.CharField(max_length=40, default='from')
    to_param = models.CharField(max_length=40, default='to')
    message_param = models.CharField(max_length=40, default='text')
    extra_params = models.TextField(
        blank=True, help_text='Optional extra gateway parameters, one per line: key=value',
    )

    # ---- reminder behaviour ----
    alert_days = models.PositiveIntegerField(
        default=alert_days_default,
        validators=[MinValueValidator(1)],
        help_text='Start reminding this many days before expiry.',
    )
    notify_on_expiry = models.BooleanField(
        default=True, help_text='Also send a message once a document has actually expired.'
    )
    repeat_reminders = models.BooleanField(
        default=True, help_text='Keep reminding while a document stays expiring/expired.'
    )
    repeat_every_days = models.PositiveIntegerField(
        default=3, validators=[MinValueValidator(1)],
        help_text='Cadence for repeat reminders.',
    )
    notify_driver = models.BooleanField(
        default=False, help_text="Also send the reminder to the vehicle's own driver number."
    )
    message_template = models.TextField(default=DEFAULT_TEMPLATE)
    daily_send_limit = models.PositiveIntegerField(
        default=200, help_text='Safety cap on messages sent per run.'
    )
    last_run_at = models.DateTimeField(null=True, blank=True)
    last_run_summary = models.CharField(max_length=250, blank=True)

    class Meta:
        verbose_name = 'SMS settings'
        verbose_name_plural = 'SMS settings'

    def __str__(self):
        return 'SMS settings'

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @property
    def is_live(self):
        """True when a real gateway is configured; otherwise we only log."""
        return bool(
            self.enabled
            and self.provider != self.PROVIDER_CONSOLE
            and self.api_token.strip()
            and self.api_url.strip()
        )

    @property
    def token_masked(self):
        token = (self.api_token or '').strip()
        if not token:
            return ''
        if len(token) <= 4:
            return '*' * len(token)
        return f'{"*" * (len(token) - 4)}{token[-4:]}'

    def parsed_extra_params(self):
        params = {}
        for line in (self.extra_params or '').splitlines():
            line = line.strip()
            if not line or '=' not in line:
                continue
            key, value = line.split('=', 1)
            params[key.strip()] = value.strip()
        return params


class AlertRecipient(models.Model):
    name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=20, validators=[PHONE_VALIDATOR])
    is_active = models.BooleanField(default=True)
    receive_expiring = models.BooleanField('expiring soon', default=True)
    receive_expired = models.BooleanField('already expired', default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ('name', 'phone')
        constraints = [models.UniqueConstraint(fields=['phone'], name='unique_recipient_phone')]

    def __str__(self):
        return f'{self.name} <{self.phone}>' if self.name else self.phone


class SMSLog(models.Model):
    STATUS_SENT = 'sent'
    STATUS_FAILED = 'failed'
    STATUS_SIMULATED = 'simulated'
    STATUS_CHOICES = [
        (STATUS_SENT, 'Sent'),
        (STATUS_FAILED, 'Failed'),
        (STATUS_SIMULATED, 'Logged only (no gateway)'),
    ]

    STAGE_WARN = 'warn'
    STAGE_EXPIRED = 'expired'
    STAGE_TEST = 'test'
    STAGE_MANUAL = 'manual'

    phone = models.CharField(max_length=20)
    message = models.TextField()
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default=STATUS_SIMULATED)
    stage = models.CharField(max_length=12, default=STAGE_WARN)
    provider_response = models.TextField(blank=True)
    vehicle = models.ForeignKey(
        Vehicle, null=True, blank=True, on_delete=models.SET_NULL, related_name='sms_logs'
    )
    document = models.ForeignKey(
        VehicleDocument, null=True, blank=True, on_delete=models.SET_NULL, related_name='sms_logs'
    )
    dedupe_key = models.CharField(max_length=200, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ('-created_at',)
        verbose_name = 'SMS log entry'
        verbose_name_plural = 'SMS log'

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.phone} [{self.status}]'
