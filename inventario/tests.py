from contextlib import closing
from datetime import datetime, time, timedelta
from io import BytesIO
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from unittest import skipUnless
import zipfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from openpyxl import load_workbook

from .models import (
    ORIGEN_DESHACER,
    ORIGEN_EDICION,
    ORIGEN_IMPORTACION,
    ORIGEN_PRODUCCION,
    ORIGEN_REMISION,
    ORIGEN_SUMA,
    CambioStock,
    Familia,
    Producto,
    Remision,
    RemisionLinea,
)
from .remisiones import eliminar_producto
from .respaldos import listar_respaldos
from .services import ErrorImportacion, importar_reporte


try:
    import xlwt

    HAY_XLWT = True
except ImportError:  # pragma: no cover - solo afecta la generación de .xls
    HAY_XLWT = False


class SesionIniciadaMixin:
    """Inicia sesión como operario para las vistas que ahora la exigen."""

    def setUp(self):
        super().setUp()
        # Sin contraseña: ``force_login`` no la necesita y así evitamos pagar
        # el costo del hash en cada prueba.
        self.usuario = get_user_model().objects.create_user(
            username="operario",
            first_name="Operario",
        )
        self.client.force_login(self.usuario)


def crear_familia(nombre="Electrónica"):
    return Familia.objects.create(nombre=nombre)


def crear_producto(
    familia,
    nombre="Cámara web HD",
    variacion="",
    stock=10,
):
    return Producto.objects.create(
        familia=familia,
        nombre=nombre,
        variacion=variacion,
        stock=stock,
    )


class ImportacionTests(SesionIniciadaMixin, TestCase):
    def _archivo(self, contenido: str) -> SimpleUploadedFile:
        return SimpleUploadedFile(
            "reporte.txt", contenido.encode("utf-8"), content_type="text/plain"
        )

    def test_modal_importar_muestra_solo_columnas_de_identidad(self):
        respuesta = self.client.get(reverse("inventario:importar"))
        contenido = respuesta.content.decode()
        self.assertIn("Familia|Producto|Variacion", contenido)
        self.assertNotIn("cedritos", contenido)
        self.assertNotIn("calle 109", contenido)

    def test_importa_y_suma_columnas_de_stock(self):
        contenido = (
            "Familia|Producto|Variacion|cedritos|calle 109\n"
            "CHEESECAKE|CHEESECAKE TRADICIONAL|PX|2|3\n"
            "BEBIDAS|Cafe Latte|null|1|0\n"
        )
        resultado = importar_reporte(self._archivo(contenido))

        self.assertEqual(resultado.creados, 2)
        self.assertEqual(resultado.actualizados, 0)
        self.assertEqual(resultado.familias_creadas, 2)
        self.assertEqual(Producto.objects.count(), 2)

        cheesecake = Producto.objects.get(nombre="Cheesecake Tradicional")
        self.assertEqual(cheesecake.stock, 5)
        self.assertEqual(cheesecake.variacion, "PX")
        self.assertEqual(cheesecake.familia.nombre, "Cheesecake")

        bebida = Producto.objects.get(nombre="Cafe Latte")
        self.assertEqual(bebida.variacion, "")
        self.assertEqual(bebida.stock, 1)

    def test_reimportar_no_duplica_y_actualiza_stock(self):
        contenido = "Familia|Producto|Variacion|uno|dos\nCHEESECAKE|TRADICIONAL|PX|2|3\n"
        importar_reporte(self._archivo(contenido))
        self.assertEqual(Producto.objects.count(), 1)

        nuevo = "Familia|Producto|Variacion|uno|dos\nCHEESECAKE|TRADICIONAL|PX|5|5\n"
        resultado = importar_reporte(self._archivo(nuevo))

        self.assertEqual(Producto.objects.count(), 1)
        self.assertEqual(resultado.creados, 0)
        self.assertEqual(resultado.actualizados, 1)
        self.assertEqual(Producto.objects.get().stock, 10)
        self.assertEqual(CambioStock.objects.count(), 1)

    def test_normaliza_acentos_mayusculas_y_espacios(self):
        primero = "Familia|Producto|Variacion|a\nCAFÉ|LATTE   GRANDE|null|2\n"
        segundo = "Familia|Producto|Variacion|a\ncafe|latte grande|NULL|4\n"
        importar_reporte(self._archivo(primero))
        resultado = importar_reporte(self._archivo(segundo))

        self.assertEqual(Producto.objects.count(), 1)
        self.assertEqual(resultado.creados, 0)
        producto = Producto.objects.get()
        self.assertEqual(producto.variacion, "")
        self.assertEqual(producto.stock, 4)

    def test_encabezado_invalido(self):
        with self.assertRaises(ErrorImportacion):
            importar_reporte(self._archivo("Nombre|Cantidad\nA|1\n"))

    def test_archivo_vacio(self):
        with self.assertRaises(ErrorImportacion):
            importar_reporte(self._archivo(""))

    def test_valores_no_numericos_generan_advertencia(self):
        contenido = "Familia|Producto|Variacion|a\nPONQUES|CHOCOLATE|null|n/a\n"
        resultado = importar_reporte(self._archivo(contenido))
        self.assertEqual(resultado.creados, 1)
        self.assertTrue(resultado.advertencias)
        self.assertEqual(Producto.objects.get().stock, 0)

    def test_vista_importar_reporte(self):
        archivo = self._archivo(
            "Familia|Producto|Variacion|cedritos\nPOSTRES|Torta de queso|null|7\n"
        )
        respuesta = self.client.post(
            reverse("inventario:importar_ejecutar"),
            {"archivo": archivo},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta["HX-Refresh"], "true")
        self.assertEqual(Producto.objects.count(), 1)


