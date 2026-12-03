from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("insumos", "0004_compra_anulada"),
    ]

    operations = [
        migrations.AddField(
            model_name="proveedor",
            name="activo",
            field=models.BooleanField(default=True),
        ),
    ]