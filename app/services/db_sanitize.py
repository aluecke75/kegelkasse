"""Zugangsdaten aus einer KOPIE der Datenbank entfernen, bevor sie die Installation verlässt
(Vereins-Export, Übertragung an die Demo). Nie auf die laufende Datenbank anwenden."""
import sqlite3

from services.settings import is_secret_setting_key

SETTINGS_TABLES = ("app_settings", "developerkit_backup_settings")
# Ohne Zugangsdaten könnte das nur fehlschlagen oder ungewollt etwas nach außen schicken.
SWITCHED_OFF = {
    "mail_enabled": "0",
    "smtp_enabled": "0",
    "backup_extra_target_enabled": "0",
    "backup_encryption_mode": "none",
}


def table_names(con):
    return {row[0] for row in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def snapshot_without_credentials(source_path, destination):
    """Bereinigte Kopie einer laufenden Datenbank anlegen; die Quelle wird nur gelesen."""
    source = sqlite3.connect(str(source_path))
    target = sqlite3.connect(str(destination))
    try:
        source.backup(target)
    finally:
        target.close()
        source.close()
    sanitize_database_copy(destination)


def sanitize_database_copy(db_path):
    """Leert alle Zugangsdaten, schaltet Mail und Zusatz-Sicherungsziel aus und löscht offene
    Passwort-Reset-Links. Die Datei wird danach neu geschrieben (VACUUM): sonst stünden die alten
    Werte noch lesbar in freien Bereichen der SQLite-Datei."""
    con = sqlite3.connect(str(db_path))
    try:
        con.execute("PRAGMA secure_delete = ON")
        present = table_names(con)
        for table in SETTINGS_TABLES:
            if table not in present:
                continue
            for key, value in con.execute(f'SELECT key, value FROM "{table}"').fetchall():
                if value and is_secret_setting_key(key):
                    con.execute(f'UPDATE "{table}" SET value = \'\' WHERE key = ?', (key,))
            for key, off in SWITCHED_OFF.items():
                con.execute(f'UPDATE "{table}" SET value = ? WHERE key = ?', (off, key))
        if "password_reset_tokens" in present:
            con.execute("DELETE FROM password_reset_tokens")
        con.commit()
        con.execute("VACUUM")
    finally:
        con.close()
