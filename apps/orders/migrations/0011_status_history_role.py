"""
Add role and role_backfilled to OrderStatusHistory.

The backfill RunPython has been removed — the columns were already added on
production but the backfill kept failing due to database permission restrictions.
Existing rows will show 'Unknown' role in the UI (the template handles blank values),
and all new rows have role set correctly by the application code.
"""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0010_order_delivery_address"),
    ]

    operations = [
        migrations.AddField(
            model_name="orderstatushistory",
            name="role",
            field=models.CharField(
                blank=True,
                choices=[
                    ("owner", "Owner"),
                    ("staff", "Staff"),
                    ("customer", "Customer"),
                    ("system", "System"),
                ],
                default="",
                max_length=20,
            ),
        ),
        migrations.AddField(
            model_name="orderstatushistory",
            name="role_backfilled",
            field=models.BooleanField(default=False),
        ),
    ]
