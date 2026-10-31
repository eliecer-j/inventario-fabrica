from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.utils.text import slugify

from .utils import (
    clave_producto,
    formatear_display,
    limpiar_espacios,
    nombre_variacion,
    normalizar,
)

ORIGEN_EDICION = "edicion"
ORIGEN_PRODUCCION = "produccion"
ORIGEN_SUMA = "suma"
ORIGEN_REMISION = "remision"
ORIGEN_IMPORTACION = "importacion"
ORIGEN_DESHACER = "deshacer"
ORIGENES_CAMBIO = [
    ("", "Sin especificar"),
    (ORIGEN_EDICION, "Edición"),
    (ORIGEN_PRODUCCION, "Producción"),
    (ORIGEN_SUMA, "Suma de stock"),
    (ORIGEN_REMISION, "Remisión"),
    (ORIGEN_IMPORTACION, "Importación"),
    (ORIGEN_DESHACER, "Deshacer"),
]


class Familia(models.Model):
    """Familia o categoría del producto (Cheesecake, Bebidas, etc.)."""

    nombre = models.CharField("familia", max_length=120)
    slug = models.SlugField("slug", max_length=140, unique=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "familia"
        verbose_name_plural = "familias"
        ordering = ["nombre"]

    def __str__(self) -> str:
        return self.nombre

    def save(self, *args, **kwargs):
        self.nombre = formatear_display(self.nombre)
        if not self.slug:
            self.slug = slugify(normalizar(self.nombre))
        super().save(*args, **kwargs)


class Producto(models.Model):
    """Producto identificado por familia + nombre + variación."""

    AGOTADO = "agotado"
    DISPONIBLE = "disponible"

    familia = models.ForeignKey(
        Familia, on_delete=models.PROTECT, related_name="productos"
    )
    nombre = models.CharField("producto", max_length=160)
    variacion = models.CharField("variación", max_length=120, blank=True)
    stock = models.PositiveIntegerField(default=0)
    activo = models.BooleanField(default=True)
    clave = models.CharField(max_length=420, unique=True, editable=False)
    visto_en = models.DateTimeField("visto por última vez", null=True, blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    actualizado_en = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "producto"
        verbose_name_plural = "productos"
        ordering = ["familia__nombre", "nombre", "variacion"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(stock__gte=0), name="producto_stock_positivo"
            ),
        ]

    def __str__(self) -> str:
        if self.variacion:
            return f"{self.nombre} · {self.variacion}"
        return self.nombre

    @property
    def nombre_completo(self) -> str:
        return self.__str__()

    @property
    def estado(self) -> str:
        if self.stock == 0:
            return self.AGOTADO
        return self.DISPONIBLE

    @property
    def estado_etiqueta(self) -> str:
        return {
            self.AGOTADO: "Agotado",
            self.DISPONIBLE: "Disponible",
        }[self.estado]

    def calcular_clave(self) -> str:
        return clave_producto(
            self.familia.nombre if self.familia_id else "",
            self.nombre,
            self.variacion,
        )

    def clean(self):
        self.nombre = limpiar_espacios(self.nombre)
        self.variacion = nombre_variacion(self.variacion)
        if not self.nombre:
            raise ValidationError({"nombre": "El nombre del producto es obligatorio."})
        if not self.familia_id:
            return
        self.clave = self.calcular_clave()
        duplicado = Producto.objects.filter(clave=self.clave).exclude(pk=self.pk)
        if duplicado.exists():
            raise ValidationError(
                {
                    "nombre": (
                        "Ya existe un producto con esa familia, nombre y variación: "
                        f"{duplicado.first()}"
                    )
                }
            )

    def save(self, *args, **kwargs):
        origen_cambio = kwargs.pop("origen_cambio", ORIGEN_EDICION)
        usuario = kwargs.pop("usuario", None)
        ip = kwargs.pop("ip", None)
        agente = kwargs.pop("agente", "")
        self.nombre = limpiar_espacios(self.nombre)
        self.variacion = nombre_variacion(self.variacion)
        if self.familia_id:
            self.clave = self.calcular_clave()

        update_fields = kwargs.get("update_fields")
        registra_stock = self.pk and (
            update_fields is None or "stock" in update_fields
        )
        stock_anterior = (
            type(self).objects.filter(pk=self.pk)
            .values_list("stock", flat=True)
            .first()
            if registra_stock
            else None
        )

        with transaction.atomic():
            super().save(*args, **kwargs)
            if stock_anterior is not None and stock_anterior != self.stock:
                CambioStock.objects.create(
                    producto_id=self.pk,
                    producto_nombre=self.nombre,
                    familia_nombre=self.familia.nombre if self.familia_id else "",
                    variacion=self.variacion,
                    stock_anterior=stock_anterior,
                    stock_nuevo=self.stock,
                    origen=origen_cambio,
                    usuario=usuario,
                    usuario_nombre=(
                        (usuario.get_full_name() or usuario.get_username())
                        if usuario
                        else ""
                    ),
                    ip=ip,
                    agente=agente[:255],
                )


class CambioStock(models.Model):
    """Movimiento de stock con foto del producto en ese momento.

    La foto permite seguir mostrando el historial aunque el producto se
    elimine; en ese caso ``producto`` queda en ``NULL``.
    """

    producto = models.ForeignKey(
        Producto,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cambios_stock",
    )
    producto_nombre = models.CharField("producto", max_length=160, blank=True)
    familia_nombre = models.CharField("familia", max_length=120, blank=True)
    variacion = models.CharField("variación", max_length=120, blank=True)
    origen = models.CharField(
        "origen", max_length=20, choices=ORIGENES_CAMBIO, blank=True, default=""
    )
    usuario = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        verbose_name="usuario",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="cambios_stock",
    )
    usuario_nombre = models.CharField("usuario (nombre)", max_length=150, blank=True)
    ip = models.GenericIPAddressField("IP", null=True, blank=True)
    agente = models.CharField("navegador", max_length=255, blank=True)
    stock_anterior = models.PositiveIntegerField()
    stock_nuevo = models.PositiveIntegerField()
    creado_en = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = "cambio de stock"
        verbose_name_plural = "cambios de stock"
        ordering = ["-creado_en"]

    def __str__(self) -> str:
        return f"{self.producto_nombre or 'Producto'} · {self.stock_anterior} → {self.stock_nuevo}"

    @property
    def delta(self) -> int:
        return self.stock_nuevo - self.stock_anterior

    @property
    def delta_abs(self) -> int:
        return abs(self.delta)

    @property
    def nombre_producto(self) -> str:
        if self.variacion:
            return f"{self.producto_nombre} · {self.variacion}"
        return self.producto_nombre

    @property
    def eliminado(self) -> bool:
        return self.producto_id is None

    @property
    def usuario_etiqueta(self) -> str:
        """Nombre del operario; ``Sistema`` para movimientos automáticos."""
        return self.usuario_nombre or "Sistema"


