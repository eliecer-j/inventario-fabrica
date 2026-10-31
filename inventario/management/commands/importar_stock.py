from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from inventario.services import ErrorImportacion, importar_reporte


class Command(BaseCommand):
    help = (
        "Importa un reporte de stock (Familia|Producto|Variacion|...) y "
        "crea/actualiza los productos. Por defecto usa datos/test_stock.txt."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "archivo",
            nargs="?",
            default=str(settings.REPORTE_STOCK_INICIAL),
            help="Ruta del archivo del reporte (.txt o .csv).",
        )

    def handle(self, *args, **options):
        ruta = Path(options["archivo"])
        if not ruta.exists():
            raise CommandError(f"No se encontró el archivo: {ruta}")

        try:
            resultado = importar_reporte(ruta)
        except ErrorImportacion as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS(f"Importado: {ruta.name}"))
        self.stdout.write(f"  Líneas leídas:  {resultado.total_lineas}")
        self.stdout.write(f"  Creados:        {resultado.creados}")
        self.stdout.write(f"  Actualizados:   {resultado.actualizados}")
        self.stdout.write(f"  Familias nuevas:{resultado.familias_creadas:>3}")

        if resultado.advertencias:
            self.stdout.write(self.style.WARNING("  Advertencias:"))
            for advertencia in resultado.advertencias[:10]:
                self.stdout.write(f"    - {advertencia}")

        if resultado.errores:
            self.stdout.write(self.style.ERROR("  Errores:"))
            for error in resultado.errores[:10]:
                self.stdout.write(f"    - {error}")
