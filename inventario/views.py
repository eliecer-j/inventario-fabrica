from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from functools import reduce
from operator import and_

from django.conf import settings
from django.contrib import messages
from django.contrib.humanize.templatetags.humanize import intcomma
from django.core.paginator import Paginator
from django.db.models import Count, ProtectedError, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET, require_POST

from .exportacion import generar_xlsx, generar_xlsx_dia
from .forms import ProductoForm
from .models import (
    ORIGEN_DESHACER,
    ORIGEN_EDICION,
    ORIGEN_PRODUCCION,
    CambioStock,
    Familia,
    Producto,
    Remision,
)
from .movimientos import (
    del_dia as movimientos_del_dia,
    resumen as resumen_movimientos,
    ventana_paginas,
)
from .red import datos_cliente
from .remisiones import (
    ErrorRemision,
    actualizar_totales,
    aplicar_remision,
    registrar_previsualizacion,
)
from .respaldos import (
    ErrorRespaldo,
    crear_respaldo,
    eliminar_respaldo,
    listar_respaldos,
    ruta_respaldo,
)
from .services import ErrorImportacion, importar_reporte
from .utils import tokens_busqueda

logger = logging.getLogger(__name__)

ESTADOS = {
    "agotado": "Agotado",
    "disponible": "Disponible",
}


# ---------------------------------------------------------------------------
# Contexto compartido
# ---------------------------------------------------------------------------


def _catalogo_familias():
    return Familia.objects.annotate(
        total=Count("productos", filter=Q(productos__activo=True))
    ).order_by("nombre")


def _estadisticas() -> dict:
    agregados = Producto.objects.filter(activo=True).aggregate(
        productos=Count("id"), unidades=Sum("stock")
    )
    return {
        "productos": agregados["productos"] or 0,
        "unidades": agregados["unidades"] or 0,
        "agotados": Producto.objects.filter(activo=True, stock=0).count(),
    }


def _filtrar_productos(request):
    q = request.GET.get("q", "").strip()
    familia_slug = request.GET.get("familia", "").strip()
    estado = request.GET.get("estado", "").strip()
    magic = request.GET.get("magic", "1") != "0"

    productos = Producto.objects.filter(activo=True).select_related("familia")
    if magic:
        productos = productos.annotate(
            cantidad_cambios_stock=Count("cambios_stock")
        ).order_by(
            "-cantidad_cambios_stock", "familia__nombre", "nombre", "variacion"
        )

    tokens = tokens_busqueda(q)
    if tokens:
        productos = productos.filter(
            reduce(and_, (Q(clave__contains=token) for token in tokens))
        )

    if familia_slug:
        productos = productos.filter(familia__slug=familia_slug)

    if estado == "agotado":
        productos = productos.filter(stock=0)
    elif estado == "disponible":
        productos = productos.filter(stock__gt=0)

    return {
        "productos": productos,
        "q": q,
        "familia_slug": familia_slug,
        "estado": estado if estado in ESTADOS else "",
        "magic": magic,
    }


def _ventana_paginas(pagina, vecinos: int = 2):
    total = pagina.paginator.num_pages
    if total <= 7:
        return list(range(1, total + 1))
    numeros = {1, total}
    numeros.update(
        range(max(2, pagina.number - vecinos), min(total, pagina.number + vecinos) + 1)
    )
    resultado = []
    anterior = None
    for numero in sorted(numeros):
        if anterior is not None and numero - anterior > 1:
            resultado.append(None)
        resultado.append(numero)
        anterior = numero
    return resultado


def _contexto_listado(request) -> dict:
    datos = _filtrar_productos(request)
    productos = datos["productos"]
    total = productos.count()

    paginador = Paginator(productos, settings.PRODUCTOS_POR_PAGINA)
    pagina = paginador.get_page(request.GET.get("page"))

    parametros = request.GET.copy()
    parametros.pop("page", None)
    for clave in ("q", "familia", "estado", "page"):
        if parametros.get(clave, "") == "":
            parametros.pop(clave, None)
    querystring = parametros.urlencode()

    resultados = []
    if datos["q"]:
        resultados = list(productos[: settings.RESULTADOS_BUSQUEDA])

    return {
        **datos,
        "total": total,
        "pagina": pagina,
        "resultados": resultados,
        "familias": _catalogo_familias(),
        "estadisticas": _estadisticas(),
        "paginas": _ventana_paginas(pagina),
        "querystring": querystring,
        "es_htmx": request.headers.get("HX-Request") == "true",
        "estados": ESTADOS,
        "modulo": "inventario",
    }


