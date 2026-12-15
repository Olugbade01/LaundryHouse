"""Step 1 of 3: add item types, prices for (item type, service) pairs, and shop settings."""

import django.db.models.deletion
import django.utils.timezone
from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0002_append_only_trigger"),
    ]

    operations = [
        migrations.CreateModel(
            name="ItemType",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("name", models.CharField(max_length=100, unique=True)),
                ("is_active", models.BooleanField(default=True, help_text="Inactive item types can't be added to new orders.")),
            ],
            options={"ordering": ["name"]},
        ),
        migrations.CreateModel(
            name="Price",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("pricing_unit", models.CharField(choices=[("per_item", "Per item")], default="per_item", max_length=20)),
                ("current_price", models.DecimalField(decimal_places=2, max_digits=12)),
                ("is_active", models.BooleanField(default=True, help_text="Turn off to stop offering this pair.")),
                ("item_type", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="prices", to="catalog.itemtype")),
                ("service", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="prices", to="catalog.service")),
            ],
            options={
                "ordering": ["item_type__name", "service__name"],
                "constraints": [
                    models.UniqueConstraint(fields=("item_type", "service"), name="one_price_per_pair"),
                    models.CheckConstraint(condition=models.Q(("current_price__gte", 0)), name="price_not_negative"),
                ],
            },
        ),
        migrations.AddField(
            model_name="pricechange",
            name="price",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="price_changes", to="catalog.price"),
        ),
        migrations.CreateModel(
            name="ShopSettings",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("express_percent", models.DecimalField(decimal_places=2, default=Decimal("0.00"), help_text="Extra charge for express service, as a percentage of the items. 0 = no express service.", max_digits=5)),
                ("updated_at", models.DateTimeField(default=django.utils.timezone.now)),
            ],
            options={
                "verbose_name_plural": "shop settings",
                "constraints": [models.CheckConstraint(condition=models.Q(("express_percent__gte", 0)), name="express_percent_not_negative")],
            },
        ),
    ]
