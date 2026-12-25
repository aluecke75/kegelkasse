import os
from pathlib import Path


DATABASE_DIR = Path(os.getenv("DATABASE_DIR", "/app/database"))
ACTIVE_DATABASE_FILE = DATABASE_DIR / "active_database.txt"

TEST_DATABASE_PROFILES = {
    "production": {
        "label": "Echte Vereinsdatenbank",
        "description": "Produktive Datenbank. Diese Daten bleiben geschützt.",
        "database": "kegelkasse.db",
        "documents": "/app/uploads/documents",
        "is_test": False,
    },
    "demo": {
        "label": "Demo-Datenbank",
        "description": "Getrennte Testdatenbank für Demo- und Beispieldaten.",
        "database": "kegelkasse_demo.db",
        "documents": "/app/uploads/documents_demo",
        "is_test": True,
    },
    "setup_empty": {
        "label": "Leere Testdatenbank – Setup-Assistent",
        "description": "Leere Datenbank zum Prüfen der Ersteinrichtung.",
        "database": "kegelkasse_setup_test.db",
        "documents": "/app/uploads/documents_setup_test",
        "is_test": True,
    },
    "import_empty": {
        "label": "Leere Testdatenbank – Import-Test",
        "description": "Leere Datenbank zum Prüfen von Vereinsimporten.",
        "database": "kegelkasse_import_test.db",
        "documents": "/app/uploads/documents_import_test",
        "is_test": True,
    },
}


def normalize_database_profile(profile):
    profile = (profile or "production").strip()
    return profile if profile in TEST_DATABASE_PROFILES else "production"


def get_active_database_profile():
    env_profile = os.getenv("KEGELKASSE_DATABASE_PROFILE")
    if env_profile:
        return normalize_database_profile(env_profile)

    try:
        if ACTIVE_DATABASE_FILE.exists():
            return normalize_database_profile(ACTIVE_DATABASE_FILE.read_text(encoding="utf-8").strip())
    except OSError:
        pass
    return "production"


def set_active_database_profile(profile):
    profile = normalize_database_profile(profile)
    DATABASE_DIR.mkdir(parents=True, exist_ok=True)
    ACTIVE_DATABASE_FILE.write_text(profile, encoding="utf-8")
    return profile


def get_database_path(profile=None):
    profile = normalize_database_profile(profile or get_active_database_profile())
    return DATABASE_DIR / TEST_DATABASE_PROFILES[profile]["database"]


def get_document_dir(profile=None):
    profile = normalize_database_profile(profile or get_active_database_profile())
    return Path(TEST_DATABASE_PROFILES[profile]["documents"])


def is_demo_instance():
    """Nur eine Demo darf Daten empfangen (und dabei überschrieben werden). Kennzeichnung bewusst
    nur über den Betrieb (Docker-Umgebung oder Demo-Datenbankprofil), nicht über die Oberfläche."""
    if os.getenv("KEGELKASSE_DEMO_INSTANCE", "").strip().lower() in ("1", "true", "yes", "on"):
        return True
    return get_active_database_profile() == "demo"


class Config:
    # Fehlt SECRET_KEY oder ist es ein Platzhalter: eigener, dauerhaft gespeicherter Zufallsschlüssel
    # im Datenbankordner (siehe services/web_security.py), nie ein bekannter Standardschlüssel.
    from services.web_security import resolve_secret_key as _resolve_secret_key, max_content_length as _max_len
    SECRET_KEY = _resolve_secret_key(DATABASE_DIR)

    # Sitzungs-Cookie: nicht per Skript lesbar, nicht bei Anfragen von fremden Seiten mitgeschickt.
    # Die Demo hat einen eigenen Cookie-Namen, sonst überschreiben sich Demo- und Produktiv-Anmeldung
    # auf demselben Hostnamen (Cookies sind nicht nach Port getrennt).
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_NAME = "kegelkasse_demo_session" if is_demo_instance() else "session"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"

    # Größte erlaubte Anfrage (Uploads), per KEGELKASSE_MAX_UPLOAD_MB änderbar.
    MAX_CONTENT_LENGTH = _max_len()
    del _resolve_secret_key, _max_len

    # Standardmäßig aus, damit ein Zugriff per reinem HTTP (z.B. direkt per
    # http://<nas-ip>:8091 im lokalen Netz, ohne Reverse-Proxy) nicht
    # plötzlich am Login scheitert. Bewusst per Umgebungsvariable aktivierbar,
    # wenn WIRKLICH jeder Zugriff (auch im LAN) über HTTPS läuft - sonst
    # weigert sich der Browser, das Session-Cookie über HTTP zu senden.
    SESSION_COOKIE_SECURE = os.getenv("SESSION_COOKIE_SECURE", "false").strip().lower() in ("1", "true", "yes", "on")
    REMEMBER_COOKIE_SECURE = SESSION_COOKIE_SECURE

    SQLALCHEMY_DATABASE_URI = f"sqlite:///{get_database_path()}"
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "admin")
    ADMIN_PASSWORD = os.getenv("ADMIN_PASSWORD", "admin")
