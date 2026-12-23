from django.conf import settings
from django.db import migrations, models
import django.db.models.deletion
import django.utils.timezone

from apps.core.append_only import block_changes_sql


class Migration(migrations.Migration):

    dependencies = [
        ("orders", "0012_alter_order_delivery_address"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Dispute",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("message", models.TextField(max_length=1000)),
                ("raised_at", models.DateTimeField(default=django.utils.timezone.now)),
                ("order", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                            related_name="disputes", to="orders.order")),
                ("raised_by", models.ForeignKey(on_delete=django.db.models.deletion.PROTECT,
                                                related_name="+", to=settings.AUTH_USER_MODEL)),
            ],
            options={"ordering": ["raised_at", "id"]},
        ),
        block_changes_sql("orders_dispute"),
    ]
