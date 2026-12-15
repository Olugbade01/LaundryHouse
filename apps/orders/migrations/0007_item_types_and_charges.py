"""Item types on order lines (step 1: nullable), plus pickup/delivery fees, express and discount."""

import django.db.models.deletion
from decimal import Decimal

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0005_services_without_prices"),
        ("orders", "0006_alter_order_channel"),
    ]

    operations = [
        migrations.AddField(
            model_name="orderitem",
            name="item_type",
            field=models.ForeignKey(null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.itemtype"),
        ),
        migrations.AddField(model_name="order", name="pickup_fee",
                            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=12)),
        migrations.AddField(model_name="order", name="delivery_fee",
                            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=12)),
        migrations.AddField(model_name="order", name="express_percent",
                            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=5)),
        migrations.AddField(model_name="order", name="discount_amount",
                            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=12)),
        migrations.AddField(model_name="order", name="discount_percent",
                            field=models.DecimalField(decimal_places=2, default=Decimal("0.00"), max_digits=5)),
        migrations.AddField(model_name="order", name="discount_reason",
                            field=models.CharField(blank=True, max_length=300)),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(
                condition=models.Q(("delivery_fee__gte", 0), ("express_percent__gte", 0), ("pickup_fee__gte", 0)),
                name="order_charges_not_negative"),
        ),
        migrations.AddConstraint(
            model_name="order",
            constraint=models.CheckConstraint(
                condition=models.Q(discount_amount__gte=0, discount_percent__gte=0, discount_percent__lte=100)
                & (models.Q(discount_amount=0) | models.Q(discount_percent=0)),
                name="order_discount_shape"),
        ),
    ]
