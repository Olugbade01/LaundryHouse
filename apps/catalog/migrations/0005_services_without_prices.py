"""Step 3 of 3: prices now live on Price, so a Service is just a name."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("catalog", "0004_move_old_services_to_prices"),
    ]

    operations = [
        migrations.RemoveField(model_name="pricechange", name="service"),
        migrations.AlterField(
            model_name="pricechange",
            name="price",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="price_changes", to="catalog.price"),
        ),
        migrations.RemoveConstraint(model_name="service", name="service_price_not_negative"),
        migrations.RemoveField(model_name="service", name="current_price"),
        migrations.RemoveField(model_name="service", name="category"),
        migrations.RemoveField(model_name="service", name="pricing_unit"),
        migrations.AlterModelOptions(name="service", options={"ordering": ["name"]}),
    ]
