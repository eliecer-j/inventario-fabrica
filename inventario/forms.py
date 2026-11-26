from django import forms
from django.utils.text import slugify

from .models import Familia, Producto
from .utils import (
    clave_producto,
    formatear_display,
    limpiar_espacios,
    nombre_variacion,
    normalizar,
)

ESTILO_CONTROL = (
    "w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm "
    "text-slate-900 shadow-sm outline-none transition placeholder:text-slate-400 "
    "focus:border-blue-500 focus:ring-4 focus:ring-blue-100"
)

ESTILO_CONTROL_BLOQUEADO = (
    "w-full cursor-not-allowed rounded-xl border border-slate-200 bg-slate-100 "
    "px-3.5 py-2.5 text-sm text-slate-500 shadow-sm outline-none"
)


class ProductoForm(forms.ModelForm):
    familia_nombre = forms.CharField(
        label="Familia",
        max_length=120,
        widget=forms.TextInput(
            attrs={
                "class": ESTILO_CONTROL,
                "list": "catalogo-familias",
                "placeholder": "Ej. Cheesecake",
                "autocomplete": "off",
            }
        ),
        help_text="Puedes elegir una existente o escribir una nueva.",
    )

    class Meta:
        model = Producto
        fields = ["nombre", "variacion", "stock"]
        widgets = {
            "nombre": forms.TextInput(
                attrs={
                    "class": ESTILO_CONTROL,
                    "placeholder": "Ej. Cheesecake tradicional",
                    "autocomplete": "off",
                }
            ),
            "variacion": forms.TextInput(
                attrs={
                    "class": ESTILO_CONTROL,
                    "placeholder": "Ej. Mediano, PX, Fresa (opcional)",
                    "autocomplete": "off",
                }
            ),
            "stock": forms.NumberInput(
                attrs={"class": ESTILO_CONTROL, "min": 0, "inputmode": "numeric"}
            ),
        }
        labels = {
            "nombre": "Producto",
            "variacion": "Variación",
            "stock": "Stock inicial",
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["stock"].initial = 0
        if self.instance.pk:
            self.fields["familia_nombre"].initial = self.instance.familia.nombre
            # Al editar, la identidad del producto no se toca: solo el stock.
            for campo in ("familia_nombre", "nombre", "variacion"):
                self.fields[campo].disabled = True
                self.fields[campo].widget.attrs["class"] = ESTILO_CONTROL_BLOQUEADO

    def clean_familia_nombre(self):
        nombre = formatear_display(self.cleaned_data["familia_nombre"])
        if not nombre:
            raise forms.ValidationError("Indica la familia del producto.")
        if not slugify(normalizar(nombre)):
            raise forms.ValidationError("La familia debe contener letras o números.")
        return nombre

    def clean_nombre(self):
        nombre = formatear_display(self.cleaned_data["nombre"])
        if not nombre:
            raise forms.ValidationError("Indica el nombre del producto.")
        return nombre

    def clean_variacion(self):
        return formatear_display(nombre_variacion(self.cleaned_data.get("variacion")))

    def clean(self):
        cleaned = super().clean()
        familia_nombre = cleaned.get("familia_nombre")
        nombre = cleaned.get("nombre")
        variacion = cleaned.get("variacion", "")
        if not familia_nombre or not nombre:
            return cleaned

        slug = slugify(normalizar(familia_nombre))
        familia = Familia.objects.filter(slug=slug).first()
        if familia is None:
            familia = Familia(nombre=familia_nombre, slug=slug)

        clave = clave_producto(familia.nombre, nombre, variacion)
        duplicados = Producto.objects.filter(clave=clave)
        if self.instance.pk:
            duplicados = duplicados.exclude(pk=self.instance.pk)
        existente = duplicados.first()
        if existente:
            raise forms.ValidationError(
                "Ya existe un producto con esa familia, producto y variación "
                f"(stock actual: {existente.stock}). Ajusta su stock desde la tabla."
            )

        self._familia = familia
        self.instance.clave = clave
        return cleaned

    def save(self, commit=True, **datos):
        producto = super().save(commit=False)
        familia = getattr(self, "_familia", None)
        if familia is not None:
            if familia.pk is None:
                familia.save()
            producto.familia = familia
        producto.nombre = limpiar_espacios(producto.nombre)
        producto.variacion = nombre_variacion(producto.variacion)
        producto.clave = clave_producto(
            producto.familia.nombre, producto.nombre, producto.variacion
        )
        if commit:
            producto.save(**datos)
            self.save_m2m()
        return producto