class Remision(models.Model):
    """Orden de despacho cargada desde Excel.

    Mientras está pendiente se puede revisar y descartar; al aplicarse
    descuenta del stock las unidades sumadas de todas las sucursales.
    """

    PENDIENTE = "pendiente"
    APLICADA = "aplicada"
    ESTADOS = [
        (PENDIENTE, "Pendiente"),
        (APLICADA, "Aplicada"),
    ]

    archivo = models.CharField("archivo", max_length=255)
    referencia = models.CharField("referencia", max_length=80, blank=True)
    hash = models.CharField("hash", max_length=64, unique=True, editable=False)
    estado = models.CharField(
        "estado", max_length=12, choices=ESTADOS, default=PENDIENTE
    )
    total_productos = models.PositiveIntegerField("productos", default=0)
    total_unidades = models.PositiveIntegerField("unidades en remisión", default=0)
    total_descontado = models.PositiveIntegerField("unidades descontadas", default=0)
    total_faltante = models.PositiveIntegerField("unidades faltantes", default=0)
    total_ignorados = models.PositiveIntegerField("productos ignorados", default=0)
    detalle_ignorados = models.TextField("productos ignorados (detalle)", blank=True)
    creado_en = models.DateTimeField(auto_now_add=True)
    aplicado_en = models.DateTimeField("aplicada el", null=True, blank=True)

    class Meta:
        verbose_name = "remisión"
        verbose_name_plural = "remisiones"
        ordering = ["-creado_en"]

    def __str__(self) -> str:
        return f"{self.archivo} · {self.referencia}" if self.referencia else self.archivo

    @property
    def aplicada(self) -> bool:
        return self.estado == self.APLICADA

    @property
    def resumen(self) -> str:
        return (
            f"{self.total_productos} productos · "
            f"{self.total_unidades} unidades · "
            f"{self.total_faltante} sin stock"
        )

    @property
    def ignorados(self) -> list[str]:
        return [linea for linea in self.detalle_ignorados.splitlines() if linea]


class RemisionLinea(models.Model):
    """Producto afectado por una remisión y su resultado sobre el stock."""

    remision = models.ForeignKey(
        Remision, on_delete=models.CASCADE, related_name="lineas"
    )
    producto = models.ForeignKey(
        Producto,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="remisiones",
    )
    producto_nombre = models.CharField("producto", max_length=160, blank=True)
    familia_nombre = models.CharField("familia", max_length=120, blank=True)
    variacion = models.CharField("variación", max_length=120, blank=True)
    unidades = models.PositiveIntegerField(default=0)
    stock_anterior = models.PositiveIntegerField(default=0)
    stock_nuevo = models.PositiveIntegerField(default=0)
    faltante = models.PositiveIntegerField(default=0)

    class Meta:
        verbose_name = "línea de remisión"
        verbose_name_plural = "líneas de remisión"
        ordering = ["-unidades", "producto_nombre", "variacion"]

    def __str__(self) -> str:
        return f"{self.nombre_producto} · {self.unidades}"

    @property
    def nombre_producto(self) -> str:
        if self.variacion:
            return f"{self.producto_nombre} · {self.variacion}"
        return self.producto_nombre

    @property
    def eliminado(self) -> bool:
        return self.producto_id is None
