from django.db import migrations

from apps.core.append_only import TRIGGER_FUNCTION

# Starting counters. Numbers begin at 1 and never restart.
COUNTERS = ["order", "receipt"]


def create_counters(apps, schema_editor):
    Counter = apps.get_model("core", "Counter")
    for name in COUNTERS:
        Counter.objects.get_or_create(name=name, defaults={"next_value": 1})


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]

    operations = [
        migrations.RunPython(create_counters, migrations.RunPython.noop),
        # Database-level guard used by every append-only table (see core/append_only.py).
        migrations.RunSQL(
            sql=f"""
                CREATE FUNCTION {TRIGGER_FUNCTION}() RETURNS trigger AS $$
                BEGIN
                    RAISE EXCEPTION 'Rows in % are append-only and cannot be changed or deleted.',
                        TG_TABLE_NAME;
                END;
                $$ LANGUAGE plpgsql;
            """,
            reverse_sql=f"DROP FUNCTION IF EXISTS {TRIGGER_FUNCTION}();",
        ),
    ]
