"""Importación de reportes de stock exportados desde JasperReports.

Formato mínimo esperado (delimitado por ``|``)::

    Familia|Producto|Variacion

La identidad del producto es ``familia + producto + variación``. El reporte
puede traer columnas numéricas adicionales de existencias; se suman para
obtener el stock único que administra la aplicación.
"""

from __future__ import annotations

import csv
import io
import re
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from .models import ORIGEN_IMPORTACION, Familia, Producto
from .utils import (
    clave_producto,
    formatear_display,
    limpiar_espacios,
    nombre_variacion,
    normalizar,
)

COLUMNAS_TOTAL = {"total", "totales", "stock total", "suma", "gran total"}


class ErrorImportacion(Exception):
    """El archivo no tiene el formato mínimo esperado."""


@dataclass
class ResultadoImportacion:
    archivo: str = ""
    creados: int = 0
    actualizados: int = 0
    familias_creadas: int = 0
    errores: list[str] = field(default_factory=list)
    advertencias: list[str] = field(default_factory=list)
    total_lineas: int = 0

    @property
    def procesados(self) -> int:
        return self.creados + self.actualizados

    @property
    def resumen(self) -> str:
        partes = [
            f"{self.creados} producto{'s' if self.creados != 1 else ''} creado{'s' if self.creados != 1 else ''}",
            f"{self.actualizados} actualizado{'s' if self.actualizados != 1 else ''}",
        ]
        if self.familias_creadas:
            partes.append(
                f"{self.familias_creadas} familia{'s' if self.familias_creadas != 1 else ''} nueva{'s' if self.familias_creadas != 1 else ''}"
            )
        if self.errores:
            partes.append(f"{len(self.errores)} con problemas")
        return " · ".join(partes)


def _decodificar(contenido: bytes) -> str:
    for codificacion in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return contenido.decode(codificacion)
        except UnicodeDecodeError:
            continue
    return contenido.decode("utf-8", errors="replace")


def _detectar_delimitador(primera_linea: str) -> str:
    for delimitador in ("|", "\t", ";"):
        if delimitador in primera_linea:
            return delimitador
    return ","


def _a_entero(valor: str) -> int | None:
    """Convierte celdas como ``1.234``, ``1,234`` o ``12`` a entero."""
    limpio = limpiar_espacios(valor).replace("$", "").replace(" ", "")
    if not limpio:
        return 0
    if re.fullmatch(r"-?\d+", limpio):
        return int(limpio)
    normalizado = limpio.replace(".", "").replace(",", ".")
    try:
        return int(float(normalizado))
    except ValueError:
        return None


def _celdas_stock(cabecera: list[str], fila: list[str]) -> tuple[int, list[str]]:
    total = 0
    invalidas: list[str] = []
    for indice, columna in enumerate(cabecera):
        if indice < 3 or normalizar(columna) in COLUMNAS_TOTAL:
            continue
        valor = fila[indice] if indice < len(fila) else ""
        if not limpiar_espacios(valor):
            continue
        numero = _a_entero(valor)
        if numero is None:
            invalidas.append(valor.strip())
            continue
        total += max(numero, 0)
    return total, invalidas


def _slug_familia(nombre: str) -> str:
    return slugify(normalizar(nombre))


