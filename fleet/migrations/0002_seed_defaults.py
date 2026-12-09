"""Seed the five document types, the SMS settings row and a first admin user."""
from django.db import migrations

DOC_TYPES = [
    # code, name, short_name (table header), order
    ('tax', 'Tax Payment', 'Tax Expiry', 10),
    ('insurance', 'Insurance Validity', 'Insurance', 20),
    ('permit', 'Route Permit', 'Permit', 30),
    ('jach', 'Jach Pass', 'Jach Pass', 40),
    ('pollution', 'Pollution (Green Sticker)', 'Pollution', 50),
]


def seed(apps, schema_editor):
    DocumentType = apps.get_model('fleet', 'DocumentType')
    SMSSettings = apps.get_model('fleet', 'SMSSettings')
    User = apps.get_model('auth', 'User')

    for code, name, short_name, order in DOC_TYPES:
        DocumentType.objects.get_or_create(
            code=code,
            defaults={
                'name': name,
                'short_name': short_name,
                'order': order,
                'show_in_table': True,
                'alert_days': 15,
                'is_active': True,
            },
        )

    SMSSettings.objects.get_or_create(pk=1)

    # Carry over the original login so nothing changes for the existing user.
    # Change this password from Manage Users after the first sign-in.
    if not User.objects.exists():
        from django.contrib.auth.hashers import make_password
        User.objects.create(
            username='admin',
            password=make_password('admin12345'),
            is_staff=True,
            is_superuser=True,
            is_active=True,
            first_name='admin',
        )


def unseed(apps, schema_editor):
    DocumentType = apps.get_model('fleet', 'DocumentType')
    DocumentType.objects.filter(code__in=[c for c, *_ in DOC_TYPES]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ('fleet', '0001_initial'),
        ('auth', '0012_alter_user_first_name_max_length'),
    ]

    operations = [migrations.RunPython(seed, unseed)]
