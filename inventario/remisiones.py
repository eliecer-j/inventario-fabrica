"""Lectura y aplicación de remisiones (órdenes de despacho) desde Excel.

El reporte de JasperReports trae una fila por producto::

    Familia | Producto | Variación | CEDRITOS | CALLE 109 | ... | CHIA

Las columnas posteriores a la variación son sucursales. Se suman todas y el
total se descuenta del stock único de la aplicación. Solo se tocan productos
que ya existen: los demás se informan como ignorados y nunca se crean.
"""

from __future__ import annotations

import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils import timezone

from .models import ORIGEN_REMISION, Producto, Remision, RemisionLinea
from .services import COLUMNAS_TOTAL, _a_entero
from .utils import clave_producto, limpiar_espacios, nombre_variacion, normalizar

EXTENSIONES = {".xls", ".xlsx"}
MAXIMO_BYTES = 10 * 1024 * 1024
FILAS_CABECERA = 15
PATRON_UID = re.compile(r"UID\s*([A-Za-z0-9-]+)", re.IGNORECASE)


class ErrorRemision(Exception):
    """El archivo no se puede leer o no cumple el formato esperado."""


@dataclass
class LineaArchivo:
    clave: str
    familia: str
    producto: str
    variacion: str
    unidades: int


@dataclass
class LecturaRemision:
    archivo: str
    referencia: str
    hash: str
    filas: list[LineaArchivo] = field(default_factory=list)
    ignoradas: list[LineaArchivo] = field(default_factory=list)
    total_lineas: int = 0


# ---------------------------------------------------------------------------
# Lectura del archivo
# ---------------------------------------------------------------------------


def _texto(valor) -> str:
    if valor is None:
        return ""
    if isinstance(valor, float) and valor.is_integer():
        return str(int(valor))
    return limpiar_espacios(str(valor))


def _celdas(contenido: bytes, nombre: str) -> list[list]:
    extension = Path(nombre).suffix.lower()
    if extension not in EXTENSIONES:
        raise ErrorRemision("Sube un archivo .xls o .xlsx.")

    if extension == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:  # pragma: no cover - dependencia declarada
            raise ErrorRemision("Falta la dependencia openpyxl para leer .xlsx.") from exc
        try:
            libro = load_workbook(io.BytesIO(contenido), data_only=True, read_only=True)
        except Exception as exc:
            raise ErrorRemision("No se pudo abrir el archivo .xlsx.") from exc
        hoja = libro.active
        return [list(fila) for fila in hoja.iter_rows(values_only=True)]

    try:
        import xlrd
    except ImportError as exc:  # pragma: no cover - dependencia declarada
        raise ErrorRemision("Falta la dependencia xlrd para leer .xls.") from exc
    try:
        libro = xlrd.open_workbook(file_contents=contenido)
    except Exception as exc:
        raise ErrorRemision("No se pudo abrir el archivo .xls.") from exc
    hoja = libro.sheet_by_index(0)
    return [hoja.row_values(indice) for indice in range(hoja.nrows)]


def _detectar_cabecera(filas: list[list]) -> tuple[int, list[str]]:
    for indice, fila in enumerate(filas[:FILAS_CABECERA]):
        normalizadas = [normalizar(_texto(celda)) for celda in fila]
        if "familia" in normalizadas and "producto" in normalizadas:
            return indice, normalizadas
    raise ErrorRemision(
        "No encontré la cabecera. El archivo debe tener las columnas "
        "Familia, Producto y Variación."
    )


def _unidades_celda(valor) -> int:
    if isinstance(valor, (int, float)) and not isinstance(valor, bool):
        return max(int(round(valor)), 0)
    texto = limpiar_espacios(str(valor) if valor is not None else "")
    if not texto or texto in {"-", "—"}:
        return 0
    numero = _a_entero(texto)
    return 0 if numero is None else max(numero, 0)


def _referencia(filas: list[list], cabecera: int) -> str:
    for fila in filas[:cabecera]:
        for celda in fila:
            coincidencia = PATRON_UID.search(_texto(celda))
            if coincidencia:
                return f"UID{coincidencia.group(1)}"
    return ""


