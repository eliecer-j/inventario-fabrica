import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("inventario", "0001_initial"),
    ]

    operations = [
        migrations.CreateModel(
            name="CambioStock",
            fields=[
                (
                    "id",
                    models.BigAutoField(
                        auto_created=True,
                        primary_key=True,
                        serialize=False,
                        verbose_name="ID",
                    ),
                ),
                ("stock_anterior", models.PositiveIntegerField()),
                ("stock_nuevo", models.PositiveIntegerField()),
                ("creado_en", models.DateTimeField(auto_now_add=True)),
                (
                    "producto",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="cambios_stock",
                        to="inventario.producto",
                    ),
                ),
            ],
            options={
                "verbose_name": "cambio de stock",
                "verbose_name_plural": "cambios de stock",
                "ordering": ["-creado_en"],
            },
        ),
    ]
