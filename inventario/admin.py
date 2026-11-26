from django.contrib import admin

from .models import CambioStock, Familia, Producto, Remision, RemisionLinea
from .red import datos_cliente
from .remisiones import actualizar_totales, eliminar_producto


@admin.register(Familia)
class FamiliaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "slug", "creado_en")
    search_fields = ("nombre",)
    prepopulated_fields = {"slug": ("nombre",)}


@admin.register(Producto)
class ProductoAdmin(admin.ModelAdmin):
    list_display = (
        "nombre",
        "variacion",
        "familia",
        "stock",
        "activo",
        "actualizado_en",
    )
    list_filter = ("activo", "familia")
    search_fields = ("nombre", "variacion", "clave")
    list_select_related = ("familia",)
    readonly_fields = ("clave", "creado_en", "actualizado_en", "visto_en")
    ordering = ("familia__nombre", "nombre")

    def save_model(self, request, obj, form, change):
        # El admin también firma sus cambios de stock.
        obj.save(**datos_cliente(request))

    def delete_model(self, request, obj):
        # Al borrar un producto, las remisiones pendientes recalculan totales.
        eliminar_producto(obj)

    def delete_queryset(self, request, queryset):
        pendientes = list(
            Remision.objects.filter(
                estado=Remision.PENDIENTE, lineas__producto__in=queryset
            ).distinct()
        )
        super().delete_queryset(request, queryset)
        for remision in pendientes:
            actualizar_totales(remision)


@admin.register(CambioStock)
class CambioStockAdmin(admin.ModelAdmin):
    list_display = (
        "creado_en",
        "producto_etiqueta",
        "stock_anterior",
        "stock_nuevo",
        "origen",
        "registrado_por",
        "ip",
    )
    list_filter = ("origen", "creado_en")
    search_fields = ("producto_nombre", "familia_nombre", "variacion", "usuario_nombre")
    date_hierarchy = "creado_en"
    ordering = ("-creado_en",)
    readonly_fields = tuple(campo.name for campo in CambioStock._meta.fields)

    @admin.display(description="producto", ordering="producto_nombre")
    def producto_etiqueta(self, obj):
        return obj.nombre_producto or "—"

    @admin.display(description="usuario", ordering="usuario_nombre")
    def registrado_por(self, obj):
        return obj.usuario_etiqueta

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Solo el superusuario puede borrar historial; el historial sigue
        # siendo de solo lectura para el resto.
        return request.user.is_superuser


class RemisionLineaInline(admin.TabularInline):
    model = RemisionLinea
    extra = 0
    can_delete = False
    readonly_fields = tuple(campo.name for campo in RemisionLinea._meta.fields)

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Remision)
class RemisionAdmin(admin.ModelAdmin):
    list_display = (
        "archivo",
        "referencia",
        "estado",
        "total_productos",
        "total_unidades",
        "total_descontado",
        "total_faltante",
        "creado_en",
        "aplicado_en",
    )
    list_filter = ("estado", "creado_en")
    search_fields = ("archivo", "referencia")
    date_hierarchy = "creado_en"
    ordering = ("-creado_en",)
    readonly_fields = tuple(campo.name for campo in Remision._meta.fields)
    inlines = (RemisionLineaInline,)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        # Borrar una remisión no revierte el stock; solo elimina el registro.
        return request.user.is_superuser