def _leer(contenido: bytes, nombre: str) -> LecturaRemision:
    filas = _celdas(contenido, nombre)
    if not filas:
        raise ErrorRemision("El archivo está vacío.")

    cabecera, encabezados = _detectar_cabecera(filas)
    i_familia = encabezados.index("familia")
    i_producto = encabezados.index("producto")
    i_variacion = encabezados.index("variacion") if "variacion" in encabezados else None
    inicio = max(i for i in (i_familia, i_producto, i_variacion or 0)) + 1

    columnas = [
        indice
        for indice in range(inicio, len(encabezados))
        if normalizar(encabezados[indice]) not in COLUMNAS_TOTAL
    ]
    if not columnas:
        raise ErrorRemision(
            "No encontré columnas de sucursales después de Familia, Producto y Variación."
        )

    acumulado: dict[str, LineaArchivo] = {}
    total_lineas = 0
    for fila in filas[cabecera + 1 :]:
        if not any(_texto(celda) for celda in fila[:inicio]):
            continue
        familia = _texto(fila[i_familia]) if i_familia < len(fila) else ""
        producto = _texto(fila[i_producto]) if i_producto < len(fila) else ""
        if not producto:
            continue
        variacion = (
            nombre_variacion(_texto(fila[i_variacion]))
            if i_variacion is not None and i_variacion < len(fila)
            else ""
        )
        unidades = sum(
            _unidades_celda(fila[indice]) for indice in columnas if indice < len(fila)
        )
        total_lineas += 1
        if unidades <= 0:
            continue

        clave = clave_producto(familia, producto, variacion)
        if clave in acumulado:
            acumulado[clave].unidades += unidades
        else:
            acumulado[clave] = LineaArchivo(
                clave=clave,
                familia=familia,
                producto=producto,
                variacion=variacion,
                unidades=unidades,
            )

    if not acumulado:
        raise ErrorRemision("El archivo no trae unidades para descontar.")

    lectura = LecturaRemision(
        archivo=nombre,
        referencia=_referencia(filas, cabecera),
        hash=hashlib.sha256(contenido).hexdigest(),
        filas=list(acumulado.values()),
        total_lineas=total_lineas,
    )
    return lectura


def leer_remision(fuente) -> LecturaRemision:
    """Lee un archivo (ruta o ``UploadedFile``) y devuelve sus líneas."""
    if isinstance(fuente, (str, Path)):
        ruta = Path(fuente)
        contenido = ruta.read_bytes()
        nombre = ruta.name
    else:
        contenido = fuente.read()
        if isinstance(contenido, str):
            contenido = contenido.encode("utf-8")
        nombre = getattr(fuente, "name", "remision.xls")

    if not contenido:
        raise ErrorRemision("El archivo está vacío.")
    if len(contenido) > MAXIMO_BYTES:
        raise ErrorRemision("El archivo supera el límite de 10 MB.")
    return _leer(contenido, nombre)


# ---------------------------------------------------------------------------
# Previsualización y aplicación
# ---------------------------------------------------------------------------


def _productos_por_clave(claves) -> dict[str, Producto]:
    claves = list(claves)
    productos: dict[str, Producto] = {}
    for inicio in range(0, len(claves), 400):
        lote = claves[inicio : inicio + 400]
        for producto in Producto.objects.filter(clave__in=lote, activo=True):
            productos[producto.clave] = producto
    return productos


def _totales(remision: Remision) -> None:
    lineas = list(remision.lineas.select_related("producto"))
    remision.total_productos = len(lineas)
    remision.total_unidades = sum(linea.unidades for linea in lineas)
    # Las líneas de productos eliminados no tienen stock que descontar.
    remision.total_descontado = sum(
        min(linea.unidades, linea.producto.stock)
        for linea in lineas
        if linea.producto_id is not None
    )
    remision.total_faltante = remision.total_unidades - remision.total_descontado


def actualizar_totales(remision: Remision) -> Remision:
    """Recalcula los totales de una remisión (por ejemplo tras borrar un producto)."""
    _totales(remision)
    remision.save(
        update_fields=[
            "total_productos",
            "total_unidades",
            "total_descontado",
            "total_faltante",
        ]
    )
    return remision


