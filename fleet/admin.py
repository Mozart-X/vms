from django.contrib import admin
from django.utils.html import format_html

from .models import (
    ActivityLog,
    AlertRecipient,
    Attachment,
    DocumentRenewal,
    DocumentType,
    SMSLog,
    SMSSettings,
    Tyre,
    TyreChange,
    Vehicle,
    VehicleDocument,
)

admin.site.site_header = 'Bhotekoshi Group - VMS Administration'
admin.site.site_title = 'BBG VMS'
admin.site.index_title = 'Fleet data'


class VehicleDocumentInline(admin.TabularInline):
    model = VehicleDocument
    extra = 0
    fields = ('doc_type', 'document_number', 'issued_by', 'renewal_date', 'expiry_date', 'amount')


class TyreInline(admin.TabularInline):
    model = Tyre
    extra = 0
    fields = ('position', 'serial_number', 'brand', 'size', 'fitted_date', 'fitted_km', 'status')


class AttachmentInline(admin.TabularInline):
    model = Attachment
    extra = 0
    fields = ('file', 'caption', 'uploaded_at')
    readonly_fields = ('uploaded_at',)


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ('veh_no', 'model', 'driver_name', 'driver_phone', 'status_badge',
                    'active_tyre_count', 'is_active', 'updated_at')
    list_filter = ('is_active',)
    search_fields = ('veh_no', 'model', 'chassis', 'engine', 'driver_name', 'driver_phone')
    inlines = [VehicleDocumentInline, TyreInline, AttachmentInline]
    readonly_fields = ('created_at', 'updated_at', 'created_by')

    @admin.display(description='Status')
    def status_badge(self, obj):
        status = obj.status()
        colours = {'active': '#0f7b4f', 'expiring': '#b45309', 'expired': '#b02a37'}
        return format_html(
            '<b style="color:{}">{}</b>', colours.get(status, '#495057'), status.title()
        )


@admin.register(DocumentType)
class DocumentTypeAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'short_name', 'order', 'show_in_table', 'alert_days',
                    'default_validity_months', 'is_active')
    list_editable = ('order', 'show_in_table', 'alert_days', 'default_validity_months',
                     'is_active')
    prepopulated_fields = {'code': ('name',)}


@admin.register(VehicleDocument)
class VehicleDocumentAdmin(admin.ModelAdmin):
    list_display = ('vehicle', 'doc_type', 'renewal_date', 'expiry_date', 'days_left_display')
    list_filter = ('doc_type',)
    search_fields = ('vehicle__veh_no', 'document_number')
    date_hierarchy = 'expiry_date'

    @admin.display(description='Days left')
    def days_left_display(self, obj):
        return obj.days_left()


@admin.register(DocumentRenewal)
class DocumentRenewalAdmin(admin.ModelAdmin):
    list_display = ('document', 'previous_expiry_date', 'expiry_date', 'recorded_at',
                    'recorded_by')
    search_fields = ('document__vehicle__veh_no',)


@admin.register(Tyre)
class TyreAdmin(admin.ModelAdmin):
    list_display = ('vehicle', 'position', 'serial_number', 'brand', 'size', 'status',
                    'fitted_date', 'run_km')
    list_filter = ('status', 'brand')
    search_fields = ('vehicle__veh_no', 'serial_number', 'brand')


@admin.register(TyreChange)
class TyreChangeAdmin(admin.ModelAdmin):
    list_display = ('changed_date', 'vehicle', 'position', 'old_label', 'new_label',
                    'run_km', 'reason', 'old_tyre_outcome', 'recorded_by')
    list_filter = ('reason', 'old_tyre_outcome')
    search_fields = ('vehicle__veh_no', 'old_label', 'new_label', 'narration')
    date_hierarchy = 'changed_date'


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'vehicle_label', 'action', 'entity_label', 'field',
                    'old_value', 'new_value', 'user')
    list_filter = ('action', 'entity')
    search_fields = ('vehicle_label', 'entity_label', 'note')
    date_hierarchy = 'created_at'


@admin.register(SMSSettings)
class SMSSettingsAdmin(admin.ModelAdmin):
    list_display = ('__str__', 'enabled', 'provider', 'is_live', 'alert_days', 'last_run_at')
    fieldsets = (
        ('Switch', {'fields': ('enabled', 'provider')}),
        ('Gateway credentials', {
            'fields': ('api_url', 'api_token', 'sender_id', 'http_method',
                       'token_param', 'sender_param', 'to_param', 'message_param',
                       'extra_params'),
            'description': 'Paste your provider API token here, then set provider away '
                           'from "Log only".',
        }),
        ('Reminder behaviour', {
            'fields': ('alert_days', 'notify_on_expiry', 'repeat_reminders',
                       'repeat_every_days', 'notify_driver', 'message_template',
                       'daily_send_limit'),
        }),
        ('Last run', {'fields': ('last_run_at', 'last_run_summary')}),
    )
    readonly_fields = ('last_run_at', 'last_run_summary')

    def has_add_permission(self, request):
        return not SMSSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.display(boolean=True, description='Live gateway')
    def is_live(self, obj):
        return obj.is_live


@admin.register(AlertRecipient)
class AlertRecipientAdmin(admin.ModelAdmin):
    list_display = ('phone', 'name', 'is_active', 'receive_expiring', 'receive_expired')
    list_editable = ('is_active', 'receive_expiring', 'receive_expired')
    search_fields = ('phone', 'name')


@admin.register(SMSLog)
class SMSLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'phone', 'status', 'stage', 'vehicle', 'short_message')
    list_filter = ('status', 'stage')
    search_fields = ('phone', 'message')
    date_hierarchy = 'created_at'

    @admin.display(description='Message')
    def short_message(self, obj):
        return obj.message[:80]


@admin.register(Attachment)
class AttachmentAdmin(admin.ModelAdmin):
    list_display = ('vehicle', 'file', 'caption', 'uploaded_at', 'uploaded_by')
    search_fields = ('vehicle__veh_no', 'caption')
