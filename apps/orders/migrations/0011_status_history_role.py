"""
Add role and role_backfilled to OrderStatusHistory, then backfill existing rows.

Role logic:
  - changed_by in Owner group  -> 'owner'
  - changed_by in Staff group  -> 'staff'
  - changed_by is null         -> 'system'
  - anyone else                -> 'staff' (customers don't normally create history rows,
                                            but fall back to staff to be safe)
All backfilled rows get role_backfilled=True.
"""

from django.db import migrations, models


def backfill_roles(apps, schema_editor):
    OrderStatusHistory = apps.get_model("orders", "OrderStatusHistory")
    for row in OrderStatusHistory.objects.select_related("changed_by").prefetch_related(
        "changed_by__groups"
    ).all():
        if row.changed_by is None:
            role = "system"
        elif row.changed_by.groups.filter(name="Owner").exists():
            role = "owner"
        elif row.changed_by.groups.filter(name="Staff").exists():
            role = "staff"
        else:
            # Customer or unknown — treat as staff (safe fallback)
            role = "staff"
        # Direct SQL update is fine in a migration (bypasses AppendOnlyModel)
        OrderStatusHistory.objects.filter(pk=row.pk).update(
            role=role, role_backfilled=True
        )


def reverse_backfill(apps, schema_editor):
    """Leave role/role_backfilled in place; the reverse just clears them."""
    OrderStatusHistory = apps.get_model("orders", "OrderStatusHistory")
    OrderStatusHistory.objects.all().update(role="", role_backfilled=False)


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
        migrations.RunPython(backfill_roles, reverse_backfill),
    ]