def importar_reporte(
    fuente, *, usuario=None, ip=None, agente: str = ""
) -> ResultadoImportacion:
    """Importa un archivo de stock y devuelve el resumen.

    ``fuente`` puede ser una ruta (``str``/``Path``) o un archivo abierto.
    """
    if isinstance(fuente, (str, Path)) and Path(fuente).exists():
        ruta = Path(fuente)
        contenido = ruta.read_bytes()
        resultado = ResultadoImportacion(archivo=ruta.name)
    else:
        archivo = fuente
        contenido = archivo.read()
        if isinstance(contenido, str):
            contenido = contenido.encode("utf-8")
        resultado = ResultadoImportacion(archivo=getattr(archivo, "name", "reporte.txt"))

    texto = _decodificar(contenido)
    if not texto.strip():
        raise ErrorImportacion("El archivo está vacío.")

    primera_linea = texto.splitlines()[0]
    delimitador = _detectar_delimitador(primera_linea)
    filas = list(csv.reader(io.StringIO(texto), delimiter=delimitador))
    filas = [fila for fila in filas if any(limpiar_espacios(celda) for celda in fila)]

    if len(filas) < 2:
        raise ErrorImportacion("El archivo no contiene filas de productos.")

    cabecera = [limpiar_espacios(celda) for celda in filas[0]]
    encabezados = [normalizar(celda) for celda in cabecera]
    requeridas = {"familia", "producto"}
    if not requeridas.issubset(set(encabezados)):
        raise ErrorImportacion(
            "El encabezado debe incluir las columnas Familia|Producto|Variacion."
        )

    indice_familia = encabezados.index("familia")
    indice_producto = encabezados.index("producto")
    indice_variacion = (
        encabezados.index("variacion") if "variacion" in encabezados else None
    )

    ahora = timezone.now()
    familias: dict[str, Familia] = {
        familia.slug: familia for familia in Familia.objects.all()
    }
    claves_procesadas: set[str] = set()

    with transaction.atomic():
        for numero_fila, fila in enumerate(filas[1:], start=2):
            resultado.total_lineas += 1
            if len(fila) < len(cabecera):
                resultado.errores.append(
                    f"Línea {numero_fila}: columnas incompletas "
                    f"({len(fila)} de {len(cabecera)})."
                )
                continue

            nombre_crudo = fila[indice_producto]
            nombre = formatear_display(nombre_crudo)
            if not nombre:
                resultado.errores.append(
                    f"Línea {numero_fila}: el producto no tiene nombre."
                )
                continue

            familia_nombre = formatear_display(fila[indice_familia])
            if not familia_nombre:
                resultado.errores.append(
                    f"Línea {numero_fila}: el producto «{nombre}» no tiene familia."
                )
                continue

            variacion = ""
            if indice_variacion is not None:
                variacion = formatear_display(nombre_variacion(fila[indice_variacion]))

            slug = _slug_familia(familia_nombre)
            if not slug:
                resultado.errores.append(
                    f"Línea {numero_fila}: familia inválida «{familia_nombre}»."
                )
                continue

            familia = familias.get(slug)
            if familia is None:
                familia, creada = Familia.objects.get_or_create(
                    slug=slug, defaults={"nombre": familia_nombre}
                )
                familias[slug] = familia
                if creada:
                    resultado.familias_creadas += 1

            stock, invalidos = _celdas_stock(cabecera, fila)
            if invalidos:
                resultado.advertencias.append(
                    f"Línea {numero_fila}: valores de stock ignorados "
                    f"({', '.join(invalidos[:3])})."
                )

            clave = clave_producto(familia.nombre, nombre, variacion)
            producto = Producto.objects.filter(clave=clave).first()
            if producto is None:
                Producto.objects.create(
                    clave=clave,
                    familia=familia,
                    nombre=nombre,
                    variacion=variacion,
                    stock=stock,
                    visto_en=ahora,
                )
                resultado.creados += 1
            else:
                producto.familia = familia
                producto.nombre = nombre
                producto.variacion = variacion
                producto.stock = stock
                producto.activo = True
                producto.visto_en = ahora
                producto.save(
                    origen_cambio=ORIGEN_IMPORTACION,
                    usuario=usuario,
                    ip=ip,
                    agente=agente,
                )
                resultado.actualizados += 1

            if clave in claves_procesadas:
                resultado.advertencias.append(
                    f"Línea {numero_fila}: producto duplicado en el archivo "
                    f"(«{nombre}» · {variacion or 'sin variación'}); se usó la última fila."
                )
            claves_procesadas.add(clave)

    # Limitamos los mensajes para que la interfaz no se sature.
    resultado.errores = resultado.errores[:20]
    resultado.advertencias = resultado.advertencias[:20]
    return resultado
