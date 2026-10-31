from django.core.management.base import BaseCommand, CommandError

from inventario.respaldos import ErrorRespaldo, crear_respaldo, purgar_respaldos


class Command(BaseCommand):
    help = (
        "Crea un respaldo .zip con la base de datos y el stock en Excel. "
        "Útil para programarlo con el Programador de tareas de Windows."
    )

    def add_arguments(self, parser):
        parser.add_argument(
            "--conservar",
            type=int,
            default=0,
            metavar="N",
            help="Conserva solo los N respaldos más recientes (0 = todos).",
        )

    def handle(self, *args, **options):
        try:
            respaldo = crear_respaldo()
        except ErrorRespaldo as exc:
            raise CommandError(str(exc)) from exc

        self.stdout.write(self.style.SUCCESS(f"Respaldo creado: {respaldo.ruta.name}"))
        self.stdout.write(f"  Ruta:   {respaldo.ruta}")
        self.stdout.write(f"  Tamaño: {respaldo.tamano} bytes")

        conservar = options["conservar"]
        if conservar > 0:
            eliminados = purgar_respaldos(conservar)
            if eliminados:
                self.stdout.write(
                    self.style.WARNING(
                        f"  Eliminados {len(eliminados)} respaldo(s) antiguo(s)."
                    )
                )
                for nombre in eliminados:
                    self.stdout.write(f"    - {nombre}")
