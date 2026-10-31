"""Exportación del inventario actual y de la producción diaria a Excel."""

from __future__ import annotations

from datetime import date
from io import BytesIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .models import Producto
from .movimientos import produccion_del_dia

ENCABEZADOS = [
    "Familia",
    "Producto",
    "Variación",
    "Stock actual",
    "Estado",
]
ANCHOS = [26, 38, 20, 14, 14]
FORMATO_ENTERO = "#,##0"


def _productos_activos():
    return Producto.objects.filter(activo=True).select_related("familia")


def construir_libro(productos=None) -> Workbook:
    """Crea el libro con una fila por producto activo."""
    if productos is None:
        productos = _productos_activos()

    libro = Workbook()
    hoja = libro.active
    hoja.title = "Stock"
    hoja.append(ENCABEZADOS)

    relleno = PatternFill("solid", fgColor="2563EB")
    for celda in hoja[1]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = relleno
        celda.alignment = Alignment(horizontal="center", vertical="center")

    for producto in productos:
        hoja.append(
            [
                producto.familia.nombre,
                producto.nombre,
                producto.variacion,
                producto.stock,
                producto.estado_etiqueta,
            ]
        )

    for indice, ancho in enumerate(ANCHOS, start=1):
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    for fila in hoja.iter_rows(min_row=2, min_col=4, max_col=4):
        for celda in fila:
            celda.number_format = FORMATO_ENTERO

    hoja.row_dimensions[1].height = 22
    hoja.freeze_panes = "A2"
    if hoja.max_row > 1:
        hoja.auto_filter.ref = f"A1:E{hoja.max_row}"

    return libro


def generar_xlsx(productos=None) -> bytes:
    libro = construir_libro(productos)
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()


# ---------------------------------------------------------------------------
# Producción del día
# ---------------------------------------------------------------------------

RESUMEN_ENCABEZADOS = [
    "Familia",
    "Producto",
    "Variación",
    "Stock al inicio",
    "Añadido hoy",
    "Otros cambios",
    "Stock al cierre",
]
RESUMEN_ANCHOS = [26, 38, 20, 16, 14, 15, 17]

DETALLE_ENCABEZADOS = [
    "Hora",
    "Familia",
    "Producto",
    "Variación",
    "Stock antes",
    "Añadido",
    "Stock después",
    "Usuario",
]
DETALLE_ANCHOS = [9, 26, 38, 20, 13, 11, 14, 24]


def _preparar_hoja(libro, titulo, subtitulo, encabezados, anchos, primera=False):
    """Crea una hoja con fila de título, cabecera azul y anchos fijos."""
    hoja = libro.active if primera else libro.create_sheet()
    hoja.title = titulo

    hoja["A1"] = subtitulo
    hoja["A1"].font = Font(bold=True, size=13, color="0F172A")
    hoja.merge_cells(start_row=1, start_column=1, end_row=1, end_column=len(encabezados))

    hoja.append(encabezados)
    relleno = PatternFill("solid", fgColor="2563EB")
    for celda in hoja[2]:
        celda.font = Font(bold=True, color="FFFFFF")
        celda.fill = relleno
        celda.alignment = Alignment(horizontal="center", vertical="center")

    for indice, ancho in enumerate(anchos, start=1):
        hoja.column_dimensions[get_column_letter(indice)].width = ancho

    hoja.row_dimensions[1].height = 20
    hoja.row_dimensions[2].height = 22
    hoja.freeze_panes = "A3"
    return hoja


def _cerrar_hoja(hoja, ultima_fila_datos: int):
    if ultima_fila_datos >= 3:
        ultima_columna = get_column_letter(hoja.max_column)
        hoja.auto_filter.ref = f"A2:{ultima_columna}{ultima_fila_datos}"


def construir_libro_dia(fecha: date) -> Workbook:
    """Libro con el resumen y el detalle de la producción de ``fecha``."""
    datos = produccion_del_dia(fecha)
    etiqueta = f"Producción del {fecha:%d/%m/%Y}"

    libro = Workbook()
    libro.properties.title = etiqueta
    libro.properties.creator = "Fábrica Stock"

    hoja = _preparar_hoja(
        libro, "Resumen", etiqueta, RESUMEN_ENCABEZADOS, RESUMEN_ANCHOS, primera=True
    )
    for fila in datos["filas"]:
        hoja.append(
            [
                fila["familia"],
                fila["producto"],
                fila["variacion"],
                fila["stock_inicio"],
                fila["anadido"],
                fila["otros"],
                fila["stock_cierre"],
            ]
        )

    ultima_datos = 2 + len(datos["filas"])
    for fila in hoja.iter_rows(min_row=3, max_row=ultima_datos, min_col=4, max_col=7):
        for celda in fila:
            celda.number_format = FORMATO_ENTERO

    if datos["filas"]:
        hoja.append(
            [
                "Total",
                None,
                None,
                None,
                datos["total_anadido"],
                datos["total_otros"],
                None,
            ]
        )
        for celda in hoja[hoja.max_row]:
            celda.font = Font(bold=True)
            if celda.column in (5, 6):
                celda.number_format = FORMATO_ENTERO

    _cerrar_hoja(hoja, ultima_datos)

    detalle = _preparar_hoja(
        libro, "Detalle", etiqueta, DETALLE_ENCABEZADOS, DETALLE_ANCHOS
    )
    for fila in datos["detalle"]:
        detalle.append(
            [
                fila["hora"],
                fila["familia"],
                fila["producto"],
                fila["variacion"],
                fila["stock_anterior"],
                fila["anadido"],
                fila["stock_nuevo"],
                fila["usuario"],
            ]
        )

    ultima_detalle = 2 + len(datos["detalle"])
    for fila in detalle.iter_rows(
        min_row=3, max_row=ultima_detalle, min_col=5, max_col=7
    ):
        for celda in fila:
            celda.number_format = FORMATO_ENTERO

    if datos["detalle"]:
        detalle.append(
            ["Total", None, None, None, None, datos["total_anadido"], None, None]
        )
        for celda in detalle[detalle.max_row]:
            celda.font = Font(bold=True)
            if celda.column == 6:
                celda.number_format = FORMATO_ENTERO

    _cerrar_hoja(detalle, ultima_detalle)
    return libro


def generar_xlsx_dia(fecha: date) -> bytes:
    libro = construir_libro_dia(fecha)
    salida = BytesIO()
    libro.save(salida)
    return salida.getvalue()
