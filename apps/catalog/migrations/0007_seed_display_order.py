from django.db import migrations

# Canonical tab order for the public website.
DISPLAY_ORDER = [
    ("Ironing Only",       1),
    ("Dry Cleaning",       2),
    ("Stain Removal",      3),
    ("Bedding & Duvets",   4),
    ("Curtains",           5),
    ("Uniforms",           6),
    ("Bulk & Commercial",  7),
    ("Special Care Items", 8),
    ("Express Service",    9),
]

# Services removed from the offering. Mark inactive; never delete (order history).
DEACTIVATE = ["Wash & Fold", "Wash and iron", "Shoes"]


def seed(apps, schema_editor):
    Service = apps.get_model("catalog", "Service")
    for name, order in DISPLAY_ORDER:
        Service.objects.filter(name__iexact=name).update(display_order=order)
    Service.objects.filter(name__in=DEACTIVATE).update(is_active=False)


def unseed(apps, schema_editor):
    Service = apps.get_model("catalog", "Service")
    Service.objects.all().update(display_order=0)
    Service.objects.filter(name__in=DEACTIVATE).update(is_active=True)


class Migration(migrations.Migration):

    dependencies = [
        ("catalog", "0006_add_service_display_order"),
    ]

    operations = [
        migrations.RunPython(seed, reverse_code=unseed),
    ]
