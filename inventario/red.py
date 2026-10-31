"""Datos del cliente que firman cada cambio de stock."""

from __future__ import annotations

import ipaddress

from django.conf import settings


def _ip_valida(valor: str | None) -> str | None:
    """Normaliza una IP y descarta valores manipulados o inválidos."""
    if not valor:
        return None
    try:
        return str(ipaddress.ip_address(valor.strip()))
    except ValueError:
        return None


def datos_cliente(request) -> dict:
    """Devuelve usuario, IP y navegador de la petición actual.

    ``X-Forwarded-For`` solo se usa cuando la instalación está detrás de un
    proxy de confianza (``CONFIAR_EN_X_FORWARDED_FOR``); de lo contrario
    cualquiera podría falsificar su IP con ese encabezado.
    """
    ip = _ip_valida(request.META.get("REMOTE_ADDR"))
    if getattr(settings, "CONFIAR_EN_X_FORWARDED_FOR", False):
        reenviadas = request.META.get("HTTP_X_FORWARDED_FOR", "")
        if reenviadas:
            ip = _ip_valida(reenviadas.split(",")[0]) or ip

    usuario = getattr(request, "user", None)
    if usuario is not None and not usuario.is_authenticated:
        usuario = None

    agente = (request.META.get("HTTP_USER_AGENT") or "").strip()[:255]
    return {"usuario": usuario, "ip": ip, "agente": agente}
