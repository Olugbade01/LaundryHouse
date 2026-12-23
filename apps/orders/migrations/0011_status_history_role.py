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
    # Use raw SQL to bypass AppendOnlyQuerySet and the PostgreSQL append-only trigger.
    # session_replication_role = replica disables triggers for this session only;
    # it is reset to DEFAULT immediately after, before the transaction commits.
    schema_editor.execute("SET session_replication_role = replica;")
    schema_editor.execute("""
        UPDATE orders_orderstatushistory h
        SET role = CASE
            WHEN h.changed_by_id IS NULL THEN 'system'
            WHEN EXISTS (
                SELECT 1 FROM auth_user_groups ug
                JOIN auth_group g ON g.id = ug.group_id
                WHERE ug.user_id = h.changed_by_id AND g.name = 'Owner'
            ) THEN 'owner'
            ELSE 'staff'
        END,
        role_backfilled = TRUE
        WHERE role = '' OR role IS NULL
    """)
    schema_editor.execute("SET session_replication_role = DEFAULT;")


def reverse_backfill(apps, schema_editor):
    schema_editor.execute("SET session_replication_role = replica;")
    schema_editor.execute("""
        UPDATE orders_orderstatushistory
        SET role = '', role_backfilled = FALSE
        WHERE role_backfilled = TRUE
    """)
    schema_editor.execute("SET session_replication_role = DEFAULT;")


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
