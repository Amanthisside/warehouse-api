from django.db import migrations

COLUMNS = 'ABCDE'
ROWS = range(1, 6)
TRANSFER_LABEL = 'A1'


def create_locations(apps, schema_editor):
    Location = apps.get_model('warehouse', 'Location')
    for row in ROWS:
        for column in COLUMNS:
            label = f'{column}{row}'
            Location.objects.get_or_create(
                label=label,
                defaults={
                    'column': column,
                    'row': row,
                    'kind': 'transfer' if label == TRANSFER_LABEL else 'storage',
                },
            )


class Migration(migrations.Migration):
    dependencies = [('warehouse', '0001_initial')]

    operations = [migrations.RunPython(create_locations, migrations.RunPython.noop)]
