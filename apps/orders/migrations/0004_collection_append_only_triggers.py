from django.db import migrations

from apps.core.append_only import block_changes_sql


class Migration(migrations.Migration):
    dependencies = [
        ("orders", "0003_collectionapproval_collection_collectionline"),
        ("core", "0002_counters_and_append_only_function"),
    ]

    operations = [
        block_changes_sql("orders_collectionapproval"),
        block_changes_sql("orders_collection"),
        block_changes_sql("orders_collectionline"),
    ]
