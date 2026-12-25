"""Erstellt die zentralen Flask-Objekte (App, DB-Bindung, Login-Manager) sowie
ein paar App-weit genutzte Konstanten. Wird von app.py und allen
services/*.py- und routes/*.py-Modulen importiert."""
from flask import Flask
from werkzeug.middleware.proxy_fix import ProxyFix
from flask_login import LoginManager

from config import Config
from models import db

app = Flask(__name__)
app.config.from_object(Config)

# Hinter einem Reverse Proxy (z. B. Synology) läuft die App intern über HTTP.
# Damit generierte externe URLs (z. B. für OAuth-Redirects) das richtige
# https://... und den richtigen Hostnamen bekommen, X-Forwarded-* auswerten.
# x_for: echte Absender-Adresse für die IP-Sperre beim Login (ohne den Header bleibt es die interne
# Adresse des Proxys, und es wird nie nach IP gesperrt).
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

db.init_app(app)

login_manager = LoginManager()
login_manager.login_view = "login"
login_manager.login_message = "Bitte zuerst anmelden."
login_manager.init_app(app)


# Sicherheits-Grundpaket (siehe services/web_security.py): Formulare nur von der eigenen Seite,
# Sicherheits-Kopfzeilen und "no-store" für angemeldete Seiten.
@app.before_request
def _reject_cross_site_requests():
    from flask import request
    from services.web_security import cross_site_request_reason

    reason = cross_site_request_reason()
    if reason is None:
        return None
    app.logger.warning("Anfrage abgelehnt (Schutz vor fremden Formularen): %s %s - %s",
                       request.method, request.path, reason)
    return (
        "<!DOCTYPE html><html lang=\"de\"><meta charset=\"utf-8\"><title>Abgelehnt</title>"
        "<body style=\"font-family:sans-serif;padding:2rem\"><h1>Anfrage abgelehnt</h1>"
        "<p>Das Formular kam nicht von der Kegelkasse selbst. Bitte die Seite neu laden und es "
        "erneut versuchen.</p><p><a href=\"/\">Zur Startseite</a></p></body></html>",
        403,
        {"Content-Type": "text/html; charset=utf-8"},
    )


@app.errorhandler(413)
def _request_too_large(_error):
    from services.web_security import max_content_length

    limit_mb = max_content_length() // (1024 * 1024)
    return (
        "<!DOCTYPE html><html lang=\"de\"><meta charset=\"utf-8\"><title>Zu groß</title>"
        "<body style=\"font-family:sans-serif;padding:2rem\"><h1>Datei oder Formular zu groß</h1>"
        f"<p>Erlaubt sind höchstens {limit_mb} MB je Upload. Bitte eine kleinere Datei wählen.</p>"
        "<p><a href=\"javascript:history.back()\">Zurück</a></p></body></html>",
        413,
        {"Content-Type": "text/html; charset=utf-8"},
    )


@app.after_request
def _security_headers(response):
    from flask_login import current_user
    from services.web_security import apply_security_headers

    try:
        authenticated = bool(current_user and current_user.is_authenticated)
    except Exception:
        authenticated = False
    return apply_security_headers(response, authenticated)

APP_VERSION = "0.99.44"

RATE_TYPES = {
    "monthly_fee": "Monatsbeitrag",
    "guest_fee": "Gastgebühr",
    "absence_excused": "Fehlen entschuldigt",
    "absence_unexcused": "Fehlen unentschuldigt",
    "lane_cost_default": "Bahnkosten Standard",
    "penalty_pump": "Pumpe",
    "penalty_wreath": "Kranz",
    "penalty_all_nine": "Alle Neune",
    "penalty_lost_game": "Verlorenes Spiel",
}

# Grundeinstellungen ohne Strafarten. Strafarten werden separat im Modul "Strafarten" gepflegt.
BASE_RATE_KEYS = [
    "monthly_fee",
    "guest_fee",
    "absence_excused",
    "absence_unexcused",
    "lane_cost_default",
]