class InventarioTests(SesionIniciadaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.electronica = crear_familia("Electrónica")
        self.ropa = crear_familia("Ropa")
        self.camara = crear_producto(self.electronica, "Cámara web HD 1080p", "", 24)
        self.camiseta = crear_producto(
            self.ropa, "Camiseta algodón", "Talla M", 112
        )
        self.agotado = crear_producto(self.ropa, "Chaqueta", "Talla L", 0)

    def test_portada_muestra_tabla_y_metricas(self):
        respuesta = self.client.get(reverse("inventario:index"))
        self.assertEqual(respuesta.status_code, 200)
        contenido = respuesta.content.decode()
        self.assertIn("Inventario de productos", contenido)
        self.assertIn("Cámara web HD 1080p", contenido)
        self.assertNotIn("Precio", contenido)
        self.assertLess(
            contenido.index(">Familia</th>"),
            contenido.index(">Producto</th>"),
        )

        self.assertEqual(respuesta.context["estadisticas"]["productos"], 3)
        self.assertEqual(respuesta.context["estadisticas"]["unidades"], 136)
        self.assertEqual(respuesta.context["estadisticas"]["agotados"], 1)

    def test_busqueda_ignora_acentos_y_mayusculas(self):
        respuesta = self.client.get(
            reverse("inventario:index") + "?q=camara",
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        contenido = respuesta.content.decode()
        self.assertIn("Cámara web HD 1080p", contenido)
        self.assertNotIn("Chaqueta", contenido)
        self.assertEqual(respuesta.context["total"], 1)

    def test_limpiar_filtros_aparece_sin_recargar_la_pagina(self):
        self.assertNotIn(
            "Limpiar", self.client.get(reverse("inventario:index")).content.decode()
        )

        respuesta = self.client.get(
            reverse("inventario:index") + "?q=camara",
            HTTP_HX_REQUEST="true",
        )
        contenido = respuesta.content.decode()
        self.assertIn('id="limpiar-filtros"', contenido)
        self.assertIn('hx-swap-oob="true"', contenido)
        self.assertIn("Limpiar", contenido)

        sin_filtros = self.client.get(
            reverse("inventario:index") + "?q=",
            HTTP_HX_REQUEST="true",
        ).content.decode()
        self.assertNotIn("Limpiar", sin_filtros.split('id="limpiar-filtros"')[1])

        portada = self.client.get(
            reverse("inventario:index") + "?familia=ropa"
        ).content.decode()
        self.assertIn("Limpiar", portada)
        self.assertNotIn('hx-swap-oob="true"', portada)

    def test_busqueda_por_variacion_y_familia(self):
        respuesta = self.client.get(
            reverse("inventario:index") + "?q=talla+m", HTTP_HX_REQUEST="true"
        )
        self.assertEqual(respuesta.context["total"], 1)

        respuesta = self.client.get(
            reverse("inventario:index") + "?familia=ropa", HTTP_HX_REQUEST="true"
        )
        self.assertEqual(respuesta.context["total"], 2)

    def test_panel_limita_resultados(self):
        for indice in range(10):
            crear_producto(self.electronica, f"Cam gadget {indice}", "", 5)
        respuesta = self.client.get(
            reverse("inventario:index") + "?q=cam", HTTP_HX_REQUEST="true"
        )
        self.assertEqual(len(respuesta.context["resultados"]), 6)
        self.assertEqual(respuesta.context["total"], 12)

    def test_filtro_estado_agotado_y_disponible(self):
        crear_producto(self.ropa, "Bufanda", "", 2)

        respuesta = self.client.get(
            reverse("inventario:index") + "?estado=agotado", HTTP_HX_REQUEST="true"
        )
        nombres = [producto.nombre for producto in respuesta.context["pagina"]]
        self.assertEqual(nombres, ["Chaqueta"])

        respuesta = self.client.get(
            reverse("inventario:index") + "?estado=disponible", HTTP_HX_REQUEST="true"
        )
        self.assertEqual(respuesta.context["total"], 3)

    def test_paginacion(self):
        for indice in range(45):
            crear_producto(self.electronica, f"Producto {indice}", "", 5)
        respuesta = self.client.get(reverse("inventario:index") + "?page=2")
        self.assertEqual(len(respuesta.context["pagina"]), 8)
        self.assertEqual(respuesta.context["total"], 48)

    def test_magic_activo_por_defecto_prioriza_productos_con_mas_cambios(self):
        familia_primera = crear_familia("Abarrotes")
        producto_primero_alfabetico = crear_producto(
            familia_primera, "Producto sin cambios", "", 4
        )
        self.camara.stock += 1
        self.camara.save()
        self.camara.stock += 1
        self.camara.save()

        respuesta = self.client.get(reverse("inventario:index"))

        self.assertTrue(respuesta.context["magic"])
        self.assertEqual(respuesta.context["pagina"][0], self.camara)
        self.assertContains(respuesta, 'role="switch"')
        self.assertContains(respuesta, 'aria-checked="true"')
        self.assertEqual(producto_primero_alfabetico.cambios_stock.count(), 0)

    def test_magic_se_puede_desactivar_para_recuperar_orden_alfabetico(self):
        familia_primera = crear_familia("Abarrotes")
        producto_primero_alfabetico = crear_producto(
            familia_primera, "Producto sin cambios", "", 4
        )
        self.camara.stock += 1
        self.camara.save()

        respuesta = self.client.get(
            reverse("inventario:index") + "?magic=0",
            HTTP_HX_REQUEST="true",
        )
        self.assertFalse(respuesta.context["magic"])
        self.assertContains(respuesta, 'aria-checked="false"')
        contenido = respuesta.content.decode()
        self.assertIn('method="get"', contenido)
        self.assertIn('name="magic" value="1"', contenido)
        self.assertEqual(respuesta.context["pagina"][0], producto_primero_alfabetico)

    def test_solo_registra_cambios_reales_de_stock(self):
        self.camara.save()
        self.assertEqual(CambioStock.objects.count(), 0)

        self.camara.stock += 1
        self.camara.save()

        cambio = CambioStock.objects.get()
        self.assertEqual(cambio.stock_anterior, 24)
        self.assertEqual(cambio.stock_nuevo, 25)

    def test_actualizar_stock(self):
        respuesta = self.client.post(
            reverse("inventario:actualizar_stock", args=[self.camara.pk]),
            {"stock": "40"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 40)
        self.assertEqual(CambioStock.objects.filter(producto=self.camara).count(), 1)
        self.assertIn("hx-swap-oob", respuesta.content.decode())
        self.assertIn("stockCambiado", respuesta["HX-Trigger"])

    def test_actualizar_stock_invalido(self):
        respuesta = self.client.post(
            reverse("inventario:actualizar_stock", args=[self.camara.pk]),
            {"stock": "-4"},
        )
        self.assertEqual(respuesta.status_code, 400)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 24)

    def test_agregar_stock(self):
        respuesta = self.client.post(
            reverse("inventario:agregar_stock", args=[self.agotado.pk]),
            {"cantidad": "2"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.agotado.refresh_from_db()
        self.assertEqual(self.agotado.stock, 2)
        self.assertEqual(self.agotado.estado, Producto.DISPONIBLE)

    def test_tabla_muestra_stock_y_campo_para_sumar(self):
        respuesta = self.client.get(reverse("inventario:index"))
        contenido = respuesta.content.decode()
        self.assertIn('data-sumar-stock', contenido)
        self.assertIn('name="origen" value="tabla"', contenido)
        self.assertIn("data-pedir-confirmacion", contenido)
        self.assertIn("data-confirmar-suma", contenido)
        self.assertIn("data-cancelar-suma", contenido)
        self.assertIn('data-disponible="%s"' % self.camara.pk, contenido)
        self.assertIn('data-fila-producto="%s"' % self.camara.pk, contenido)
        self.assertNotIn("data-stock-input", contenido)

    def test_resultados_busqueda_confirman_suma(self):
        respuesta = self.client.get(
            reverse("inventario:index") + "?q=camara",
            HTTP_HX_REQUEST="true",
        )
        contenido = respuesta.content.decode()
        self.assertIn("resultado-fila", contenido)
        self.assertIn("data-resultado", contenido)
        self.assertIn('data-producto="%s"' % self.camara.pk, contenido)
        self.assertIn("data-pedir-confirmacion", contenido)
        self.assertIn("data-confirmar-suma", contenido)
        self.assertNotIn("Restar una unidad", contenido)
        self.assertNotIn("data-paso", contenido)

    def test_sumar_stock_desde_tabla(self):
        respuesta = self.client.post(
            reverse("inventario:agregar_stock", args=[self.camara.pk]),
            {"cantidad": "5", "origen": "tabla"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 29)
        contenido = respuesta.content.decode()
        self.assertNotIn("resultado-fila", contenido)
        self.assertIn("hx-swap-oob", contenido)
        self.assertIn("stockCambiado", respuesta["HX-Trigger"])

    def test_sumar_stock_desde_tabla_rechaza_cantidad_invalida(self):
        respuesta = self.client.post(
            reverse("inventario:agregar_stock", args=[self.camara.pk]),
            {"cantidad": "0", "origen": "tabla"},
        )
        self.assertEqual(respuesta.status_code, 400)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 24)

    def test_sumar_stock_desde_tabla_rechaza_exceso(self):
        respuesta = self.client.post(
            reverse("inventario:agregar_stock", args=[self.camara.pk]),
            {"cantidad": "100001", "origen": "tabla"},
        )
        self.assertEqual(respuesta.status_code, 400)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 24)

    def test_sumar_uno_ofrece_deshacer(self):
        respuesta = self.client.post(
            reverse("inventario:agregar_stock", args=[self.agotado.pk]),
            {"cantidad": "1", "origen": "tabla"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)

        eventos = json.loads(respuesta["HX-Trigger"])
        self.assertIn("stockCambiado", eventos)
        self.assertIn("stockSumado", eventos)
        suma = eventos["stockSumado"]
        self.assertEqual(suma["cantidad"], 1)
        self.assertEqual(suma["stock"], 1)
        self.assertEqual(suma["nombre"], self.agotado.nombre_completo)
        self.assertEqual(
            suma["deshacerUrl"],
            reverse("inventario:deshacer_stock", args=[self.agotado.pk]),
        )
        self.assertEqual(
            suma["cambio"],
            CambioStock.objects.get(producto=self.agotado).pk,
        )

    def test_deshacer_suma(self):
        self.client.post(
            reverse("inventario:agregar_stock", args=[self.camara.pk]),
            {"cantidad": "3"},
            HTTP_HX_REQUEST="true",
        )
        cambio = CambioStock.objects.get(producto=self.camara)

        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.camara.pk]),
            {"cambio": cambio.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 24)

        deshecho = CambioStock.objects.latest("pk")
        self.assertEqual(deshecho.origen, ORIGEN_DESHACER)
        self.assertEqual(deshecho.stock_anterior, 27)
        self.assertEqual(deshecho.stock_nuevo, 24)

        eventos = json.loads(respuesta["HX-Trigger"])
        self.assertEqual(eventos["stockCambiado"]["stock"], 24)
        self.assertIn("toast", eventos)

    def test_deshacer_rechaza_si_el_stock_cambio_despues(self):
        for cantidad in ("1", "2"):
            self.client.post(
                reverse("inventario:agregar_stock", args=[self.camara.pk]),
                {"cantidad": cantidad},
                HTTP_HX_REQUEST="true",
            )
        primer_cambio = CambioStock.objects.filter(producto=self.camara).order_by(
            "pk"
        ).first()

        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.camara.pk]),
            {"cambio": primer_cambio.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 409)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 27)

    def test_deshacer_rechaza_cambio_de_otro_producto(self):
        self.client.post(
            reverse("inventario:agregar_stock", args=[self.camara.pk]),
            {"cantidad": "2"},
            HTTP_HX_REQUEST="true",
        )
        cambio = CambioStock.objects.get(producto=self.camara)

        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.agotado.pk]),
            {"cambio": cambio.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 404)
        self.assertEqual(self.agotado.stock, 0)

    def test_deshacer_rechaza_cambio_invalido(self):
        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.camara.pk]),
            {"cambio": "no-es-un-numero"},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 400)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 24)

    def test_deshacer_rechaza_cambios_que_no_son_produccion(self):
        self.camara.stock = 30
        self.camara.save(origen_cambio=ORIGEN_EDICION)
        cambio = CambioStock.objects.latest("pk")

        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.camara.pk]),
            {"cambio": cambio.pk},
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 400)
        self.camara.refresh_from_db()
        self.assertEqual(self.camara.stock, 30)

    def test_crear_producto_con_familia_nueva(self):
        respuesta = self.client.post(
            reverse("inventario:producto_crear"),
            {
                "familia_nombre": "Postres",
                "nombre": "Torta de queso",
                "variacion": "Grande",
                "stock": "12",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        producto = Producto.objects.get(nombre="Torta de queso")
        self.assertEqual(producto.familia.nombre, "Postres")
        self.assertEqual(producto.stock, 12)
        self.assertEqual(producto.clave, "postres|torta de queso|grande")

    def test_no_permite_duplicados(self):
        respuesta = self.client.post(
            reverse("inventario:producto_crear"),
            {
                "familia_nombre": "Electrónica",
                "nombre": "camara WEB hd 1080p",
                "variacion": "",
                "stock": "5",
            },
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(Producto.objects.count(), 3)
        self.assertIn("Ya existe un producto", respuesta.content.decode())

    def test_editar_producto_solo_cambia_el_stock(self):
        respuesta = self.client.post(
            reverse("inventario:producto_actualizar", args=[self.camara.pk]),
            {
                "familia_nombre": "Tecnología",
                "nombre": "Cámara web HD",
                "variacion": "1080p",
                "stock": "30",
            },
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 200)
        self.camara.refresh_from_db()
        # La identidad del producto queda bloqueada: solo cambia el stock.
        self.assertEqual(self.camara.nombre, "Cámara web HD 1080p")
        self.assertEqual(self.camara.variacion, "")
        self.assertEqual(self.camara.familia.nombre, "Electrónica")
        self.assertEqual(self.camara.stock, 30)

    def test_eliminar_producto_esta_deshabilitado(self):
        respuesta = self.client.post(
            reverse("inventario:producto_eliminar", args=[self.camara.pk]),
            HTTP_HX_REQUEST="true",
        )
        self.assertEqual(respuesta.status_code, 403)
        self.assertTrue(Producto.objects.filter(pk=self.camara.pk).exists())

    def test_modal_editar_y_crear(self):
        respuesta = self.client.get(
            reverse("inventario:producto_editar", args=[self.camara.pk])
        )
        self.assertContains(respuesta, "Editar producto")
        self.assertContains(respuesta, self.camara.familia.nombre)
        # Al editar, la familia, el producto y la variación van bloqueados.
        self.assertContains(respuesta, "disabled")
        # El guardado exige triple verificación.
        self.assertContains(respuesta, "data-confirmar-triple")
        # El botón de eliminar ya está deshabilitado: no apunta al endpoint.
        self.assertNotContains(
            respuesta,
            reverse("inventario:producto_eliminar", args=[self.camara.pk]),
        )

        respuesta = self.client.get(reverse("inventario:producto_nuevo"))
        self.assertContains(respuesta, "Nuevo producto")
        # Crear no pide triple verificación.
        self.assertNotContains(respuesta, "data-confirmar-triple")

    def test_exportar_stock_en_excel(self):
        respuesta = self.client.get(reverse("inventario:exportar_stock"))

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            respuesta["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        self.assertIn("attachment", respuesta["Content-Disposition"])
        self.assertRegex(
            respuesta["Content-Disposition"], r'filename="stock-\d{4}-\d{2}-\d{2}\.xlsx"'
        )

        hoja = load_workbook(BytesIO(respuesta.content))["Stock"]
        self.assertEqual(
            [celda.value for celda in hoja[1]],
            [
                "Familia",
                "Producto",
                "Variación",
                "Stock actual",
                "Estado",
            ],
        )
        filas = list(hoja.iter_rows(min_row=2, values_only=True))
        self.assertEqual(
            filas,
            [
                ("Electrónica", "Cámara web HD 1080p", None, 24, "Disponible"),
                ("Ropa", "Camiseta algodón", "Talla M", 112, "Disponible"),
                ("Ropa", "Chaqueta", "Talla L", 0, "Agotado"),
            ],
        )
        self.assertEqual(hoja.freeze_panes, "A2")
        self.assertEqual(hoja.auto_filter.ref, "A1:E4")

    def test_exportar_solo_productos_activos(self):
        self.agotado.activo = False
        self.agotado.save(update_fields=["activo"])

        respuesta = self.client.get(reverse("inventario:exportar_stock"))

        hoja = load_workbook(BytesIO(respuesta.content))["Stock"]
        nombres = [fila[1] for fila in hoja.iter_rows(min_row=2, values_only=True)]
        self.assertEqual(nombres, ["Cámara web HD 1080p", "Camiseta algodón"])

    def test_exportar_inventario_vacio(self):
        Producto.objects.all().delete()

        respuesta = self.client.get(reverse("inventario:exportar_stock"))

        self.assertEqual(respuesta.status_code, 200)
        hoja = load_workbook(BytesIO(respuesta.content))["Stock"]
        self.assertEqual(hoja.max_row, 1)
        self.assertEqual(hoja.auto_filter.ref, None)

    def test_boton_exportar_en_inventario(self):
        respuesta = self.client.get(reverse("inventario:index"))

        self.assertContains(respuesta, reverse("inventario:exportar_stock"))
        self.assertContains(respuesta, "Exportar stock")
        self.assertContains(respuesta, "Descargar el stock actual en Excel")


class RemisionTests(SesionIniciadaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.familia = crear_familia("Cheesecake")
        self.px = crear_producto(self.familia, "Tradicional", "PX", 40)
        self.mediano = crear_producto(self.familia, "Tradicional", "Mediano", 10)

    def _xlsx_bytes(self, filas):
        from openpyxl import Workbook

        libro = Workbook()
        hoja = libro.active
        for fila in filas:
            hoja.append(fila)
        salida = BytesIO()
        libro.save(salida)
        return salida.getvalue()

    def _xlsx(self, filas, nombre="remision.xlsx", contenido=None):
        datos = self._xlsx_bytes(filas) if contenido is None else contenido
        return SimpleUploadedFile(
            nombre,
            datos,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    def _xls(self, filas, nombre="remision.xls"):
        libro = xlwt.Workbook()
        hoja = libro.add_sheet("Hoja1")
        for indice, fila in enumerate(filas):
            for columna, valor in enumerate(fila):
                hoja.write(indice, columna, valor)
        salida = BytesIO()
        libro.save(salida)
        return SimpleUploadedFile(
            nombre, salida.getvalue(), content_type="application/vnd.ms-excel"
        )

    def _filas(self):
        return [
            ["Orden de despacho con UID1234"],
            [
                "Familia",
                "Producto",
                "Variacion",
                "CEDRITOS",
                "CALLE 109",
                "Total",
            ],
            ["CHEESECAKE", "Tradicional", "PX", 3, 2, 999],
            ["CHEESECAKE", "Tradicional", "PX", 1, 0, 999],
            ["CHEESECAKE", "Tradicional", "Mediano", 4, 0, 999],
            ["CHEESECAKE", "Fantasma", "PX", 9, 0, 999],
        ]

    def _previsualizar(self, archivo=None):
        return self.client.post(
            reverse("inventario:remisiones_previsualizar"),
            {"archivo": archivo or self._xlsx(self._filas())},
            follow=True,
        )

    def test_previsualizacion_suma_sucursales_sin_tocar_stock(self):
        respuesta = self._previsualizar()

        self.assertEqual(respuesta.status_code, 200)
        contenido = respuesta.content.decode()
        self.assertIn("Previsualización", contenido)
        self.assertIn("Tradicional", contenido)

        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.assertEqual(remision.referencia, "UID1234")
        self.assertEqual(remision.total_productos, 2)
        self.assertEqual(remision.total_unidades, 10)  # 3+2+1 y 4 (Total ignorado)
        self.assertEqual(remision.total_descontado, 10)
        self.assertEqual(remision.total_faltante, 0)
        self.assertEqual(remision.total_ignorados, 1)
        self.assertEqual(remision.lineas.get(producto=self.px).unidades, 6)

        self.px.refresh_from_db()
        self.mediano.refresh_from_db()
        self.assertEqual(self.px.stock, 40)
        self.assertEqual(self.mediano.stock, 10)
        self.assertEqual(Producto.objects.count(), 2)
        self.assertFalse(Producto.objects.filter(nombre="Fantasma").exists())

    def test_aplicar_descuenta_y_registra_cambios(self):
        self._previsualizar()
        remision = Remision.objects.get(estado=Remision.PENDIENTE)

        respuesta = self.client.post(
            reverse("inventario:remisiones_aplicar", args=[remision.pk]),
            follow=True,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Remisión aplicada")

        self.px.refresh_from_db()
        self.mediano.refresh_from_db()
        self.assertEqual(self.px.stock, 34)
        self.assertEqual(self.mediano.stock, 6)

        remision.refresh_from_db()
        self.assertTrue(remision.aplicada)
        self.assertIsNotNone(remision.aplicado_en)
        self.assertEqual(remision.total_descontado, 10)
        self.assertEqual(CambioStock.objects.count(), 2)
        self.assertTrue(
            all(
                cambio.origen == ORIGEN_REMISION
                for cambio in CambioStock.objects.all()
            )
        )
        self.assertTrue(
            all(
                cambio.usuario == self.usuario
                for cambio in CambioStock.objects.all()
            )
        )
        linea = remision.lineas.get(producto=self.px)
        self.assertEqual(linea.stock_anterior, 40)
        self.assertEqual(linea.stock_nuevo, 34)
        self.assertEqual(linea.faltante, 0)

    def test_eliminar_producto_de_una_remision_conserva_el_historial(self):
        self._previsualizar()
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.assertEqual(remision.total_unidades, 10)

        eliminar_producto(self.px)
        self.assertFalse(Producto.objects.filter(pk=self.px.pk).exists())

        linea = remision.lineas.get(producto__isnull=True)
        self.assertEqual(linea.producto_nombre, "Tradicional")
        self.assertEqual(linea.familia_nombre, "Cheesecake")
        self.assertEqual(linea.variacion, "PX")
        self.assertEqual(linea.nombre_producto, "Tradicional · PX")
        self.assertTrue(linea.eliminado)

        remision.refresh_from_db()
        self.assertEqual(remision.total_unidades, 10)
        self.assertEqual(remision.total_descontado, 4)
        self.assertEqual(remision.total_faltante, 6)

        respuesta = self.client.get(reverse("inventario:remisiones"))
        self.assertContains(respuesta, "Cheesecake · PX · Eliminado")
        self.assertContains(respuesta, ">—<")
        self.assertEqual(respuesta.context["remision"].total_faltante, 6)

        detalle = self.client.get(
            reverse("inventario:remisiones_detalle", args=[remision.pk])
        )
        self.assertContains(detalle, "Cheesecake · PX · Eliminado")

    def test_aplicar_remision_ignora_productos_eliminados(self):
        self._previsualizar()
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        eliminar_producto(self.px)

        respuesta = self.client.post(
            reverse("inventario:remisiones_aplicar", args=[remision.pk]),
            follow=True,
        )
        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Remisión aplicada")

        self.mediano.refresh_from_db()
        self.assertEqual(self.mediano.stock, 6)
        remision.refresh_from_db()
        self.assertEqual(remision.total_unidades, 10)
        self.assertEqual(remision.total_descontado, 4)
        self.assertEqual(remision.total_faltante, 6)

    def test_stock_insuficiente_recorta_a_cero_y_registra_faltante(self):
        filas = [
            ["Familia", "Producto", "Variacion", "CEDRITOS"],
            ["CHEESECAKE", "Tradicional", "PX", 50],
        ]
        self._previsualizar(self._xlsx(filas))
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.assertEqual(remision.total_unidades, 50)
        self.assertEqual(remision.total_descontado, 40)
        self.assertEqual(remision.total_faltante, 10)

        self.client.post(
            reverse("inventario:remisiones_aplicar", args=[remision.pk]), follow=True
        )
        self.px.refresh_from_db()
        self.assertEqual(self.px.stock, 0)

        remision.refresh_from_db()
        linea = remision.lineas.get(producto=self.px)
        self.assertEqual(linea.stock_anterior, 40)
        self.assertEqual(linea.stock_nuevo, 0)
        self.assertEqual(linea.faltante, 10)

    def test_archivo_repetido_no_descuenta_dos_veces(self):
        contenido = self._xlsx_bytes(self._filas())
        self._previsualizar(self._xlsx(self._filas(), contenido=contenido))
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.client.post(
            reverse("inventario:remisiones_aplicar", args=[remision.pk]), follow=True
        )

        respuesta = self._previsualizar(self._xlsx(self._filas(), contenido=contenido))
        self.assertContains(respuesta, "ya fue aplicada")
        self.assertEqual(Remision.objects.count(), 1)
        self.px.refresh_from_db()
        self.assertEqual(self.px.stock, 34)

    def test_rechaza_archivos_invalidos(self):
        respuesta = self.client.post(
            reverse("inventario:remisiones_previsualizar"),
            {
                "archivo": SimpleUploadedFile(
                    "remision.csv", b"a,b,c", content_type="text/csv"
                )
            },
        )
        self.assertContains(respuesta, "Sube un archivo .xls o .xlsx")
        self.assertFalse(Remision.objects.exists())

        respuesta = self.client.post(reverse("inventario:remisiones_previsualizar"), {})
        self.assertContains(respuesta, "Selecciona un archivo")

        respuesta = self.client.post(
            reverse("inventario:remisiones_previsualizar"),
            {
                "archivo": SimpleUploadedFile(
                    "roto.xls", b"no soy un excel", content_type="application/vnd.ms-excel"
                )
            },
        )
        self.assertContains(respuesta, "No se pudo abrir el archivo .xls")
        self.assertFalse(Remision.objects.exists())

    def test_cabecera_en_primera_fila(self):
        filas = [
            ["Familia", "Producto", "Variacion", "CHIA"],
            ["CHEESECAKE", "Tradicional", "Mediano", 3],
        ]
        respuesta = self._previsualizar(self._xlsx(filas))
        self.assertEqual(respuesta.status_code, 200)
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.assertEqual(remision.total_unidades, 3)
        self.assertEqual(remision.total_productos, 1)

    def test_menu_y_pagina_de_remisiones(self):
        respuesta = self.client.get(reverse("inventario:remisiones"))
        contenido = respuesta.content.decode()
        self.assertIn("Remisiones", contenido)
        self.assertIn('aria-current="page"', contenido)
        self.assertEqual(contenido.count('aria-current="page"'), 1)

        portada = self.client.get(reverse("inventario:index")).content.decode()
        self.assertIn(reverse("inventario:remisiones"), portada)
        self.assertEqual(portada.count('aria-current="page"'), 1)

    def test_formulario_de_remision_usable_sin_javascript(self):
        contenido = self.client.get(reverse("inventario:remisiones")).content.decode()

        boton = re.search(r"<button[^>]*data-enviar-remision[^>]*>", contenido)
        self.assertIsNotNone(boton)
        self.assertNotIn("disabled", boton.group(0))

        entrada = re.search(r"<input[^>]*name=\"archivo\"[^>]*>", contenido)
        self.assertIsNotNone(entrada)
        self.assertIn('type="file"', entrada.group(0))
        self.assertIn('aria-describedby="ayuda-remision estado-remision"', entrada.group(0))
        self.assertIn("application/octet-stream", entrada.group(0))

        self.assertIn("data-estado-remision", contenido)
        self.assertIn("app.js?v=", contenido)
        self.assertIn("app.css?v=", contenido)

    def test_registra_en_el_log_el_archivo_recibido(self):
        with self.assertLogs("inventario.views", level="INFO") as registro:
            self._previsualizar()
        self.assertTrue(
            any("remision.xlsx" in linea for linea in registro.output),
            registro.output,
        )

    def test_detalle_de_remision_aplicada(self):
        self._previsualizar()
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.client.post(reverse("inventario:remisiones_aplicar", args=[remision.pk]))

        respuesta = self.client.get(
            reverse("inventario:remisiones_detalle", args=[remision.pk])
        )
        contenido = respuesta.content.decode()
        self.assertIn("Aplicada", contenido)
        self.assertIn("Tradicional", contenido)
        self.assertIn("Descontadas", contenido)

    def test_remision_aplicada_no_se_puede_aplicar_de_nuevo(self):
        self._previsualizar()
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.client.post(reverse("inventario:remisiones_aplicar", args=[remision.pk]))

        respuesta = self.client.post(
            reverse("inventario:remisiones_aplicar", args=[remision.pk])
        )
        self.assertEqual(respuesta.status_code, 404)

    @skipUnless(HAY_XLWT, "xlwt no está instalado")
    def test_lee_archivo_xls(self):
        respuesta = self._previsualizar(self._xls(self._filas()))
        self.assertEqual(respuesta.status_code, 200)
        remision = Remision.objects.get(estado=Remision.PENDIENTE)
        self.assertEqual(remision.total_unidades, 10)
        self.assertEqual(remision.total_ignorados, 1)

    @skipUnless(HAY_XLWT, "xlwt no está instalado")
    def test_lee_archivo_xlsx_y_xls_igual(self):
        xlsx = self._previsualizar(self._xlsx(self._filas()))
        self.assertEqual(xlsx.status_code, 200)
        unidades_xlsx = Remision.objects.get(estado=Remision.PENDIENTE).total_unidades

        xls = self._previsualizar(self._xls(self._filas(), "remision.xls"))
        self.assertEqual(xls.status_code, 200)
        unidades_xls = Remision.objects.get(estado=Remision.PENDIENTE).total_unidades

        self.assertEqual(unidades_xlsx, unidades_xls)


class MovimientosTests(SesionIniciadaMixin, TestCase):
    def setUp(self):
        super().setUp()
        self.familia = crear_familia("Cheesecake")
        self.producto = crear_producto(
            self.familia, "Tradicional", "PX", 10
        )

    def _cambio(self, anterior=10, nuevo=15, origen="", cuando=None):
        cambio = CambioStock.objects.create(
            producto=self.producto,
            producto_nombre=self.producto.nombre,
            familia_nombre=self.familia.nombre,
            variacion=self.producto.variacion,
            stock_anterior=anterior,
            stock_nuevo=nuevo,
            origen=origen,
        )
        if cuando is not None:
            CambioStock.objects.filter(pk=cambio.pk).update(creado_en=cuando)
            cambio.refresh_from_db()
        return cambio

    def test_muestra_los_cambios_del_dia(self):
        self._cambio(nuevo=15, origen=ORIGEN_SUMA)

        respuesta = self.client.get(reverse("inventario:movimientos"))

        self.assertEqual(respuesta.status_code, 200)
        contenido = respuesta.content.decode()
        self.assertIn("Movimientos de stock", contenido)
        self.assertIn("Tradicional · PX", contenido)
        self.assertIn("+5", contenido)
        self.assertIn("Suma de stock", contenido)
        self.assertEqual(respuesta.context["fecha"], timezone.localdate())
        self.assertEqual(respuesta.context["resumen"]["cambios"], 1)

    def test_muestra_usuario_e_ip_del_cambio(self):
        cambio = self._cambio(nuevo=15, origen=ORIGEN_PRODUCCION)
        CambioStock.objects.filter(pk=cambio.pk).update(
            usuario_nombre="Ana Pérez", ip="10.0.0.7"
        )

        respuesta = self.client.get(reverse("inventario:movimientos"))

        self.assertContains(respuesta, "Ana Pérez")
        self.assertContains(respuesta, "10.0.0.7")

    def test_movimiento_sin_usuario_se_muestra_como_sistema(self):
        self._cambio(nuevo=15)

        respuesta = self.client.get(reverse("inventario:movimientos"))

        self.assertContains(respuesta, "Sistema")

    def test_dia_sin_cambios_muestra_estado_vacio(self):
        respuesta = self.client.get(
            reverse("inventario:movimientos"), {"fecha": "2020-01-01"}
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Sin cambios de stock")
        self.assertEqual(respuesta.context["resumen"]["productos"], 0)
        self.assertEqual(respuesta.context["resumen"]["cambios"], 0)
        self.assertEqual(respuesta.context["resumen"]["subidas"], 0)
        self.assertEqual(respuesta.context["resumen"]["bajadas"], 0)

    def test_fecha_invalida_cae_en_hoy(self):
        self._cambio(nuevo=15)

        respuesta = self.client.get(
            reverse("inventario:movimientos"), {"fecha": "no-es-fecha"}
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(respuesta.context["fecha"], timezone.localdate())
        self.assertContains(respuesta, "Tradicional · PX")

    def test_navegacion_entre_dias(self):
        hoy = timezone.localdate()
        ayer = hoy - timedelta(days=1)

        respuesta = self.client.get(
            reverse("inventario:movimientos"), {"fecha": ayer.isoformat()}
        )
        self.assertEqual(respuesta.context["anterior"], ayer - timedelta(days=1))
        self.assertEqual(respuesta.context["siguiente"], hoy)
        self.assertContains(respuesta, f"?fecha={hoy.isoformat()}")
        self.assertFalse(respuesta.context["es_hoy"])

        respuesta = self.client.get(reverse("inventario:movimientos"))
        self.assertTrue(respuesta.context["es_hoy"])
        self.assertIsNone(respuesta.context["siguiente"])

    def test_resumen_suma_y_descuenta_cada_cambio(self):
        self._cambio(anterior=10, nuevo=15)
        self._cambio(anterior=15, nuevo=7)
        self._cambio(anterior=7, nuevo=9)

        respuesta = self.client.get(reverse("inventario:movimientos"))

        resumen = respuesta.context["resumen"]
        self.assertEqual(resumen["productos"], 1)
        self.assertEqual(resumen["cambios"], 3)
        self.assertEqual(resumen["subidas"], 7)
        self.assertEqual(resumen["bajadas"], 8)

    def test_cambio_a_las_2359_pertenece_a_su_dia(self):
        hoy = timezone.localdate()
        manana = hoy + timedelta(days=1)
        cuando = timezone.make_aware(datetime.combine(hoy, time(23, 59)))
        self._cambio(nuevo=15, cuando=cuando)

        respuesta = self.client.get(reverse("inventario:movimientos"))
        self.assertContains(respuesta, "Tradicional · PX")

        respuesta = self.client.get(
            reverse("inventario:movimientos"), {"fecha": manana.isoformat()}
        )
        self.assertContains(respuesta, "Sin cambios de stock")

    def test_producto_eliminado_conserva_el_historial(self):
        cambio = self._cambio(nuevo=8)

        self.producto.delete()

        self.assertTrue(CambioStock.objects.filter(pk=cambio.pk).exists())
        cambio.refresh_from_db()
        self.assertIsNone(cambio.producto)
        respuesta = self.client.get(reverse("inventario:movimientos"))
        self.assertContains(respuesta, "Tradicional · PX")
        self.assertContains(respuesta, "Eliminado")

    def test_origen_editar_y_sumar(self):
        self.client.post(
            reverse("inventario:actualizar_stock", args=[self.producto.pk]),
            {"stock": "20"},
        )
        self.assertEqual(CambioStock.objects.latest("pk").origen, ORIGEN_EDICION)

        self.client.post(
            reverse("inventario:agregar_stock", args=[self.producto.pk]),
            {"cantidad": "3"},
        )
        self.assertEqual(CambioStock.objects.latest("pk").origen, ORIGEN_PRODUCCION)

    def test_origen_importacion(self):
        contenido = "Familia|Producto|Variacion|uno\nCHEESECAKE|Tradicional|PX|9\n"
        importar_reporte(
            SimpleUploadedFile(
                "reporte.txt", contenido.encode("utf-8"), content_type="text/plain"
            )
        )

        self.assertEqual(CambioStock.objects.latest("pk").origen, ORIGEN_IMPORTACION)

    def test_paginacion_de_movimientos(self):
        for indice in range(51):
            self._cambio(anterior=indice, nuevo=indice + 1)

        respuesta = self.client.get(reverse("inventario:movimientos"))

        self.assertEqual(respuesta.context["pagina"].paginator.num_pages, 2)
        self.assertEqual(len(respuesta.context["pagina"].object_list), 50)
        self.assertContains(respuesta, "Mostrando")

        respuesta = self.client.get(
            reverse("inventario:movimientos"), {"page": "2"}
        )
        self.assertEqual(len(respuesta.context["pagina"].object_list), 1)

    def test_menu_marca_un_solo_modulo_activo(self):
        respuesta = self.client.get(reverse("inventario:movimientos"))

        contenido = respuesta.content.decode()
        menu = contenido[contenido.index('aria-label="Módulos"') :]
        menu = menu[: menu.index("</nav>")]
        self.assertEqual(menu.count('aria-current="page"'), 1)
        self.assertIn(
            f'href="{reverse("inventario:movimientos")}"', contenido
        )

    def test_inventario_enlaza_a_movimientos(self):
        respuesta = self.client.get(reverse("inventario:index"))

        self.assertContains(respuesta, reverse("inventario:movimientos"))
        self.assertContains(respuesta, "Ver movimientos del día")


class ProduccionDiaTests(SesionIniciadaMixin, TestCase):
    """Exportación en Excel de lo añadido durante un día."""

    def setUp(self):
        super().setUp()
        self.familia = crear_familia("Cheesecake")
        self.tradicional = crear_producto(
            self.familia, "Tradicional", "PX", 10
        )
        self.cup = crear_producto(
            self.familia, "American Cup", "Chocolate", 4
        )

    def _sumar(self, producto, cantidad):
        return self.client.post(
            reverse("inventario:agregar_stock", args=[producto.pk]),
            {"cantidad": str(cantidad)},
        )

    def _exportar(self, **parametros):
        return self.client.get(reverse("inventario:exportar_dia"), parametros)

    def _libro(self, respuesta):
        return load_workbook(BytesIO(respuesta.content))

    def test_exportar_dia_resume_y_detalla_la_produccion(self):
        self._sumar(self.cup, 2)
        self._sumar(self.tradicional, 3)
        self._sumar(self.cup, 1)

        respuesta = self._exportar()

        self.assertEqual(respuesta.status_code, 200)
        self.assertEqual(
            respuesta["Content-Type"],
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
        hoy = timezone.localdate()
        self.assertRegex(
            respuesta["Content-Disposition"],
            r'filename="produccion-\d{4}-\d{2}-\d{2}\.xlsx"',
        )

        libro = self._libro(respuesta)
        self.assertEqual(libro.sheetnames, ["Resumen", "Detalle"])

        resumen = libro["Resumen"]
        self.assertEqual(resumen["A1"].value, f"Producción del {hoy:%d/%m/%Y}")
        self.assertEqual(
            [celda.value for celda in resumen[2]],
            [
                "Familia",
                "Producto",
                "Variación",
                "Stock al inicio",
                "Añadido hoy",
                "Otros cambios",
                "Stock al cierre",
            ],
        )
        filas = list(resumen.iter_rows(min_row=3, max_row=4, values_only=True))
        self.assertEqual(
            filas,
            [
                ("Cheesecake", "American Cup", "Chocolate", 4, 3, 0, 7),
                ("Cheesecake", "Tradicional", "PX", 10, 3, 0, 13),
            ],
        )
        self.assertEqual(
            list(resumen.iter_rows(min_row=5, max_row=5, values_only=True))[0],
            ("Total", None, None, None, 6, 0, None),
        )

        detalle = libro["Detalle"]
        self.assertEqual(
            [celda.value for celda in detalle[2]],
            [
                "Hora",
                "Familia",
                "Producto",
                "Variación",
                "Stock antes",
                "Añadido",
                "Stock después",
                "Usuario",
            ],
        )
        movimientos = list(
            detalle.iter_rows(min_row=3, max_row=5, values_only=True)
        )
        self.assertEqual(len(movimientos), 3)
        self.assertEqual(
            movimientos[0][2:], ("American Cup", "Chocolate", 4, 2, 6, "Operario")
        )
        self.assertEqual(
            movimientos[1][2:], ("Tradicional", "PX", 10, 3, 13, "Operario")
        )
        self.assertEqual(
            movimientos[2][2:], ("American Cup", "Chocolate", 6, 1, 7, "Operario")
        )
        for movimiento in movimientos:
            self.assertRegex(movimiento[0], r"^\d{2}:\d{2}$")

    def test_ediciones_y_remisiones_no_cuentan_como_anadido(self):
        self.client.post(
            reverse("inventario:actualizar_stock", args=[self.tradicional.pk]),
            {"stock": "25"},
        )
        CambioStock.objects.create(
            producto=self.tradicional,
            producto_nombre=self.tradicional.nombre,
            familia_nombre=self.familia.nombre,
            variacion=self.tradicional.variacion,
            stock_anterior=25,
            stock_nuevo=20,
            origen=ORIGEN_REMISION,
        )

        libro = self._libro(self._exportar())

        fila = list(
            libro["Resumen"].iter_rows(min_row=3, max_row=3, values_only=True)
        )[0]
        self.assertEqual(fila, ("Cheesecake", "Tradicional", "PX", 10, 0, 10, 20))
        self.assertEqual(libro["Detalle"].max_row, 2)

    def test_producto_eliminado_aparece_en_el_reporte(self):
        self._sumar(self.tradicional, 2)
        self.tradicional.delete()

        libro = self._libro(self._exportar())

        fila = list(
            libro["Resumen"].iter_rows(min_row=3, max_row=3, values_only=True)
        )[0]
        self.assertEqual(fila, ("Cheesecake", "Tradicional", "PX", 10, 2, 0, 12))

    def test_dia_sin_produccion_genera_libro_con_encabezados(self):
        ayer = timezone.localdate() - timedelta(days=1)

        respuesta = self._exportar(fecha=ayer.isoformat())

        self.assertEqual(respuesta.status_code, 200)
        self.assertIn(f"produccion-{ayer:%Y-%m-%d}.xlsx", respuesta["Content-Disposition"])
        libro = self._libro(respuesta)
        self.assertEqual(libro["Resumen"].max_row, 2)
        self.assertEqual(libro["Detalle"].max_row, 2)

    def test_fecha_invalida_o_futura_cae_en_hoy(self):
        manana = (timezone.localdate() + timedelta(days=1)).isoformat()

        for parametros in ({"fecha": "no-es-fecha"}, {"fecha": manana}):
            respuesta = self._exportar(**parametros)
            self.assertEqual(respuesta.status_code, 200)
            self.assertIn(
                f"produccion-{timezone.localdate():%Y-%m-%d}.xlsx",
                respuesta["Content-Disposition"],
            )

    def test_boton_exportar_dia_en_movimientos(self):
        respuesta = self.client.get(reverse("inventario:movimientos"))

        self.assertContains(respuesta, "Exportar día")
        self.assertContains(respuesta, reverse("inventario:exportar_dia"))
        self.assertContains(
            respuesta,
            f"?fecha={timezone.localdate():%Y-%m-%d}",
        )

    def test_sumar_desde_tabla_tambien_es_produccion(self):
        self.client.post(
            reverse("inventario:agregar_stock", args=[self.cup.pk]),
            {"cantidad": "5", "origen": "tabla"},
        )

        self.assertEqual(CambioStock.objects.latest("pk").origen, ORIGEN_PRODUCCION)


class RespaldosTests(SesionIniciadaMixin, TransactionTestCase):
    """Creación, descarga y borrado de respaldos."""

    def setUp(self):
        super().setUp()
        self.carpeta = Path(tempfile.mkdtemp(prefix="respaldos-test-"))
        self.override = override_settings(RESPALDOS_DIR=self.carpeta)
        self.override.enable()
        self.addCleanup(self.override.disable)
        self.addCleanup(shutil.rmtree, self.carpeta, ignore_errors=True)

        familia = crear_familia("Cheesecake")
        crear_producto(familia, "Tradicional", "PX", 10)

    def _crear(self):
        return self.client.post(reverse("inventario:respaldo_crear"))

    def _archivos(self):
        return sorted(self.carpeta.glob("respaldo-*.zip"))

    def test_pagina_de_respaldos(self):
        respuesta = self.client.get(reverse("inventario:respaldos"))

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Respaldos")
        self.assertContains(respuesta, "Crear respaldo")
        self.assertContains(respuesta, "Aún no hay respaldos")
        self.assertEqual(respuesta.context["modulo"], "respaldos")

        contenido = respuesta.content.decode()
        menu = contenido[contenido.index('aria-label="Módulos"') :]
        menu = menu[: menu.index("</nav>")]
        self.assertEqual(menu.count('aria-current="page"'), 1)
        self.assertIn(f'href="{reverse("inventario:respaldos")}"', contenido)

    def test_crear_respaldo_con_base_de_datos_y_stock(self):
        respuesta = self._crear()

        self.assertRedirects(respuesta, reverse("inventario:respaldos"))
        archivos = self._archivos()
        self.assertEqual(len(archivos), 1)
        self.assertRegex(
            archivos[0].name, r"^respaldo-\d{4}-\d{2}-\d{2}-\d{6}\.zip$"
        )

        with zipfile.ZipFile(archivos[0]) as archivo:
            nombres = archivo.namelist()
            self.assertEqual(len(nombres), 3)
            self.assertIn("LEEME.txt", nombres)
            nombre_db = next(n for n in nombres if n.endswith(".sqlite3"))
            nombre_stock = next(n for n in nombres if n.endswith(".xlsx"))
            self.assertTrue(nombre_db.startswith("db-"))
            self.assertTrue(nombre_stock.startswith("stock-"))

            with tempfile.TemporaryDirectory() as temporal:
                archivo.extract(nombre_db, temporal)
                with closing(sqlite3.connect(Path(temporal) / nombre_db)) as conexion:
                    total = conexion.execute(
                        "SELECT COUNT(*) FROM inventario_producto"
                    ).fetchone()[0]
            self.assertEqual(total, 1)

            libro = load_workbook(BytesIO(archivo.read(nombre_stock)))
        hoja = libro["Stock"]
        self.assertEqual(hoja.max_row, 2)
        self.assertEqual(hoja["B2"].value, "Tradicional")

    def test_listado_y_descarga(self):
        self._crear()
        nombre = self._archivos()[0].name

        respuesta = self.client.get(reverse("inventario:respaldos"))
        self.assertContains(respuesta, nombre)
        self.assertContains(respuesta, "Descargar")

        descarga = self.client.get(
            reverse("inventario:respaldo_descargar", args=[nombre])
        )
        self.assertEqual(descarga.status_code, 200)
        self.assertEqual(descarga["Content-Type"], "application/zip")
        self.assertIn(nombre, descarga["Content-Disposition"])
        contenido = b"".join(descarga.streaming_content)
        self.assertEqual(contenido, (self.carpeta / nombre).read_bytes())

    def test_eliminar_respaldo(self):
        self._crear()
        nombre = self._archivos()[0].name

        respuesta = self.client.post(
            reverse("inventario:respaldo_eliminar", args=[nombre])
        )

        self.assertRedirects(respuesta, reverse("inventario:respaldos"))
        self.assertFalse((self.carpeta / nombre).exists())
        self.assertEqual(self._archivos(), [])

    def test_eliminar_solo_acepta_post(self):
        self._crear()
        nombre = self._archivos()[0].name

        respuesta = self.client.get(
            reverse("inventario:respaldo_eliminar", args=[nombre])
        )

        self.assertEqual(respuesta.status_code, 405)
        self.assertTrue((self.carpeta / nombre).exists())

    def test_nombres_invalidos_devuelven_404(self):
        respuesta = self.client.get(
            reverse("inventario:respaldo_descargar", args=["db.sqlite3"])
        )
        self.assertEqual(respuesta.status_code, 404)

        respuesta = self.client.post(
            reverse("inventario:respaldo_eliminar", args=["db.sqlite3"])
        )
        self.assertEqual(respuesta.status_code, 404)

    def test_lista_respaldos_mas_recientes_primero(self):
        self._crear()
        self._crear()

        respaldos = listar_respaldos()

        self.assertEqual(len(respaldos), 2)
        self.assertGreater(respaldos[0].nombre, respaldos[1].nombre)
        self.assertTrue(all(respaldo.tamano > 0 for respaldo in respaldos))

    def test_comando_respaldar_y_conservar(self):
        call_command("respaldar")
        call_command("respaldar")
        self.assertEqual(len(listar_respaldos()), 2)

        call_command("respaldar", conservar=1)

        respaldos = listar_respaldos()
        self.assertEqual(len(respaldos), 1)
        self.assertEqual(len(self._archivos()), 1)


@override_settings(
    PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"]
)
class AutenticacionTests(TestCase):
    """Acceso obligatorio y autoría de los cambios de stock."""

    def setUp(self):
        self.usuario = get_user_model().objects.create_user(
            username="ana",
            password="clave-segura",
            first_name="Ana",
            last_name="Pérez",
        )
        self.familia = crear_familia("Cheesecake")
        self.producto = crear_producto(self.familia, "Tradicional", "PX", 10)

    def _sumar(self, cantidad="1", **extra):
        return self.client.post(
            reverse("inventario:agregar_stock", args=[self.producto.pk]),
            {"cantidad": cantidad},
            **extra,
        )

    def test_la_app_exige_sesion(self):
        respuesta = self.client.get(reverse("inventario:index"))

        self.assertEqual(respuesta.status_code, 302)
        self.assertIn(reverse("login"), respuesta["Location"])
        self.assertIn("next=", respuesta["Location"])

    def test_peticion_htmx_sin_sesion_redirige_al_login(self):
        respuesta = self.client.get(
            reverse("inventario:index"), HTTP_HX_REQUEST="true"
        )

        self.assertEqual(respuesta.status_code, 401)
        self.assertIn(reverse("login"), respuesta["HX-Redirect"])
        self.assertIn("next=", respuesta["HX-Redirect"])

    def test_post_sin_sesion_no_cambia_el_stock(self):
        respuesta = self._sumar("3")

        self.assertEqual(respuesta.status_code, 302)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)
        self.assertFalse(CambioStock.objects.exists())

    def test_pagina_de_login(self):
        respuesta = self.client.get(reverse("login"))

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "Ingresar")
        self.assertContains(respuesta, "csrfmiddlewaretoken")

    def test_login_correcto_redirige_al_inventario(self):
        respuesta = self.client.post(
            reverse("login"),
            {"username": "ana", "password": "clave-segura"},
        )

        self.assertRedirects(respuesta, reverse("inventario:index"))
        self.assertEqual(
            int(self.client.session["_auth_user_id"]), self.usuario.pk
        )

    def test_login_incorrecto_muestra_error(self):
        respuesta = self.client.post(
            reverse("login"),
            {"username": "ana", "password": "equivocada"},
        )

        self.assertEqual(respuesta.status_code, 200)
        self.assertContains(respuesta, "incorrectos")
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_logout_solo_acepta_post(self):
        self.client.force_login(self.usuario)

        self.assertEqual(self.client.get(reverse("logout")).status_code, 405)

        respuesta = self.client.post(reverse("logout"))
        self.assertRedirects(
            respuesta, reverse("login"), fetch_redirect_response=False
        )
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_cabecera_muestra_al_usuario_y_el_boton_de_salida(self):
        self.client.force_login(self.usuario)

        respuesta = self.client.get(reverse("inventario:index"))

        self.assertContains(respuesta, "Ana Pérez")
        self.assertContains(respuesta, "Cerrar sesión")
        self.assertContains(respuesta, reverse("logout"))

    def test_suma_registra_usuario_ip_y_navegador(self):
        self.client.force_login(self.usuario)

        self._sumar("2", HTTP_USER_AGENT="Navegador de prueba")

        cambio = CambioStock.objects.latest("pk")
        self.assertEqual(cambio.usuario, self.usuario)
        self.assertEqual(cambio.usuario_nombre, "Ana Pérez")
        self.assertEqual(cambio.ip, "127.0.0.1")
        self.assertEqual(cambio.agente, "Navegador de prueba")

    def test_no_confia_en_x_forwarded_for_por_defecto(self):
        self.client.force_login(self.usuario)

        self._sumar("1", HTTP_X_FORWARDED_FOR="8.8.8.8")

        self.assertEqual(CambioStock.objects.latest("pk").ip, "127.0.0.1")

    def test_deshacer_queda_firmado_por_quien_lo_hace(self):
        self.client.force_login(self.usuario)
        self._sumar("3")
        suma = CambioStock.objects.latest("pk")

        supervisor = get_user_model().objects.create_user(
            username="luis",
            password="clave-segura",
            first_name="Luis",
        )
        self.client.force_login(supervisor)
        respuesta = self.client.post(
            reverse("inventario:deshacer_stock", args=[self.producto.pk]),
            {"cambio": suma.pk},
        )

        self.assertEqual(respuesta.status_code, 200)
        deshecho = CambioStock.objects.latest("pk")
        self.assertEqual(deshecho.origen, ORIGEN_DESHACER)
        self.assertEqual(deshecho.usuario, supervisor)
        self.assertEqual(deshecho.usuario_nombre, "Luis")

    def test_usuario_eliminado_conserva_el_nombre_en_el_historial(self):
        self.client.force_login(self.usuario)
        self._sumar("1")
        cambio = CambioStock.objects.latest("pk")

        self.usuario.delete()
        cambio.refresh_from_db()

        self.assertIsNone(cambio.usuario)
        self.assertEqual(cambio.usuario_nombre, "Ana Pérez")

    def test_importacion_tambien_registra_al_usuario(self):
        archivo = SimpleUploadedFile(
            "reporte.txt",
            (
                "Familia|Producto|Variacion|cedritos|calle 109\n"
                "CHEESECAKE|TRADICIONAL|PX|2|3\n"
            ).encode("utf-8"),
            content_type="text/plain",
        )
        self.client.force_login(self.usuario)

        respuesta = self.client.post(
            reverse("inventario:importar_ejecutar"), {"archivo": archivo}
        )

        self.assertEqual(respuesta.status_code, 302)
        cambio = CambioStock.objects.latest("pk")
        self.assertEqual(cambio.origen, ORIGEN_IMPORTACION)
        self.assertEqual(cambio.usuario, self.usuario)


class AdminBorradoTests(TestCase):
    """Solo el superusuario borra remisiones y movimientos desde el admin."""

    def setUp(self):
        self.familia = crear_familia()
        self.producto = crear_producto(self.familia, stock=10)
        self.remision = Remision.objects.create(
            archivo="remision.xls",
            referencia="UID1",
            hash="a" * 64,
            estado=Remision.APLICADA,
        )
        RemisionLinea.objects.create(
            remision=self.remision,
            producto=self.producto,
            producto_nombre=self.producto.nombre,
            familia_nombre=self.familia.nombre,
            unidades=3,
            stock_anterior=10,
            stock_nuevo=7,
        )
        self.cambio = CambioStock.objects.create(
            producto=self.producto,
            producto_nombre=self.producto.nombre,
            familia_nombre=self.familia.nombre,
            origen=ORIGEN_EDICION,
            stock_anterior=10,
            stock_nuevo=7,
        )

    def _superusuario(self):
        return get_user_model().objects.create_superuser(
            username="jefe", password="clave-segura-123"
        )

    def test_superusuario_borra_movimiento(self):
        self.client.force_login(self._superusuario())
        respuesta = self.client.post(
            reverse("admin:inventario_cambiostock_delete", args=[self.cambio.pk]),
            {"post": "yes"},
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertFalse(CambioStock.objects.filter(pk=self.cambio.pk).exists())

    def test_superusuario_borra_remision_sin_tocar_el_stock(self):
        self.client.force_login(self._superusuario())
        respuesta = self.client.post(
            reverse("admin:inventario_remision_delete", args=[self.remision.pk]),
            {"post": "yes"},
        )
        self.assertEqual(respuesta.status_code, 302)
        self.assertFalse(Remision.objects.filter(pk=self.remision.pk).exists())
        self.assertEqual(RemisionLinea.objects.count(), 0)
        self.producto.refresh_from_db()
        self.assertEqual(self.producto.stock, 10)

    def test_staff_no_puede_borrar(self):
        staff = get_user_model().objects.create_user(
            username="staff", is_staff=True
        )
        self.client.force_login(staff)
        self.client.post(
            reverse("admin:inventario_cambiostock_delete", args=[self.cambio.pk]),
            {"post": "yes"},
        )
        self.client.post(
            reverse("admin:inventario_remision_delete", args=[self.remision.pk]),
            {"post": "yes"},
        )
        self.assertTrue(CambioStock.objects.filter(pk=self.cambio.pk).exists())
        self.assertTrue(Remision.objects.filter(pk=self.remision.pk).exists())

    def test_admin_borra_producto_y_recalcula_la_remision_pendiente(self):
        producto = crear_producto(self.familia, nombre="Pendiente", stock=5)
        pendiente = Remision.objects.create(
            archivo="pendiente.xls", hash="b" * 64, estado=Remision.PENDIENTE
        )
        RemisionLinea.objects.create(
            remision=pendiente,
            producto=producto,
            producto_nombre=producto.nombre,
            familia_nombre=self.familia.nombre,
            unidades=4,
            stock_anterior=5,
            stock_nuevo=1,
        )
        self.client.force_login(self._superusuario())
        self.client.post(
            reverse("admin:inventario_producto_delete", args=[producto.pk]),
            {"post": "yes"},
        )
        self.assertFalse(Producto.objects.filter(pk=producto.pk).exists())
        pendiente.refresh_from_db()
        self.assertEqual(pendiente.total_descontado, 0)
        self.assertEqual(pendiente.total_faltante, 4)
        self.assertIsNone(pendiente.lineas.get().producto)

