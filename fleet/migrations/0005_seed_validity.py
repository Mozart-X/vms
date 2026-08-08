"""Sensible default validity per document type.

These are only the *suggestion* used when a renewal date is entered - the expiry
date always stays editable, and each value can be changed in the admin under
Document types.
"""
from django.db import migrations

# code -> how many months the document normally runs for
DEFAULTS = {
    'tax': 12,
    'insurance': 12,
    'permit': 12,
    'jach': 12,
    'pollution': 6,
}


def seed(apps, schema_editor):
    DocumentType = apps.get_model('fleet', 'DocumentType')
    for code, months in DEFAULTS.items():
        DocumentType.objects.filter(code=code).update(default_validity_months=months)


def unseed(apps, schema_editor):
    DocumentType = apps.get_model('fleet', 'DocumentType')
    DocumentType.objects.filter(code__in=DEFAULTS).update(default_validity_months=12)


class Migration(migrations.Migration):

    dependencies = [('fleet', '0004_document_validity')]

    operations = [migrations.RunPython(seed, unseed)]
