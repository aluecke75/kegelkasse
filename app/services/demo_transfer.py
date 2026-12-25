"""Daten der echten Kegelkasse an eine Demo-Installation übertragen.

Die sendende Seite baut ein Paket aus einer bereinigten Kopie (ohne Zugangsdaten und ohne ihre
eigenen Betriebseinstellungen) und lädt es per HTTP(S) hoch. Die empfangende Seite nimmt es nur
an, wenn sie eine Demo-Instanz ist und der Schlüssel stimmt. Sie behält ihre eigenen
Einstellungen (Logo-Anzeige, Mail, Datensicherung) und sichert vorher ihren Stand.
"""
import hashlib
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import socket
import sqlite3
import tempfile
import threading
import zipfile
from datetime import datetime
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

from extensions import APP_VERSION
from config import get_database_path, get_document_dir, is_demo_instance
from models import db
from services.audit import audit_log
from services.db_sanitize import sanitize_database_copy, snapshot_without_credentials, table_names
from services.settings import set_setting_value, setting_value

PACKAGE_TYPE = "demo_data"
PACKAGE_FORMAT = 1
KEY_HEADER = "X-Demo-Key"
KEY_PATTERN = re.compile(r"[A-Za-z0-9_-]{20,100}")
DEFAULT_DEMO_URL = "http://kegelkasse-demo:5000"
MAX_PACKAGE_BYTES = 1024 ** 3
MAX_UNPACKED_BYTES = 2 * 1024 ** 3
REQUIRED_TABLES = ("users", "members", "app_settings")
# Betriebseinstellungen: jede Installation hat ihre eigenen, sie werden nicht übertragen.
LOCAL_PREFIXES = (
    "mail_", "smtp_", "backup_", "dropbox_", "onedrive_", "google_", "paypal_", "update_check_",
    "demo_transfer_", "demo_receive_", "demo_data_",
)
LOCAL_KEYS = ("logo_display_mode",)
LOCAL_TABLES = ("developerkit_backup_settings",)
COUNTED = (("Mitglieder", "members"), ("Benutzer", "users"), ("Kegelabende", "bowling_events"),
           ("Kassenbuch-Einträge", "cashbook_entries"), ("Dokumente", "documents"))

_receive_lock = threading.Lock()


class TransferError(Exception):
    """Die Meldung ist für den Benutzer bestimmt."""


def is_local_setting(key):
    return key in LOCAL_KEYS or key.startswith(LOCAL_PREFIXES)


def _version_tuple(version):
    return tuple(int(part) for part in re.findall(r"\d+", str(version or "")))


def _counts(db_path):
    con = sqlite3.connect(str(db_path))
    try:
        present = table_names(con)
        return {label: con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for label, table in COUNTED if table in present}
    finally:
        con.close()


# --- Sendende Seite -------------------------------------------------------------------------

def strip_local_settings(db_path):
    con = sqlite3.connect(str(db_path))
    try:
        con.execute("PRAGMA secure_delete = ON")
        present = table_names(con)
        for (key,) in con.execute("SELECT key FROM app_settings").fetchall():
            if is_local_setting(key):
                con.execute("DELETE FROM app_settings WHERE key = ?", (key,))
        for table in LOCAL_TABLES:
            if table in present:
                con.execute(f"DELETE FROM {table}")
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()


def build_package(target, include_documents):
    """Paket an den Pfad target schreiben; liefert die Anzahlen."""
    target = Path(target)
    with tempfile.TemporaryDirectory() as work:
        copy = Path(work) / "kegelkasse.db"
        snapshot_without_credentials(get_database_path(), copy)
        strip_local_settings(copy)
        info = {
            "type": PACKAGE_TYPE, "format": PACKAGE_FORMAT, "app_version": APP_VERSION,
            "created_at": datetime.now().isoformat(timespec="seconds"),
            "include_documents": bool(include_documents),
        }
        documents = get_document_dir()
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("demo_info.json", json.dumps(info))
            archive.write(copy, arcname="kegelkasse.db")
            if include_documents and documents.exists():
                for path in documents.rglob("*"):
                    if path.is_file():
                        archive.write(path, arcname=f"documents/{path.relative_to(documents).as_posix()}")
        return _counts(copy)


