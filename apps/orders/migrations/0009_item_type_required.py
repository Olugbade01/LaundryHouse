import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("orders", "0008_fill_item_types")]

    operations = [
        migrations.AlterField(
            model_name="orderitem",
            name="item_type",
            field=models.ForeignKey(on_delete=django.db.models.deletion.PROTECT, related_name="+", to="catalog.itemtype"),
        ),
    ]
