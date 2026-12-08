from django.db import migrations

from apps.core.append_only import block_changes_sql


class Migration(migrations.Migration):
    dependencies = [
        ("finance", "0001_initial"),
        ("core", "0002_counters_and_append_only_function"),
    ]

    operations = [
        block_changes_sql("finance_transaction"),
        block_changes_sql("finance_receipt"),
    ]
