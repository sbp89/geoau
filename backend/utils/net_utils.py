"""
Utilidades de red IPv4-first para consultas geoespaciales externas — GeoAu.
Evita timeouts cuando un host expone registros AAAA con tráfico IPv6 sin ruta.
"""
import os
import socket
import threading
from typing import Any, List

import httpx

_DNS_PATCH_LOCK = threading.Lock()


def install_ipv4_first_dns() -> None:
    """
    Envuelve socket.getaddrinfo de forma idempotente para priorizar IPv4 (AF_INET)
    cuando family es AF_UNSPEC/0, sin descartar hosts exclusivamente IPv6.
    Controlable mediante GEOAU_IPV4_FIRST (default "1"; desactivable con "0").
    """
    enabled = os.getenv("GEOAU_IPV4_FIRST", "1").strip().lower() not in ("0", "false", "no", "off")
    if not enabled:
        return

    with _DNS_PATCH_LOCK:
        orig_getaddrinfo = socket.getaddrinfo
        if getattr(orig_getaddrinfo, "__geoau_ipv4_first__", False):
            return

        def _ipv4_first_getaddrinfo(
            host: Any,
            port: Any,
            family: int = 0,
            type: int = 0,
            proto: int = 0,
            flags: int = 0,
        ) -> List[Any]:
            results = orig_getaddrinfo(host, port, family, type, proto, flags)
            if family in (0, socket.AF_UNSPEC) and results:
                ipv4 = [entry for entry in results if entry[0] == socket.AF_INET]
                others = [entry for entry in results if entry[0] != socket.AF_INET]
                if ipv4 and others:
                    return ipv4 + others
            return results

        setattr(_ipv4_first_getaddrinfo, "__geoau_ipv4_first__", True)
        setattr(_ipv4_first_getaddrinfo, "__wrapped__", orig_getaddrinfo)
        socket.getaddrinfo = _ipv4_first_getaddrinfo  # type: ignore[assignment]


def make_ipv4_httpx_client(timeout_sec: float, verify: bool = False) -> httpx.Client:
    """
    Construye un cliente httpx enlazado a IPv4 (0.0.0.0) con redirecciones y gzip automático.
    """
    return httpx.Client(
        transport=httpx.HTTPTransport(local_address="0.0.0.0", verify=verify),
        timeout=httpx.Timeout(timeout_sec, connect=min(timeout_sec, 5.0)),
        follow_redirects=True,
    )
