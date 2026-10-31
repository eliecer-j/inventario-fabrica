"""Utilidades de normalización de nombres de productos.

La identidad de un producto es la combinación
``familia + producto + variación``. No existen IDs externos, por lo que
normalizamos esos tres valores (sin acentos, sin mayúsculas, sin espacios
repetidos) para poder reconocer el mismo producto entre importaciones.
"""

from __future__ import annotations

import re
import unicodedata

VARIACIONES_VACIAS = {"", "null", "none", "sin variacion", "sin variación", "-", "—"}


def limpiar_espacios(texto: str | None) -> str:
    """Colapsa espacios y elimina los extremos."""
    return " ".join((texto or "").split())


def normalizar(texto: str | None) -> str:
    """Devuelve una versión comparable: sin acentos, minúsculas y alfanumérica."""
    texto = limpiar_espacios(texto)
    sin_acentos = (
        unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode("ascii")
    )
    return re.sub(r"[^a-z0-9]+", " ", sin_acentos.casefold()).strip()


def nombre_variacion(variacion: str | None) -> str:
    """Convierte ``null``/vacíos en cadena vacía."""
    limpia = limpiar_espacios(variacion)
    if normalizar(limpia) in {normalizar(v) for v in VARIACIONES_VACIAS}:
        return ""
    return limpia


def formatear_display(texto: str | None) -> str:
    """Mejora la presentación de textos que vienen en mayúsculas.

    Respeta los textos que ya tienen mayúsculas y minúsculas mezcladas y
    conserva siglas cortas (PX, XXL) en mayúsculas.
    """
    limpia = limpiar_espacios(texto)
    if not limpia or limpia != limpia.upper():
        return limpia
    palabras = []
    for palabra in limpia.split(" "):
        if len(palabra) <= 3 and palabra.isalpha():
            palabras.append(palabra)
        else:
            palabras.append(palabra.capitalize())
    return " ".join(palabras)


def clave_producto(familia: str, nombre: str, variacion: str = "") -> str:
    """Clave única y estable para un producto."""
    partes = (normalizar(familia), normalizar(nombre), normalizar(variacion))
    return "|".join(partes)


def tokens_busqueda(q: str) -> list[str]:
    """Divide una búsqueda en tokens normalizados."""
    return [token for token in normalizar(q).split(" ") if token]
