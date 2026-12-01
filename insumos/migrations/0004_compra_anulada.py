from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("insumos", "0003_alter_proveedor_cuit"),
    ]

    operations = [
        migrations.AddField(
            model_name="compra",
            name="anulada",
            field=models.BooleanField(default=False),
        ),
    ]