def eliminar_producto(producto: Producto) -> None:
    """Elimina un producto y recalcula las remisiones pendientes afectadas.

    La eliminación no está disponible en la aplicación (solo desde el admin de
    Django). Las líneas de remisión conservan la foto del producto y quedan
    marcadas como *Eliminado*.
    """
    pendientes = list(
        Remision.objects.filter(
            estado=Remision.PENDIENTE, lineas__producto=producto
        ).distinct()
    )
    producto.delete()
    for remision in pendientes:
        actualizar_totales(remision)


def registrar_previsualizacion(fuente) -> Remision:
    """Lee el archivo y guarda un borrador con las líneas a descontar."""
    lectura = leer_remision(fuente)

    existente = Remision.objects.filter(hash=lectura.hash).first()
    if existente and existente.aplicada:
        raise ErrorRemision(
            f"Esta remisión ya fue aplicada el "
            f"{timezone.localtime(existente.aplicado_en):%d/%m/%Y %H:%M}."
        )

    productos = _productos_por_clave(fila.clave for fila in lectura.filas)
    ignoradas = [fila for fila in lectura.filas if fila.clave not in productos]

    with transaction.atomic():
        # Solo puede haber un borrador a la vez.
        Remision.objects.filter(estado=Remision.PENDIENTE).delete()

        remision = Remision.objects.create(
            archivo=lectura.archivo[:255],
            referencia=lectura.referencia,
            hash=lectura.hash,
            total_ignorados=len(ignoradas),
            detalle_ignorados="\n".join(
                f"{fila.familia} · {fila.producto} · {fila.variacion or 'sin variación'}"
                for fila in ignoradas[:40]
            ),
        )

        lineas = []
        for fila in lectura.filas:
            producto = productos.get(fila.clave)
            if producto is None:
                continue
            linea = RemisionLinea(
                remision=remision,
                producto=producto,
                producto_nombre=producto.nombre,
                familia_nombre=producto.familia.nombre,
                variacion=producto.variacion,
                unidades=fila.unidades,
                stock_anterior=producto.stock,
                stock_nuevo=max(producto.stock - fila.unidades, 0),
                faltante=max(fila.unidades - producto.stock, 0),
            )
            lineas.append(linea)
        RemisionLinea.objects.bulk_create(lineas)
        _totales(remision)
        remision.save(
            update_fields=[
                "total_productos",
                "total_unidades",
                "total_descontado",
                "total_faltante",
                "total_ignorados",
                "detalle_ignorados",
            ]
        )
    return remision


def aplicar_remision(
    remision: Remision, *, usuario=None, ip=None, agente: str = ""
) -> Remision:
    """Descuenta el stock de un borrador y lo marca como aplicado."""
    if remision.aplicada:
        raise ErrorRemision("Esta remisión ya fue aplicada.")

    with transaction.atomic():
        remision = Remision.objects.select_for_update().get(pk=remision.pk)
        if remision.aplicada:
            raise ErrorRemision("Esta remisión ya fue aplicada.")

        for linea in remision.lineas.select_related("producto"):
            if linea.producto_id is None:
                # El producto se eliminó después de cargar la remisión.
                continue
            producto = Producto.objects.select_for_update().get(pk=linea.producto_id)
            anterior = producto.stock
            descontado = min(linea.unidades, anterior)
            nuevo = anterior - descontado
            if nuevo != anterior:
                producto.stock = nuevo
                producto.save(
                    update_fields=["stock"],
                    origen_cambio=ORIGEN_REMISION,
                    usuario=usuario,
                    ip=ip,
                    agente=agente,
                )
            linea.stock_anterior = anterior
            linea.stock_nuevo = nuevo
            linea.faltante = linea.unidades - descontado
            linea.save(
                update_fields=[
                    "stock_anterior",
                    "stock_nuevo",
                    "faltante",
                ]
            )

        _totales(remision)
        remision.estado = Remision.APLICADA
        remision.aplicado_en = timezone.now()
        remision.save(
            update_fields=[
                "estado",
                "aplicado_en",
                "total_productos",
                "total_unidades",
                "total_descontado",
                "total_faltante",
            ]
        )
    return remision
