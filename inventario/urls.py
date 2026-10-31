from django.urls import path

from . import views

app_name = "inventario"

urlpatterns = [
    path("", views.index, name="index"),
    path("movimientos/", views.movimientos, name="movimientos"),
    path("movimientos/exportar/", views.exportar_dia, name="exportar_dia"),
    path("respaldos/", views.respaldos, name="respaldos"),
    path("respaldos/crear/", views.respaldo_crear, name="respaldo_crear"),
    path(
        "respaldos/<str:nombre>/descargar/",
        views.respaldo_descargar,
        name="respaldo_descargar",
    ),
    path(
        "respaldos/<str:nombre>/eliminar/",
        views.respaldo_eliminar,
        name="respaldo_eliminar",
    ),
    path("exportar/stock/", views.exportar_stock, name="exportar_stock"),
    path("importar/", views.importar, name="importar"),
    path("importar/ejecutar/", views.importar_reporte_view, name="importar_ejecutar"),
    path("remisiones/", views.remisiones, name="remisiones"),
    path(
        "remisiones/previsualizar/",
        views.remisiones_previsualizar,
        name="remisiones_previsualizar",
    ),
    path(
        "remisiones/<int:pk>/aplicar/",
        views.remisiones_aplicar,
        name="remisiones_aplicar",
    ),
    path(
        "remisiones/<int:pk>/descartar/",
        views.remisiones_descartar,
        name="remisiones_descartar",
    ),
    path(
        "remisiones/<int:pk>/detalle/",
        views.remisiones_detalle,
        name="remisiones_detalle",
    ),
    path("productos/nuevo/", views.producto_nuevo, name="producto_nuevo"),
    path("productos/crear/", views.producto_crear, name="producto_crear"),
    path("productos/<int:pk>/editar/", views.producto_editar, name="producto_editar"),
    path(
        "productos/<int:pk>/actualizar/",
        views.producto_actualizar,
        name="producto_actualizar",
    ),
    path("productos/<int:pk>/eliminar/", views.producto_eliminar, name="producto_eliminar"),
    path("productos/<int:pk>/stock/", views.actualizar_stock, name="actualizar_stock"),
    path("productos/<int:pk>/agregar/", views.agregar_stock, name="agregar_stock"),
    path(
        "productos/<int:pk>/deshacer/",
        views.deshacer_stock,
        name="deshacer_stock",
    ),
]
