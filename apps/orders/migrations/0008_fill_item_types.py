"""Existing order lines get the "General" item type (see catalog migration 0004)."""

from django.db import migrations


def forwards(apps, schema_editor):
    ItemType = apps.get_model("catalog", "ItemType")
    OrderItem = apps.get_model("orders", "OrderItem")
    if OrderItem.objects.filter(item_type__isnull=True).exists():
        general, _ = ItemType.objects.get_or_create(name="General")
        OrderItem.objects.filter(item_type__isnull=True).update(item_type=general)


class Migration(migrations.Migration):
    dependencies = [("orders", "0007_item_types_and_charges")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
