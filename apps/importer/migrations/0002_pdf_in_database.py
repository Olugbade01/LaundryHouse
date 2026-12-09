"""Move uploaded invoice PDFs from files on disk into the database (hosted disks are wiped on restart)."""

from pathlib import Path

from django.conf import settings
from django.db import migrations, models


def copy_files_into_database(apps, schema_editor):
    ImportDocument = apps.get_model("importer", "ImportDocument")
    media = Path(settings.BASE_DIR) / "media"
    for doc in ImportDocument.objects.all():
        path = media / doc.file.name if doc.file else None
        if path is None or not path.is_file():
            raise RuntimeError(f"Invoice PDF for import document {doc.pk} is missing at {path}. "
                               "Restore it before migrating, so no evidence is lost.")
        doc.content = path.read_bytes()
        doc.save(update_fields=["content"])


class Migration(migrations.Migration):
    dependencies = [
        ("importer", "0001_initial"),
    ]

    operations = [
        migrations.AddField(
            model_name="importdocument",
            name="content",
            field=models.BinaryField(default=b""),
            preserve_default=False,
        ),
        migrations.RunPython(copy_files_into_database, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="importdocument",
            name="file",
        ),
    ]
