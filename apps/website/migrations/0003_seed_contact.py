from django.db import migrations


def seed_contact(apps, schema_editor):
    SiteProfile = apps.get_model("website", "SiteProfile")
    profile, _ = SiteProfile.objects.get_or_create(pk=1)
    # Only set a field if it is currently blank, so re-running never overwrites owner edits.
    if not profile.phone:
        profile.phone = "+2348038033460"
    if not profile.whatsapp:
        profile.whatsapp = "+2348038033460"
    if not profile.email:
        profile.email = "adewumilaundryhouse@gmail.com"
    if not profile.instagram:
        profile.instagram = "adewumi_laundryhouse"
    profile.save()


def unseed_contact(apps, schema_editor):
    SiteProfile = apps.get_model("website", "SiteProfile")
    try:
        profile = SiteProfile.objects.get(pk=1)
    except SiteProfile.DoesNotExist:
        return
    if profile.phone == "+2348038033460":
        profile.phone = ""
    if profile.whatsapp == "+2348038033460":
        profile.whatsapp = ""
    if profile.email == "adewumilaundryhouse@gmail.com":
        profile.email = ""
    if profile.instagram == "adewumi_laundryhouse":
        profile.instagram = ""
    profile.save()


class Migration(migrations.Migration):

    dependencies = [
        ("website", "0002_add_instagram"),
    ]

    operations = [
        migrations.RunPython(seed_contact, reverse_code=unseed_contact),
    ]
