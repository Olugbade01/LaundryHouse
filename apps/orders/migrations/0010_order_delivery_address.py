from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0009_item_type_required")]

    operations = [
        migrations.AddField(
            model_name="order",
            name="delivery_address",
            field=models.TextField(
                blank=True,
                help_text="Customer's address for pickup orders. Empty for walk-in orders.",
            ),
        ),
    ]
