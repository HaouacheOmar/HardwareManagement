"""Restrictions d'accès pour l'administration Django en production."""

from __future__ import annotations

import ipaddress

from django.conf import settings
from django.http import HttpResponseNotFound


def get_client_ip(request) -> str | None:
    """Retourne l'IP cliente réelle en tenant compte des reverse proxies.

    Derrière IIS + ARR, ``X-Forwarded-For`` contient l'IP client suivie de
    l'IP du proxy. ``REST_FRAMEWORK["NUM_PROXIES"]`` (1 en production) indique
    combien d'entrées de droite sont ajoutées par des proxies de confiance.
    """
    rest_framework = getattr(settings, "REST_FRAMEWORK", {}) or {}
    num_proxies = rest_framework.get("NUM_PROXIES")
    xff = request.headers.get("x-forwarded-for", "")
    if xff and num_proxies:
        addrs = [item.strip() for item in xff.split(",") if item.strip()]
        if addrs:
            index = -min(int(num_proxies), len(addrs))
            return addrs[index]
    return request.META.get("REMOTE_ADDR")


class AdminAccessMiddleware:
    """Limite ``/admin/`` aux réseaux configurés (``ADMIN_ALLOWED_NETWORKS``).

    - ``None`` : aucune restriction (développement et tests).
    - Liste vide : administration fermée (valeur par défaut sûre en production).
    - Liste de réseaux IP/CIDR : seules les IP clientes appartenant à ces
      réseaux peuvent accéder à l'administration.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        path = request.path
        networks = getattr(settings, "ADMIN_ALLOWED_NETWORKS", None)
        if (
            networks is not None
            and (path == "/admin" or path.startswith("/admin/"))
            and not self._is_allowed(request, networks)
        ):
            return HttpResponseNotFound("Not Found")
        return self.get_response(request)

    @staticmethod
    def _is_allowed(request, networks) -> bool:
        client_ip = get_client_ip(request)
        if not client_ip:
            return False
        try:
            address = ipaddress.ip_address(client_ip)
        except ValueError:
            return False
        for network in networks:
            if isinstance(network, (ipaddress.IPv4Network, ipaddress.IPv6Network)):
                allowed = network
            else:
                allowed = ipaddress.ip_network(str(network), strict=False)
            if address in allowed:
                return True
        return False
