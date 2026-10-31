from __future__ import annotations

from urllib.parse import quote

from django.contrib.auth.middleware import LoginRequiredMiddleware
from django.http import HttpResponse
from django.shortcuts import resolve_url


class LoginRequeridoMiddleware(LoginRequiredMiddleware):
    """Exige sesión en toda la app, con respuesta especial para HTMX.

    ``/admin/`` mantiene su propio flujo de autenticación y el login/logout
    quedan fuera para evitar bucles de redirección.
    """

    prefijos_libres = ("/admin/", "/login/", "/logout/")

    def process_view(self, request, view_func, view_args, view_kwargs):
        if request.path.startswith(self.prefijos_libres):
            return None
        return super().process_view(request, view_func, view_args, view_kwargs)

    def handle_no_permission(self, request, view_func):
        respuesta = super().handle_no_permission(request, view_func)
        if request.headers.get("HX-Request") != "true":
            return respuesta

        # Con HTMX no conviene incrustar el login dentro de una fila: se pide
        # al navegador que recargue en la pantalla de acceso.
        login_url = resolve_url(self.get_login_url(view_func))
        destino = f"{login_url}?next={quote(request.get_full_path())}"
        respuesta_htmx = HttpResponse(status=401)
        respuesta_htmx["HX-Redirect"] = destino
        return respuesta_htmx