def _stats_oob() -> str:
    return render_to_string(
        "inventario/partials/stats.html",
        {"estadisticas": _estadisticas(), "oob": True},
        request=None,
    )


def _disparadores(eventos: dict) -> str:
    # ASCII puro: los encabezados HTTP de Django se codifican en latin-1.
    return json.dumps(eventos, ensure_ascii=True)


def _toast(mensaje: str, tipo: str = "success") -> dict:
    return {"toast": {"mensaje": mensaje, "tipo": tipo}}


# ---------------------------------------------------------------------------
# Vistas principales
# ---------------------------------------------------------------------------


@require_GET
def index(request):
    contexto = _contexto_listado(request)
    if request.headers.get("HX-Request") == "true":
        return render(request, "inventario/partials/listado.html", contexto)
    contexto["puede_importar"] = True
    return render(request, "inventario/index.html", contexto)


@require_GET
def exportar_stock(request):
    respuesta = HttpResponse(
        generar_xlsx(),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    nombre = f"stock-{timezone.localdate():%Y-%m-%d}.xlsx"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta


def _fecha_movimientos(valor: str) -> date:
    if not valor:
        return timezone.localdate()
    try:
        fecha = date.fromisoformat(valor)
    except (TypeError, ValueError):
        return timezone.localdate()
    if not 2000 <= fecha.year <= 2100:
        return timezone.localdate()
    return fecha


@require_GET
def movimientos(request):
    hoy = timezone.localdate()
    fecha = _fecha_movimientos(request.GET.get("fecha", ""))
    base = movimientos_del_dia(fecha)
    paginador = Paginator(base, settings.MOVIMIENTOS_POR_PAGINA)
    pagina = paginador.get_page(request.GET.get("page"))
    return render(
        request,
        "inventario/movimientos.html",
        {
            "modulo": "movimientos",
            "fecha": fecha,
            "hoy": hoy,
            "ayer": hoy - timedelta(days=1),
            "anterior": fecha - timedelta(days=1),
            "siguiente": fecha + timedelta(days=1) if fecha < hoy else None,
            "es_hoy": fecha == hoy,
            "resumen": resumen_movimientos(base),
            "pagina": pagina,
            "paginas": ventana_paginas(pagina),
            "puede_importar": True,
        },
    )


@require_GET
def exportar_dia(request):
    """Descarga el Excel con la producción del día consultado."""
    hoy = timezone.localdate()
    fecha = _fecha_movimientos(request.GET.get("fecha", ""))
    if fecha > hoy:
        fecha = hoy
    respuesta = HttpResponse(
        generar_xlsx_dia(fecha),
        content_type=(
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        ),
    )
    nombre = f"produccion-{fecha:%Y-%m-%d}.xlsx"
    respuesta["Content-Disposition"] = f'attachment; filename="{nombre}"'
    return respuesta


@require_POST
def actualizar_stock(request, pk: int):
    producto = get_object_or_404(Producto, pk=pk, activo=True)
    valor = request.POST.get("stock", "").strip()
    try:
        nuevo = int(valor)
    except (TypeError, ValueError):
        return HttpResponseBadRequest("El stock debe ser un número entero.")
    if nuevo < 0 or nuevo > 1_000_000:
        return HttpResponseBadRequest("El stock debe estar entre 0 y 1.000.000.")

    producto.stock = nuevo
    producto.save(origen_cambio=ORIGEN_EDICION, **datos_cliente(request))

    respuesta = render_to_string(
        "inventario/partials/fila.html",
        {"producto": producto},
        request=request,
    ) + _stats_oob()
    respuesta = HttpResponse(respuesta)
    respuesta["HX-Trigger"] = _disparadores(
        {
            "stockCambiado": {
                "id": producto.pk,
                "stock": producto.stock,
                "estado": producto.estado,
                "estadoEtiqueta": producto.estado_etiqueta,
            },
            **_toast(
                f"Stock de «{producto.nombre_completo}» actualizado a "
                f"{producto.stock} "
                f"{'ud.' if producto.stock == 1 else 'uds.'}"
            ),
        }
    )
    return respuesta


@require_POST
def agregar_stock(request, pk: int):
    producto = get_object_or_404(Producto, pk=pk, activo=True)
    valor = request.POST.get("cantidad", "1").strip()
    try:
        cantidad = int(valor)
    except (TypeError, ValueError):
        return HttpResponseBadRequest("La cantidad debe ser un número entero.")
    if cantidad < 1 or cantidad > 100_000:
        return HttpResponseBadRequest("La cantidad debe estar entre 1 y 100.000.")

    producto.stock += cantidad
    producto.save(origen_cambio=ORIGEN_PRODUCCION, **datos_cliente(request))
    cambio = producto.cambios_stock.order_by("-pk").first()

    respuesta = render_to_string(
        "inventario/partials/resultado_fila.html",
        {"producto": producto},
        request=request,
    ) + _stats_oob()
    if request.POST.get("origen") == "tabla":
        # Desde la tabla solo hacen falta las métricas: la fila se actualiza
        # con el evento stockCambiado y el formulario se reinicia por JS.
        respuesta = _stats_oob()
    respuesta = HttpResponse(respuesta)

    datos_stock = {
        "id": producto.pk,
        "stock": producto.stock,
        "estado": producto.estado,
        "estadoEtiqueta": producto.estado_etiqueta,
    }
    respuesta["HX-Trigger"] = _disparadores(
        {
            "stockCambiado": datos_stock,
            "stockSumado": {
                **datos_stock,
                "cantidad": cantidad,
                "cambio": cambio.pk if cambio else None,
                "nombre": producto.nombre_completo,
                "deshacerUrl": reverse(
                    "inventario:deshacer_stock", args=[producto.pk]
                ),
            },
        }
    )
    return respuesta


@require_POST
def deshacer_stock(request, pk: int):
    """Revierte una suma reciente si el stock no cambió desde entonces."""
    producto = get_object_or_404(Producto, pk=pk, activo=True)
    try:
        cambio_id = int(request.POST.get("cambio", ""))
    except (TypeError, ValueError):
        return HttpResponseBadRequest("El cambio no es válido.")

    cambio = get_object_or_404(CambioStock, pk=cambio_id, producto=producto)
    if cambio.delta <= 0 or cambio.origen != ORIGEN_PRODUCCION:
        return HttpResponseBadRequest("Ese cambio no fue una suma de stock.")
    if producto.stock != cambio.stock_nuevo:
        respuesta = HttpResponse(status=409)
        respuesta["HX-Trigger"] = _disparadores(
            _toast(
                "No se pudo deshacer: el stock cambió después de esa suma.",
                "error",
            )
        )
        return respuesta

    producto.stock = cambio.stock_anterior
    producto.save(origen_cambio=ORIGEN_DESHACER, **datos_cliente(request))

    respuesta = HttpResponse(_stats_oob())
    respuesta["HX-Trigger"] = _disparadores(
        {
            "stockCambiado": {
                "id": producto.pk,
                "stock": producto.stock,
                "estado": producto.estado,
                "estadoEtiqueta": producto.estado_etiqueta,
            },
            **_toast(
                f"Se deshizo la suma de {cambio.delta} "
                f"{'ud.' if cambio.delta == 1 else 'uds.'} en "
                f"«{producto.nombre_completo}» (total {producto.stock})."
            ),
        }
    )
    return respuesta


# ---------------------------------------------------------------------------
# CRUD de productos
# ---------------------------------------------------------------------------


def _modal_producto(request, producto: Producto | None):
    if request.method == "POST":
        formulario = ProductoForm(request.POST, instance=producto)
        if formulario.is_valid():
            guardado = formulario.save(**datos_cliente(request))
            es_nuevo = producto is None
            respuesta = HttpResponse(_stats_oob())
            respuesta["HX-Trigger"] = _disparadores(
                {
                    "productoGuardado": {
                        "id": guardado.pk,
                        "creado": es_nuevo,
                    },
                    **_toast(
                        f"Producto «{guardado.nombre_completo}» "
                        f"{'creado' if es_nuevo else 'actualizado'}."
                    ),
                }
            )
            return respuesta
    else:
        formulario = ProductoForm(instance=producto)

    return render(
        request,
        "inventario/partials/modal_producto.html",
        {
            "formulario": formulario,
            "producto": producto,
            "familias": _catalogo_familias(),
        },
    )


@require_GET
def producto_nuevo(request):
    return _modal_producto(request, None)


@require_POST
def producto_crear(request):
    return _modal_producto(request, None)


@require_GET
def producto_editar(request, pk: int):
    producto = get_object_or_404(Producto, pk=pk)
    return _modal_producto(request, producto)


@require_POST
def producto_actualizar(request, pk: int):
    producto = get_object_or_404(Producto, pk=pk)
    return _modal_producto(request, producto)


@require_POST
def producto_eliminar(request, pk: int):
    producto = get_object_or_404(Producto, pk=pk)
    nombre = producto.nombre_completo
    remisiones_afectadas = list(
        Remision.objects.filter(
            estado=Remision.PENDIENTE, lineas__producto=producto
        ).distinct()
    )
    try:
        producto.delete()
    except ProtectedError:
        logger.warning("No se pudo eliminar el producto %s: tiene referencias", pk)
        respuesta = HttpResponse(status=409)
        respuesta["HX-Trigger"] = _disparadores(
            _toast(
                f"No se pudo eliminar «{nombre}»: tiene registros asociados.",
                "error",
            )
        )
        return respuesta
    for remision in remisiones_afectadas:
        actualizar_totales(remision)
    respuesta = HttpResponse(_stats_oob())
    respuesta["HX-Trigger"] = _disparadores(
        {
            "productoGuardado": {"id": None, "creado": False, "eliminado": True},
            **_toast(f"Producto «{nombre}» eliminado.", "success"),
        }
    )
    return respuesta


# ---------------------------------------------------------------------------
# Importación
# ---------------------------------------------------------------------------


def _modal_importar(request, error: str | None = None, resultado=None):
    return render(
        request,
        "inventario/partials/modal_importar.html",
        {"error": error, "resultado": resultado},
    )


@require_GET
def importar(request):
    return _modal_importar(request)


@require_POST
def importar_reporte_view(request):
    archivo = request.FILES.get("archivo")
    if archivo is None:
        return _modal_importar(request, "Selecciona un archivo .txt o .csv.")
    if archivo.size > 10 * 1024 * 1024:
        return _modal_importar(request, "El archivo supera el límite de 10 MB.")

    try:
        resultado = importar_reporte(archivo, **datos_cliente(request))
    except ErrorImportacion as exc:
        return _modal_importar(request, str(exc))
    except Exception:  # pragma: no cover - defensa ante archivos corruptos
        return _modal_importar(
            request,
            "No se pudo leer el archivo. Verifica que sea el reporte de stock "
            "con columnas Familia|Producto|Variacion.",
        )

    messages.success(
        request,
        f"Importación completada: {resultado.resumen}.",
    )
    for advertencia in resultado.advertencias[:3]:
        messages.warning(request, advertencia)

    if request.headers.get("HX-Request") == "true":
        respuesta = HttpResponse(status=200)
        respuesta["HX-Refresh"] = "true"
        return respuesta
    return redirect(reverse("inventario:index"))


# ---------------------------------------------------------------------------
# Respaldos
# ---------------------------------------------------------------------------


@require_GET
def respaldos(request):
    return render(
        request,
        "inventario/respaldos.html",
        {"modulo": "respaldos", "respaldos": listar_respaldos()},
    )


@require_POST
def respaldo_crear(request):
    try:
        respaldo = crear_respaldo()
    except ErrorRespaldo as exc:
        logger.warning("No se pudo crear el respaldo: %s", exc)
        messages.error(request, str(exc))
    else:
        messages.success(
            request,
            f"Respaldo creado: {respaldo.nombre}.",
        )
    return redirect(reverse("inventario:respaldos"))


@require_GET
def respaldo_descargar(request, nombre: str):
    try:
        ruta = ruta_respaldo(nombre)
    except FileNotFoundError as exc:
        raise Http404("El respaldo no existe.") from exc
    return FileResponse(
        ruta.open("rb"),
        as_attachment=True,
        filename=nombre,
        content_type="application/zip",
    )


@require_POST
def respaldo_eliminar(request, nombre: str):
    try:
        eliminar_respaldo(nombre)
    except FileNotFoundError as exc:
        raise Http404("El respaldo no existe.") from exc
    messages.info(request, f"Respaldo «{nombre}» eliminado.")
    return redirect(reverse("inventario:respaldos"))


# ---------------------------------------------------------------------------
# Remisiones
# ---------------------------------------------------------------------------


def _contexto_remisiones(remision=None, error: str | None = None):
    lineas = []
    if remision is not None:
        lineas = remision.lineas.select_related("producto__familia")
    return {
        "modulo": "remisiones",
        "remision": remision,
        "lineas": lineas,
        "error_remision": error,
        "historial": Remision.objects.filter(estado=Remision.APLICADA)[:8],
        "puede_importar": True,
    }


@require_GET
def remisiones(request):
    pendiente = Remision.objects.filter(estado=Remision.PENDIENTE).first()
    return render(
        request, "inventario/remisiones.html", _contexto_remisiones(pendiente)
    )


@require_POST
def remisiones_previsualizar(request):
    archivo = request.FILES.get("archivo")
    logger.info(
        "Remisión recibida: archivo=%s tamaño=%s tipo=%s",
        getattr(archivo, "name", None),
        getattr(archivo, "size", None),
        getattr(archivo, "content_type", None),
    )
    if archivo is None:
        logger.warning("Remisión sin archivo en la petición.")
        return render(
            request,
            "inventario/remisiones.html",
            _contexto_remisiones(error="Selecciona un archivo .xls o .xlsx."),
        )

    try:
        remision = registrar_previsualizacion(archivo)
    except ErrorRemision as exc:
        logger.warning("Remisión rechazada (%s): %s", archivo.name, exc)
        return render(
            request,
            "inventario/remisiones.html",
            _contexto_remisiones(error=str(exc)),
        )

    messages.info(
        request,
        f"Archivo leído: {remision.total_productos} productos y "
        f"{intcomma(remision.total_unidades)} unidades por descontar.",
    )
    return redirect(reverse("inventario:remisiones"))


@require_POST
def remisiones_aplicar(request, pk: int):
    remision = get_object_or_404(Remision, pk=pk, estado=Remision.PENDIENTE)
    try:
        remision = aplicar_remision(remision, **datos_cliente(request))
    except ErrorRemision as exc:
        messages.error(request, str(exc))
        return redirect(reverse("inventario:remisiones"))

    mensaje = (
        f"Remisión aplicada: {intcomma(remision.total_descontado)} unidades "
        f"descontadas en {remision.total_productos} productos."
    )
    if remision.total_faltante:
        mensaje += (
            f" {intcomma(remision.total_faltante)} unidades no se pudieron "
            "descontar por falta de stock."
        )
    messages.success(request, mensaje)
    return redirect(reverse("inventario:remisiones"))


@require_POST
def remisiones_descartar(request, pk: int):
    remision = get_object_or_404(Remision, pk=pk, estado=Remision.PENDIENTE)
    remision.delete()
    messages.info(request, "Remisión descartada. El stock no cambió.")
    return redirect(reverse("inventario:remisiones"))


@require_GET
def remisiones_detalle(request, pk: int):
    remision = get_object_or_404(
        Remision.objects.prefetch_related("lineas__producto"), pk=pk
    )
    return render(
        request,
        "inventario/partials/modal_remision.html",
        {"remision": remision},
    )