def check_demo_url(url):
    """Adresse der Demo prüfen. Unverschlüsselt (http) nur im eigenen Netz."""
    try:
        parts = urlsplit((url or "").strip())
        port = parts.port
    except ValueError as exc:
        raise TransferError("Die Adresse der Demo ist ungültig.") from exc
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise TransferError(f"Bitte eine Adresse wie {DEFAULT_DEMO_URL} eintragen.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise TransferError("Die Adresse darf keine Zugangsdaten oder Zusätze mit ? oder # enthalten.")
    if parts.scheme == "http":
        try:
            found = socket.getaddrinfo(parts.hostname, port or 80, proto=socket.IPPROTO_TCP)
        except (OSError, UnicodeError) as exc:
            raise TransferError(f"Die Adresse \"{parts.hostname}\" wurde nicht gefunden.") from exc
        if any(ipaddress.ip_address(item[4][0].split("%")[0]).is_global for item in found):
            raise TransferError("Über das Internet bitte nur mit https. http ist nur im eigenen Netz erlaubt.")
    return parts


def _call(parts, method, path, key, body=None, length=0, timeout=30):
    # http.client folgt keinen Weiterleitungen: der Schlüssel geht nur an die eingetragene Adresse.
    connection_class = http.client.HTTPSConnection if parts.scheme == "https" else http.client.HTTPConnection
    connection = connection_class(parts.hostname, parts.port, timeout=timeout)
    headers = {KEY_HEADER: key, "Accept": "application/json"}
    if body is not None:
        headers.update({"Content-Type": "application/zip", "Content-Length": str(length)})
    try:
        connection.request(method, parts.path.rstrip("/") + path, body=body, headers=headers)
        response = connection.getresponse()
        status, raw = response.status, response.read(65536)
    except (OSError, http.client.HTTPException) as exc:
        raise TransferError(f"Keine Verbindung zur Demo ({exc.__class__.__name__}). Stimmt die Adresse und läuft die Demo?") from exc
    finally:
        connection.close()
    try:
        answer = json.loads(raw)
    except ValueError:
        answer = {}
    if status != 200 or not isinstance(answer, dict) or not answer.get("ok"):
        message = answer.get("message") if isinstance(answer, dict) else None
        raise TransferError(message or f"Die Gegenstelle antwortet nicht wie eine Kegelkasse-Demo (Status {status}). Läuft dort mindestens dieselbe Version?")
    return answer


def _check_key(key):
    if not KEY_PATTERN.fullmatch(key or ""):
        raise TransferError("Bitte den Schlüssel aus der Demo vollständig eintragen.")


def ping_demo(url, key):
    _check_key(key)
    answer = _call(check_demo_url(url), "GET", "/demo-transfer/ping", key)
    if _version_tuple(answer.get("version")) < _version_tuple(APP_VERSION):
        raise TransferError(f"Die Demo ist älter (v{answer.get('version')}) als diese Kegelkasse (v{APP_VERSION}). Bitte zuerst die Demo aktualisieren.")
    return answer


def send_to_demo(url, key, include_documents):
    """Erst Verbindung, Schlüssel und Version prüfen, dann übertragen. Liefert die Antwort der Demo."""
    ping_demo(url, key)
    parts = check_demo_url(url)
    with tempfile.TemporaryDirectory() as work:
        package = Path(work) / "demo.zip"
        build_package(package, include_documents)
        with package.open("rb") as body:
            return _call(parts, "POST", "/demo-transfer/receive", key, body=body,
                         length=package.stat().st_size, timeout=600)


# --- Empfangende Seite ----------------------------------------------------------------------

def _key_hash(key):
    return hashlib.sha256((key or "").encode("utf-8")).hexdigest()


def enable_receiving():
    """Empfang einschalten; liefert den neuen Schlüssel. Gespeichert wird nur seine Prüfsumme."""
    key = secrets.token_urlsafe(32)
    set_setting_value("demo_receive_key_hash", _key_hash(key))
    return key


def disable_receiving():
    set_setting_value("demo_receive_key_hash", "")


def receiving_enabled():
    return bool(setting_value("demo_receive_key_hash", ""))


def key_matches(key):
    stored = setting_value("demo_receive_key_hash", "")
    return bool(stored) and hmac.compare_digest(stored, _key_hash(key))


def _read_package(archive, work):
    """Paket prüfen und die Datenbank nach work entpacken; liefert (Info, Pfad)."""
    names = set(archive.namelist())
    if "demo_info.json" not in names or "kegelkasse.db" not in names:
        raise TransferError("Das ist kein Datenpaket für die Demo.")
    if sum(item.file_size for item in archive.infolist()) > MAX_UNPACKED_BYTES:
        raise TransferError("Das Datenpaket ist zu groß.")
    try:
        info = json.loads(archive.read("demo_info.json"))
        kind, version = info["type"], info["app_version"]
        package_format = int(info["format"])
    except (ValueError, KeyError, TypeError) as exc:
        raise TransferError("Das Datenpaket ist beschädigt.") from exc
    if kind != PACKAGE_TYPE or package_format != PACKAGE_FORMAT:
        raise TransferError("Dieses Paketformat kennt diese Version nicht.")
    if _version_tuple(version) > _version_tuple(APP_VERSION):
        raise TransferError(f"Die Demo ist älter (v{APP_VERSION}) als die sendende Kegelkasse (v{version}). Bitte zuerst die Demo aktualisieren.")

    database = work / "neu.db"
    with archive.open("kegelkasse.db") as source, database.open("wb") as target:
        shutil.copyfileobj(source, target)
    try:
        con = sqlite3.connect(str(database))
        try:
            healthy = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            complete = set(REQUIRED_TABLES) <= table_names(con)
            has_users = complete and con.execute("SELECT COUNT(*) FROM users").fetchone()[0] > 0
        finally:
            con.close()
    except sqlite3.DatabaseError as exc:
        raise TransferError("Die Datenbank im Paket ist nicht lesbar.") from exc
    if not (healthy and complete and has_users):
        raise TransferError("Die Datenbank im Paket ist unvollständig oder beschädigt.")
    return info, database


def _extract_documents(archive, folder):
    folder.mkdir(parents=True)
    for item in archive.infolist():
        if item.is_dir() or not item.filename.startswith("documents/"):
            continue
        relative = PurePosixPath(item.filename[len("documents/"):])
        if relative.is_absolute() or not relative.parts or ".." in relative.parts:
            raise TransferError("Das Datenpaket enthält einen ungültigen Dateinamen.")
        target = folder.joinpath(*relative.parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        with archive.open(item) as source, target.open("wb") as handle:
            shutil.copyfileobj(source, handle)


def keep_own_settings(new_db, own_db):
    """Betriebseinstellungen der empfangenden Installation in die neue Datenbank übernehmen."""
    con = sqlite3.connect(str(new_db))
    try:
        con.execute("ATTACH DATABASE ? AS own", (str(own_db),))
        own_tables = {row[0]: row[1] for row in con.execute("SELECT name, sql FROM own.sqlite_master WHERE type='table'")}
        new_tables = {row[0] for row in con.execute("SELECT name FROM main.sqlite_master WHERE type='table'")}

        def columns(schema, table):
            return [row[1] for row in con.execute(f"PRAGMA {schema}.table_info({table})") if row[1] != "id"]

        for table in LOCAL_TABLES:
            if table in new_tables:
                con.execute(f"DELETE FROM main.{table}")
            elif table in own_tables:
                con.execute(own_tables[table])
            if table in own_tables:
                shared = ", ".join(c for c in columns("own", table) if c in columns("main", table))
                con.execute(f"INSERT INTO main.{table} ({shared}) SELECT {shared} FROM own.{table}")

        for (key,) in con.execute("SELECT key FROM main.app_settings").fetchall():
            if is_local_setting(key):
                con.execute("DELETE FROM main.app_settings WHERE key = ?", (key,))
        if "app_settings" in own_tables:
            shared = [c for c in columns("own", "app_settings") if c in columns("main", "app_settings")]
            names = ", ".join(shared)
            for row in con.execute(f"SELECT {names} FROM own.app_settings").fetchall():
                if is_local_setting(row[shared.index("key")]):
                    con.execute(f"INSERT INTO main.app_settings ({names}) VALUES ({', '.join('?' * len(shared))})", row)
        con.commit()
        con.execute("DETACH DATABASE own")
    finally:
        con.close()


def _prune_safety_backups():
    """Alte Vorab-Sicherungen der Demo (mit dem früheren Datenstand, ggf. mit echten Dokumenten) auf
    die Anzahl begrenzen, die DeveloperKit für Vorab-Sicherungen vorsieht. Ein Fehler hier darf eine
    gelungene Übernahme nicht rückgängig machen."""
    try:
        from developerkit.backup.service import cleanup_old_pre_restore_backups

        cleanup_old_pre_restore_backups()
    except Exception:
        pass


def _missing_documents(db_path, folder):
    con = sqlite3.connect(str(db_path))
    try:
        if "documents" not in table_names(con):
            return 0
        return sum(1 for (name,) in con.execute("SELECT stored_filename FROM documents") if not (folder / name).is_file())
    finally:
        con.close()


def apply_package(package_path):
    """Datenpaket in diese Demo-Instanz übernehmen. Schlägt etwas fehl, bleibt der alte Stand."""
    if not is_demo_instance():
        raise TransferError("Diese Installation ist keine Demo und nimmt keine Daten an.")
    if not _receive_lock.acquire(blocking=False):
        raise TransferError("Es läuft bereits eine Übernahme.")
    try:
        return _apply_locked(Path(package_path))
    finally:
        _receive_lock.release()


def _apply_locked(package_path):
    from app import prepare_database
    from developerkit.backup.service import create_database_backup

    database = Path(get_database_path())
    documents = Path(get_document_dir())
    staged = documents.parent / f".{documents.name}.neu"
    previous = documents.parent / f".{documents.name}.alt"
    try:
        archive = zipfile.ZipFile(package_path)
    except zipfile.BadZipFile as exc:
        raise TransferError("Das Datenpaket ist beschädigt.") from exc

    # Im selben Ordner wie die Datenbank, damit das Austauschen in einem Schritt geschieht.
    with archive, tempfile.TemporaryDirectory(dir=database.parent) as folder:
        work = Path(folder)
        info, new_db = _read_package(archive, work)
        sanitize_database_copy(new_db)  # auch dann, wenn die Gegenseite es versäumt hätte
        own = work / "bisher.db"
        source, target = sqlite3.connect(str(database)), sqlite3.connect(str(own))
        try:
            source.backup(target)
        finally:
            target.close()
            source.close()
        keep_own_settings(new_db, own)
        with_documents = bool(info.get("include_documents"))
        shutil.rmtree(staged, ignore_errors=True)
        if with_documents:
            _extract_documents(archive, staged)

        safety = create_database_backup(kind="pre_restore")
        documents_swapped = False
        db.session.remove()
        db.engine.dispose()
        os.chmod(new_db, database.stat().st_mode & 0o777)
        os.replace(new_db, database)
        try:
            if with_documents:
                shutil.rmtree(previous, ignore_errors=True)
                if documents.exists():
                    documents.rename(previous)
                staged.rename(documents)
                documents_swapped = True
            db.engine.dispose()
            prepare_database()
            set_setting_value("demo_data_stamp", secrets.token_hex(8))  # meldet alle Sitzungen ab
            set_setting_value("demo_data_received_at", datetime.now().isoformat(timespec="seconds"))
            counts = _counts(database)
            missing = _missing_documents(database, documents)
            audit_log(
                "Vereins-Import", "demo_data_received", "Daten aus der echten Kegelkasse übernommen",
                details=f"Gesendet von v{info['app_version']} am {info.get('created_at')}; Sicherung vorher: {safety.name}",
                object_type="ClubImport",
            )
            db.session.commit()
        except Exception:
            db.session.remove()
            db.engine.dispose()
            os.replace(own, database)
            if documents_swapped:
                shutil.rmtree(documents, ignore_errors=True)
            if previous.exists() and not documents.exists():
                previous.rename(documents)
            raise
        finally:
            shutil.rmtree(staged, ignore_errors=True)
        shutil.rmtree(previous, ignore_errors=True)
        _prune_safety_backups()
    return {"counts": counts, "with_documents": with_documents, "missing_documents": missing, "backup": safety.name}
