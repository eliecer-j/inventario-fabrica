from __future__ import annotations

import os

from django import template
from django.contrib.staticfiles import finders
from django.templatetags.static import static

register = template.Library()


@register.simple_tag
def static_v(path: str) -> str:
    """URL del estático con la fecha de modificación como versión.

    Evita que el navegador siga usando un ``app.js`` o ``app.css`` viejo
    después de actualizar la aplicación.
    """
    url = static(path)
    ruta = finders.find(path)
    if not ruta:
        return url
    try:
        version = int(os.path.getmtime(ruta))
    except OSError:
        return url
    return f"{url}?v={version}"
