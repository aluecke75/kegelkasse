"""Sicherheits-Grundeinstellungen für alle Anfragen (Prüfbericht 2026-12-21, Schritt 3).

- Geheimschlüssel: fehlt SECRET_KEY oder ist es ein Platzhalter, wird ein zufälliger Schlüssel
  erzeugt und im Datenbankordner dauerhaft abgelegt (statt still mit "dev-secret-change-me").
- Sitzungs-Cookie: SameSite=Lax, HttpOnly, eigener Name in der Demo (Demo und Produktion auf
  demselben Hostnamen überschreiben sich sonst gegenseitig die Anmeldung).
- Schutz vor untergeschobenen Formularen (CSRF): Jede ändernde Anfrage (POST usw.) aus einem
  Browser muss von der eigenen Seite kommen (Origin- bzw. Referer-Kopfzeile). Anfragen ohne
  beide Kopfzeilen kommen nicht aus einem Browser-Formular einer fremden Seite und bleiben
  erlaubt (z. B. die Demo-Übertragung mit Schlüssel, Werkzeuge wie curl).
- Sicherheits-Kopfzeilen für jede Antwort, "no-store" für Seiten angemeldeter Benutzer (die
  Zurück-Taste nach dem Abmelden zeigt dann keine Finanzdaten mehr).
- Obergrenze für die Größe einer Anfrage (Uploads).
"""
import os
import secrets
import sys
from pathlib import Path
from urllib.parse import urlsplit

from flask import request

SECRET_KEY_FILENAME = "secret_key.txt"
MIN_SECRET_KEY_LENGTH = 16
_PLACEHOLDER_KEYS = {"", "dev-secret-change-me", "change-me", "change-me-demo", "changeme", "secret"}

# Größte erlaubte Anfrage. Ein Vereins-Export mit allen Dokumenten kann einige zehn MB groß sein.
DEFAULT_MAX_UPLOAD_MB = 200

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def is_placeholder_secret(value):
    value = (value or "").strip()
    return value.lower() in _PLACEHOLDER_KEYS or value.lower().startswith("change-me") or len(value) < MIN_SECRET_KEY_LENGTH


def resolve_secret_key(database_dir):
    """SECRET_KEY aus der Umgebung, sonst ein dauerhaft gespeicherter Zufallsschlüssel.

    Der gespeicherte Schlüssel liegt im Datenbankordner (bleibt bei Updates erhalten, jede
    Instanz - auch die Demo - hat ihren eigenen). Ein Platzhalter aus .env.example gilt als
    nicht gesetzt."""
    env_value = os.getenv("SECRET_KEY", "")
    if not is_placeholder_secret(env_value):
        return env_value.strip()

    key_file = Path(database_dir) / SECRET_KEY_FILENAME
    try:
        stored = key_file.read_text(encoding="utf-8").strip()
        if not is_placeholder_secret(stored):
            return stored
    except OSError:
        pass

    new_key = secrets.token_hex(32)
    try:
        key_file.parent.mkdir(parents=True, exist_ok=True)
        key_file.write_text(new_key, encoding="utf-8")
        os.chmod(key_file, 0o600)
        print(
            f"[Sicherheit] SECRET_KEY fehlt oder ist ein Platzhalter - eigener Schlüssel erzeugt und in "
            f"{key_file} gespeichert.",
            file=sys.stderr,
        )
    except OSError as exc:
        # Ohne beschreibbaren Ordner gilt der Schlüssel nur bis zum nächsten Neustart (alle müssen
        # sich dann neu anmelden) - immer noch besser als ein bekannter Standardschlüssel.
        print(f"[Sicherheit] SECRET_KEY fehlt, Schlüssel konnte nicht gespeichert werden: {exc}", file=sys.stderr)
    return new_key


def max_content_length():
    raw = os.getenv("KEGELKASSE_MAX_UPLOAD_MB", "").strip()
    try:
        megabytes = int(raw) if raw else DEFAULT_MAX_UPLOAD_MB
    except ValueError:
        megabytes = DEFAULT_MAX_UPLOAD_MB
    return max(1, megabytes) * 1024 * 1024


def _normalized_netloc(value):
    """host[:port] in Kleinschreibung, Standard-Ports (80/443) weggelassen."""
    value = (value or "").strip().lower()
    if not value:
        return ""
    for default_port in (":80", ":443"):
        if value.endswith(default_port):
            return value[: -len(default_port)]
    return value


def allowed_origin_hosts():
    """Eigene Adressen: Host der Anfrage plus die festen öffentlichen Adressen (falls der Reverse
    Proxy den Host-Kopf umschreibt)."""
    hosts = {_normalized_netloc(request.host)}
    for name in ("PUBLIC_BASE_URL", "PUBLIC_BASE_URL_DEMO"):
        base = os.getenv(name, "").strip()
        if base:
            hosts.add(_normalized_netloc(urlsplit(base).netloc))
    hosts.discard("")
    return hosts


def cross_site_request_reason():
    """None, wenn die Anfrage in Ordnung ist, sonst ein kurzer Grund (für das Protokoll)."""
    if request.method in _SAFE_METHODS:
        return None
    origin = request.headers.get("Origin")
    referer = request.headers.get("Referer")
    if origin is None and not referer:
        return None
    if origin is not None:
        if origin.strip().lower() == "null":
            return "Origin null"
        source = _normalized_netloc(urlsplit(origin).netloc)
    else:
        source = _normalized_netloc(urlsplit(referer).netloc)
    if source and source in allowed_origin_hosts():
        return None
    return f"fremde Herkunft {source or '?'} (erwartet {', '.join(sorted(allowed_origin_hosts()))})"


def apply_security_headers(response, user_is_authenticated):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Content-Security-Policy", "frame-ancestors 'self'")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if user_is_authenticated and not request.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store"
        response.headers.pop("Expires", None)
    return response
