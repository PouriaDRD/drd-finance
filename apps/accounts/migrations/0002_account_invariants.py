"""Add account constraints without changing legacy UUIDs or passwords."""

from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [
        migrations.AddConstraint(
            model_name="usermodel",
            constraint=models.CheckConstraint(
                condition=models.Q(role__in=["user", "admin", "superuser"]),
                name="acc_user_role_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="usermodel",
            constraint=models.CheckConstraint(
                condition=models.Q(status__in=["active", "banned", "deleted"]),
                name="acc_user_status_valid",
            ),
        ),
        migrations.AddConstraint(
            model_name="usermodel",
            constraint=models.CheckConstraint(
                condition=models.Q(referred_by__isnull=True)
                | ~models.Q(referred_by=models.F("id")),
                name="acc_user_no_self_ref",
            ),
        ),
    ]
