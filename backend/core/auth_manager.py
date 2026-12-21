"""
Gestor de Autenticación por PIN de 4 dígitos y Tokens HMAC — GeoAuV2
- PIN de acceso por defecto: `7777` (configurable opcionalmente vía `GEOAU_ACCESS_PIN` o `APP_ACCESS_PIN`).
- Comparación en tiempo constante usando SHA-256 + `hmac.compare_digest`.
- Tokens de sesión firmados con HMAC-SHA256 vinculados al PIN configurado (rotar el PIN invalida sesiones previas).
"""
import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any, Dict, Optional


DEFAULT_ACCESS_PIN = "7777"
SESSION_DURATION_REMEMBER_SECONDS = 90 * 24 * 60 * 60  # 90 días
SESSION_DURATION_SHORT_SECONDS = 12 * 60 * 60  # 12 horas


def _b64u_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64u_decode(data: str) -> bytes:
    pad = "=" * (-len(data) % 4)
    return base64.urlsafe_b64decode(data + pad)


def get_configured_pin() -> str:
    """Obtiene el PIN configurado en entorno o usa el predeterminado `7777`."""
    raw = (
        os.getenv("GEOAU_ACCESS_PIN")
        or os.getenv("APP_ACCESS_PIN")
        or DEFAULT_ACCESS_PIN
    ).strip()
    return raw if len(raw) >= 4 else DEFAULT_ACCESS_PIN


def _signing_secret() -> bytes:
    """Deriva la clave HMAC-SHA256 incluyendo el PIN para invalidar tokens al rotarlo."""
    seed = (
        os.getenv("GEOAU_AUTH_SECRET")
        or os.getenv("CRON_SECRET")
        or os.getenv("SUPABASE_KEY")
        or os.getenv("SUPABASE_ANON_KEY")
        or "GeoAuV2_PIN_Session_Key_2026_Protected"
    )
    pin = get_configured_pin()
    material = f"geoauv2-pin-v2:{seed}:{pin}"
    return hashlib.sha256(material.encode("utf-8")).digest()


def verify_pin(submitted_pin: str) -> bool:
    """Verifica el PIN ingresado en tiempo constante comparando digests SHA-256."""
    candidate = (submitted_pin or "").strip()
    if not candidate:
        return False
    expected = get_configured_pin()
    expected_digest = hashlib.sha256(expected.encode("utf-8")).digest()
    candidate_digest = hashlib.sha256(candidate.encode("utf-8")).digest()
    return hmac.compare_digest(expected_digest, candidate_digest)


def create_session_token(ttl_seconds: int = SESSION_DURATION_REMEMBER_SECONDS) -> str:
    """Genera un token HMAC-SHA256 de sesión para acceso por PIN."""
    now = int(time.time())
    safe_ttl = max(60, int(ttl_seconds))
    payload = {
        "sub": "pin_access",
        "mode": "pin",
        "role": "admin",
        "iat": now,
        "exp": now + safe_ttl,
    }
    payload_b64 = _b64u_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    sig = hmac.new(_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
    return f"{payload_b64}.{_b64u_encode(sig)}"


def verify_session_token(token: str) -> Optional[Dict[str, Any]]:
    """Valida firma y vigencia del token HMAC-SHA256."""
    if not token or "." not in token:
        return None
    try:
        payload_b64, sig_b64 = token.split(".", 1)
        expected_sig = hmac.new(_signing_secret(), payload_b64.encode("ascii"), hashlib.sha256).digest()
        provided_sig = _b64u_decode(sig_b64)
        if not hmac.compare_digest(expected_sig, provided_sig):
            return None
        payload = json.loads(_b64u_decode(payload_b64).decode("utf-8"))
        if int(payload.get("exp", 0)) < int(time.time()):
            return None
        if payload.get("mode") != "pin" or payload.get("sub") != "pin_access":
            return None
        return {"username": "Acceso PIN", "role": payload.get("role", "admin"), "mode": "pin"}
    except Exception:
        return None
