"""Enforce cross-table ownership and exact integer storage in SQLite itself."""

from django.db import migrations, models

INVALID_NEW = """
    typeof(NEW.amount) != 'integer' OR NEW.amount < -9223372036854775807
    OR typeof(NEW.year) != 'integer' OR typeof(NEW.month) != 'integer'
    OR (NEW.category_id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM finance_categorymodel c WHERE c.id=NEW.category_id
        AND c.user_id=NEW.user_id AND c.type=NEW.type
    ))
"""


def install_guards(apps, schema_editor):
    """Reject corrupt existing rows; install fixed, parameter-free DDL triggers."""
    if schema_editor.connection.vendor != "sqlite":
        raise RuntimeError("The DRD Finance integrity policy requires SQLite.")
    with schema_editor.connection.cursor() as cursor:
        cursor.execute("""
            SELECT 1 FROM finance_transactionmodel t
            LEFT JOIN finance_categorymodel c ON c.id=t.category_id
            WHERE typeof(t.amount) != 'integer' OR t.amount < -9223372036854775807
            OR typeof(t.year) != 'integer' OR typeof(t.month) != 'integer'
            OR (t.category_id IS NOT NULL AND
                (c.id IS NULL OR c.user_id != t.user_id OR c.type != t.type)) LIMIT 1
        """)
        if cursor.fetchone():
            raise RuntimeError("Existing financial storage violates the integrity policy.")
    for suffix, action in (("insert", "INSERT"), ("update", "UPDATE")):
        # Both interpolated identifiers and predicate are static developer constants.
        schema_editor.execute(f"""
            CREATE TRIGGER drd_fin_tx_{suffix} BEFORE {action} ON finance_transactionmodel
            WHEN {INVALID_NEW}
            BEGIN SELECT RAISE(ABORT, 'financial integrity violation'); END
        """)
    schema_editor.execute("""
        CREATE TRIGGER drd_fin_category_update BEFORE UPDATE OF user_id, type
        ON finance_categorymodel
        WHEN (OLD.user_id != NEW.user_id OR OLD.type != NEW.type)
        AND EXISTS (SELECT 1 FROM finance_transactionmodel WHERE category_id=OLD.id)
        BEGIN SELECT RAISE(ABORT, 'referenced category integrity violation'); END
    """)


def remove_guards(apps, schema_editor):
    """Reverse only the three triggers owned by this migration."""
    if schema_editor.connection.vendor == "sqlite":
        for name in ("drd_fin_tx_insert", "drd_fin_tx_update", "drd_fin_category_update"):
            schema_editor.execute(f"DROP TRIGGER IF EXISTS {name}")


class Migration(migrations.Migration):
    dependencies = [("finance", "0001_initial")]
    operations = [
        migrations.AddIndex(
            model_name="transactionmodel",
            index=models.Index(
                fields=["user", "year", "month", "-date", "-created_at"], name="fin_tx_period_order"
            ),
        ),
        migrations.RunPython(install_guards, remove_guards),
    ]
