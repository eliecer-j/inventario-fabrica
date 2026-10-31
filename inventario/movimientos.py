"""Consulta de movimientos de stock agrupados por día."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta

from django.db.models import Case, Count, F, IntegerField, Sum, When
from django.utils import timezone

from .models import ORIGEN_PRODUCCION, ORIGEN_SUMA, CambioStock

# ``suma`` es el origen histórico de la producción: antes de existir
# ``produccion`` todas las sumas se registraban con ese valor.
ORIGENES_PRODUCCION = (ORIGEN_PRODUCCION, ORIGEN_SUMA)


def rango_dia(fecha: date) -> tuple[datetime, datetime]:
    """Inicio y fin (exclusivo) del día en la zona horaria local."""
    inicio = timezone.make_aware(datetime.combine(fecha, time.min))
    return inicio, inicio + timedelta(days=1)


def del_dia(fecha: date):
    inicio, fin = rango_dia(fecha)
    return (
        CambioStock.objects.filter(creado_en__gte=inicio, creado_en__lt=fin)
        .select_related("producto")
        .order_by("-creado_en", "-pk")
    )


def resumen(movimientos) -> dict:
    """Totales del día: productos, cambios y unidades en cada sentido."""
    agregados = movimientos.aggregate(
        cambios=Count("id"),
        subidas=Sum(
            Case(
                When(
                    stock_nuevo__gt=F("stock_anterior"),
                    then=F("stock_nuevo") - F("stock_anterior"),
                ),
                default=0,
                output_field=IntegerField(),
            )
        ),
        bajadas=Sum(
            Case(
                When(
                    stock_nuevo__lt=F("stock_anterior"),
                    then=F("stock_anterior") - F("stock_nuevo"),
                ),
                default=0,
                output_field=IntegerField(),
            )
        ),
    )
    # La foto del producto permite contar también los ya eliminados.
    claves = set(
        movimientos.select_related(None).values_list(
            "producto_id", "familia_nombre", "producto_nombre", "variacion"
        )
    )
    return {
        "productos": len(claves),
        "cambios": agregados["cambios"] or 0,
        "subidas": agregados["subidas"] or 0,
        "bajadas": agregados["bajadas"] or 0,
    }


def produccion_del_dia(fecha: date) -> dict:
    """Producción del día agrupada por producto, más el detalle de cada suma.

    ``stock_inicio`` es el stock antes del primer cambio del día y
    ``stock_cierre`` el stock después del último, tomados de la foto que guarda
    cada movimiento para que los productos eliminados sigan apareciendo.
    """
    inicio, fin = rango_dia(fecha)
    cambios = CambioStock.objects.filter(
        creado_en__gte=inicio, creado_en__lt=fin
    ).order_by("creado_en", "pk")

    agrupados: dict[tuple, dict] = {}
    detalle: list[dict] = []

    for cambio in cambios:
        clave = (
            cambio.producto_id,
            cambio.familia_nombre,
            cambio.producto_nombre,
            cambio.variacion,
        )
        fila = agrupados.get(clave)
        if fila is None:
            fila = agrupados[clave] = {
                "familia": cambio.familia_nombre,
                "producto": cambio.producto_nombre,
                "variacion": cambio.variacion,
                "stock_inicio": cambio.stock_anterior,
                "anadido": 0,
                "otros": 0,
                "stock_cierre": cambio.stock_nuevo,
            }
        fila["stock_cierre"] = cambio.stock_nuevo

        delta = cambio.stock_nuevo - cambio.stock_anterior
        es_produccion = cambio.origen in ORIGENES_PRODUCCION
        if es_produccion and delta > 0:
            fila["anadido"] += delta
        else:
            fila["otros"] += delta

        if es_produccion:
            detalle.append(
                {
                    "hora": timezone.localtime(cambio.creado_en).strftime("%H:%M"),
                    "familia": cambio.familia_nombre,
                    "producto": cambio.producto_nombre,
                    "variacion": cambio.variacion,
                    "stock_anterior": cambio.stock_anterior,
                    "anadido": delta,
                    "stock_nuevo": cambio.stock_nuevo,
                    "usuario": cambio.usuario_nombre or "Sistema",
                }
            )

    filas = sorted(
        agrupados.values(),
        key=lambda fila: (
            fila["familia"].casefold(),
            fila["producto"].casefold(),
            fila["variacion"].casefold(),
        ),
    )

    return {
        "filas": filas,
        "detalle": detalle,
        "total_productos": len(filas),
        "total_anadido": sum(fila["anadido"] for fila in filas),
        "total_otros": sum(fila["otros"] for fila in filas),
    }


def ventana_paginas(pagina, vecinos: int = 2) -> list[int | None]:
    """Números de página visibles, con ``None`` como separador."""
    total = pagina.paginator.num_pages
    if total <= 7:
        return list(range(1, total + 1))

    numeros = {1, total, pagina.number}
    for desplazamiento in range(1, vecinos + 1):
        numeros.add(pagina.number - desplazamiento)
        numeros.add(pagina.number + desplazamiento)
    numeros = sorted(numero for numero in numeros if 1 <= numero <= total)

    resultado: list[int | None] = []
    anterior = None
    for numero in numeros:
        if anterior is not None and numero - anterior > 1:
            resultado.append(None)
        resultado.append(numero)
        anterior = numero
    return resultado
