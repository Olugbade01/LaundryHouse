"""
Step 2 of 3: each old service (which had its own price) becomes a price for the pair
("General", that service). The owner can rename "General" afterwards.
Old price-history rows are pointed at the new price rows; the append-only trigger is
switched off just for that one update, inside this migration's transaction.
"""

from django.db import migrations

GENERAL = "General"


def forwards(apps, schema_editor):
    ItemType = apps.get_model("catalog", "ItemType")
    Service = apps.get_model("catalog", "Service")
    Price = apps.get_model("catalog", "Price")
    PriceChange = apps.get_model("catalog", "PriceChange")
    if not Service.objects.exists():
        return
    general, _ = ItemType.objects.get_or_create(name=GENERAL)
    for service in Service.objects.all():
        Price.objects.create(item_type=general, service=service, pricing_unit=service.pricing_unit,
                             current_price=service.current_price, is_active=True)
    if PriceChange.objects.exists():
        schema_editor.execute("ALTER TABLE catalog_pricechange DISABLE TRIGGER catalog_pricechange_append_only")
        schema_editor.execute(
            "UPDATE catalog_pricechange pc SET price_id = p.id FROM catalog_price p "
            "WHERE p.service_id = pc.service_id AND p.item_type_id = %s", [general.pk])
        schema_editor.execute("ALTER TABLE catalog_pricechange ENABLE TRIGGER catalog_pricechange_append_only")


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0003_item_types_and_prices"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
