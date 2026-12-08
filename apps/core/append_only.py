"""
Append-only records: rows can be added but never changed or deleted.

Used for financial and history tables (transactions, receipts, audit log, ...).
Protection is in three layers:
  1. AppendOnlyModel blocks save() on existing rows and delete().
  2. AppendOnlyQuerySet blocks bulk .update() and .delete().
  3. A PostgreSQL trigger (block_changes_sql) blocks UPDATE/DELETE even from raw SQL.
Corrections are made by adding a new row that refers to the original.
"""

from django.db import migrations, models


class AppendOnlyError(Exception):
    """Raised when code tries to change or delete an append-only record."""


class AppendOnlyQuerySet(models.QuerySet):
    def update(self, **kwargs):
        raise AppendOnlyError(f"{self.model.__name__} records cannot be changed.")

    def delete(self):
        raise AppendOnlyError(f"{self.model.__name__} records cannot be deleted.")


class AppendOnlyModel(models.Model):
    objects = AppendOnlyQuerySet.as_manager()

    class Meta:
        abstract = True

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise AppendOnlyError(f"{type(self).__name__} records cannot be changed.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise AppendOnlyError(f"{type(self).__name__} records cannot be deleted.")


# The trigger function is created once by core migration 0002.
TRIGGER_FUNCTION = "laundryhouse_block_changes"


def block_changes_sql(table):
    """Migration operation that adds the append-only trigger to one table."""
    trigger = f"{table}_append_only"
    return migrations.RunSQL(
        sql=(
            f"CREATE TRIGGER {trigger} BEFORE UPDATE OR DELETE ON {table} "
            f"FOR EACH ROW EXECUTE FUNCTION {TRIGGER_FUNCTION}();"
        ),
        reverse_sql=f"DROP TRIGGER IF EXISTS {trigger} ON {table};",
    )
