"""Creación y administración de respaldos de la aplicación.

Cada respaldo es un único archivo ``.zip`` con una copia consistente de la base
de datos SQLite, el stock en Excel y una nota de cómo restaurarlo.
"""

from __future__ import annotations

import re
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from django.conf import settings
from django.db import connections
from django.utils import timezone

from .exportacion import generar_xlsx

PREFIJO = "respaldo-"
PATRON_NOMBRE = re.compile(r"^respaldo-\d{4}-\d{2}-\d{2}-\d{6}\.zip$")
FORMATO_MARCA = "%Y-%m-%d-%H%M%S"
NOTA = """Respaldo de Fábrica Stock
Generado: {fecha}

Contenido:
- {nombre_db}: copia de la base de datos (productos, movimientos, remisiones).
- {nombre_stock}: stock exportado a Excel en el momento del respaldo.

Para restaurar:
1. Detén la aplicación.
2. Reemplaza db.sqlite3 por {nombre_db}.
3. Vuelve a iniciar la aplicación.
"""


class ErrorRespaldo(Exception):
    """No se pudo generar el respaldo."""


@dataclass(frozen=True)
class Respaldo:
    nombre: str
    ruta: Path
    creado_en: datetime
    tamano: int


def directorio() -> Path:
    """Carpeta donde se guardan los respaldos; se crea si no existe."""
    carpeta = Path(settings.RESPALDOS_DIR)
    carpeta.mkdir(parents=True, exist_ok=True)
    return carpeta


def _ruta_libre(carpeta: Path, momento: datetime) -> Path:
    """Nombre con marca de tiempo; si ya existe, avanza un segundo."""
    while True:
        ruta = carpeta / f"{PREFIJO}{momento:{FORMATO_MARCA}}.zip"
        if not ruta.exists():
            return ruta
        momento += timedelta(seconds=1)


def _respaldo_desde_ruta(ruta: Path) -> Respaldo:
    texto = ruta.name[len(PREFIJO) : -len(".zip")]
    creado = timezone.make_aware(datetime.strptime(texto, FORMATO_MARCA))
    return Respaldo(
        nombre=ruta.name,
        ruta=ruta,
        creado_en=creado,
        tamano=ruta.stat().st_size,
    )


def _copiar_base_de_datos(destino: Path) -> None:
    """Copia consistente de SQLite usando ``VACUUM INTO``.

    Con la base en archivo se abre una conexión de solo lectura independiente,
    de modo que la copia no depende de la transacción de Django. En memoria
    (tests) se usa la conexión de la aplicación.
    """
    conexion = connections["default"]
    conexion.ensure_connection()
    if conexion.vendor != "sqlite":
        raise ErrorRespaldo(
            "Este respaldo solo está disponible para la base de datos SQLite."
        )

    ruta = Path(str(conexion.settings_dict["NAME"]))
    if ruta.exists():
        try:
            with closing(
                sqlite3.connect(
                    f"{ruta.resolve().as_uri()}?mode=ro", uri=True, timeout=30
                )
            ) as origen:
                origen.execute("VACUUM INTO ?", [str(destino)])
            return
        except sqlite3.Error:
            destino.unlink(missing_ok=True)

    with conexion.cursor() as cursor:
        cursor.execute("VACUUM INTO %s", [str(destino)])


def crear_respaldo() -> Respaldo:
    """Genera el ZIP con la base de datos y el stock actual."""
    carpeta = directorio()
    momento = timezone.localtime()
    marca = momento.strftime(FORMATO_MARCA)
    nombre_db = f"db-{marca}.sqlite3"
    nombre_stock = f"stock-{momento:%Y-%m-%d}.xlsx"
    ruta = _ruta_libre(carpeta, momento)
    temporal = ruta.with_name(f"{ruta.name}.tmp")

    try:
        stock = generar_xlsx()
        with tempfile.TemporaryDirectory() as temporal_dir:
            copia_db = Path(temporal_dir) / nombre_db
            _copiar_base_de_datos(copia_db)
            with zipfile.ZipFile(temporal, "w", zipfile.ZIP_DEFLATED) as archivo:
                archivo.write(copia_db, arcname=nombre_db)
                archivo.writestr(nombre_stock, stock)
                archivo.writestr(
                    "LEEME.txt",
                    NOTA.format(
                        fecha=f"{momento:%d/%m/%Y %H:%M}",
                        nombre_db=nombre_db,
                        nombre_stock=nombre_stock,
                    ),
                )
        temporal.replace(ruta)
    except ErrorRespaldo:
        temporal.unlink(missing_ok=True)
        raise
    except Exception as exc:  # pragma: no cover - defensa ante fallos del disco
        temporal.unlink(missing_ok=True)
        raise ErrorRespaldo(f"No se pudo crear el respaldo: {exc}") from exc

    return _respaldo_desde_ruta(ruta)


def listar_respaldos() -> list[Respaldo]:
    """Respaldos existentes, del más reciente al más antiguo."""
    carpeta = directorio()
    respaldos = [
        _respaldo_desde_ruta(ruta)
        for ruta in carpeta.iterdir()
        if ruta.is_file() and PATRON_NOMBRE.match(ruta.name)
    ]
    return sorted(respaldos, key=lambda respaldo: respaldo.nombre, reverse=True)


def ruta_respaldo(nombre: str) -> Path:
    """Valida el nombre y devuelve la ruta; lanza ``FileNotFoundError``."""
    if not PATRON_NOMBRE.match(nombre):
        raise FileNotFoundError(nombre)
    ruta = directorio() / nombre
    if not ruta.is_file():
        raise FileNotFoundError(nombre)
    return ruta


def eliminar_respaldo(nombre: str) -> None:
    ruta_respaldo(nombre).unlink()


def purgar_respaldos(conservar: int) -> list[str]:
    """Elimina los respaldos más antiguos dejando solo ``conservar``."""
    if conservar < 1:
        return []
    respaldos = listar_respaldos()
    sobrantes = respaldos[conservar:]
    for respaldo in sobrantes:
        respaldo.ruta.unlink(missing_ok=True)
    return [respaldo.nombre for respaldo in sobrantes]
