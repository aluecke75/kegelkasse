"""Echte Daten per Knopfdruck in die Demo: Adminseite für beide Seiten und die beiden Adressen,
über die die Demo ein Datenpaket annimmt (Anmeldung dort allein über den Empfangsschlüssel)."""
import secrets
import tempfile

from flask import request, flash, redirect, url_for, render_template, jsonify, session, abort
from flask_login import login_required

from extensions import app, APP_VERSION
from auth import role_required
from config import is_demo_instance
from models import db
from services.audit import audit_log
from services.demo_transfer import (
    DEFAULT_DEMO_URL, KEY_HEADER, MAX_PACKAGE_BYTES, TransferError, apply_package, check_demo_url,
    disable_receiving, enable_receiving, key_matches, ping_demo, receiving_enabled, send_to_demo,
)
from services.settings import set_setting_value, setting_value

CSRF_SESSION_KEY = "demo_transfer_csrf"


def _form_token():
    if CSRF_SESSION_KEY not in session:
        session[CSRF_SESSION_KEY] = secrets.token_urlsafe(24)
    return session[CSRF_SESSION_KEY]


def _check_form_token():
    # Ohne dieses Merkmal könnte eine fremde Seite die Zieladresse ändern und Daten abschicken lassen.
    expected = session.get(CSRF_SESSION_KEY, "")
    if not expected or not secrets.compare_digest(expected, request.form.get("csrf_token", "")):
        abort(400, "Das Formular ist abgelaufen. Bitte die Seite neu laden.")


def _render(new_key=None):
    return render_template(
        "demo_transfer.html",
        is_demo=is_demo_instance(),
        csrf_token=_form_token(),
        new_key=new_key,
        receiving=receiving_enabled(),
        received_at=setting_value("demo_data_received_at", ""),
        demo_url=setting_value("demo_transfer_url", "") or DEFAULT_DEMO_URL,
        has_key=bool(setting_value("demo_transfer_key", "")),
    )


def _save_target():
    """Adresse und (falls neu eingetragen) Schlüssel speichern."""
    url = (request.form.get("demo_url") or "").strip().rstrip("/") or DEFAULT_DEMO_URL
    check_demo_url(url)
    key = (request.form.get("demo_key") or "").strip()
    if url != (setting_value("demo_transfer_url", "") or DEFAULT_DEMO_URL) and not key:
        # Der alte Schlüssel gehört zur alten Adresse und darf nicht woanders hingeschickt werden.
        set_setting_value("demo_transfer_key", "")
    set_setting_value("demo_transfer_url", url)
    if key:
        set_setting_value("demo_transfer_key", key)
    db.session.commit()


def _send():
    include_documents = request.form.get("include_documents") == "1"
    url = setting_value("demo_transfer_url", "") or DEFAULT_DEMO_URL
    answer = send_to_demo(url, setting_value("demo_transfer_key", ""), include_documents)
    summary = ", ".join(f"{label} {count}" for label, count in answer.get("counts", {}).items())
    audit_log(
        "Vereins-Export", "demo_data_sent", "Daten an die Demo übertragen",
        details=f"Ziel: {url}; Dokumente: {'ja' if include_documents else 'nein'}; {summary}",
        object_type="ClubExport",
    )
    db.session.commit()
    flash(f"Die Daten sind in der Demo: {summary}. Dort bitte neu anmelden.", "success")
    if answer.get("missing_documents"):
        flash(f"In der Demo fehlen zu {answer['missing_documents']} Dokument-Einträgen die Dateien.", "warning")


@app.route("/admin/demo-transfer", methods=["GET", "POST"])
@login_required
@role_required("admin")
def demo_transfer_page():
    if request.method != "POST":
        return _render()
    _check_form_token()
    action = request.form.get("form_action", "")
    try:
        if is_demo_instance():
            if action == "enable":
                key = enable_receiving()
                audit_log("Vereins-Import", "demo_receive_enabled", "Datenempfang eingeschaltet (neuer Schlüssel)")
                db.session.commit()
                return _render(new_key=key)  # nur dieses eine Mal sichtbar, nie in Adresse oder Cookie
            if action == "disable":
                disable_receiving()
                audit_log("Vereins-Import", "demo_receive_disabled", "Datenempfang ausgeschaltet")
                db.session.commit()
                flash("Der Datenempfang ist ausgeschaltet.", "success")
        elif action == "save":
            _save_target()
            flash("Adresse und Schlüssel gespeichert.", "success")
        elif action == "test":
            _save_target()
            answer = ping_demo(setting_value("demo_transfer_url", ""), setting_value("demo_transfer_key", ""))
            flash(f"Verbindung steht: Die Demo (v{answer.get('version')}) nimmt Daten an.", "success")
        elif action == "send":
            _send()
    except TransferError as exc:
        db.session.rollback()
        flash(str(exc), "danger")
    return redirect(url_for("demo_transfer_page"))


# --- Empfang (Aufruf durch die echte Kegelkasse, ohne Anmeldung) ----------------------------

def _refuse(message, status):
    return jsonify(ok=False, message=message), status


def _refusal():
    if not is_demo_instance():
        return _refuse("Diese Installation ist keine Demo und nimmt keine Daten an.", 403)
    if not key_matches(request.headers.get(KEY_HEADER, "")):
        return _refuse("Der Empfang ist in der Demo ausgeschaltet oder der Schlüssel stimmt nicht.", 403)
    return None


@app.route("/demo-transfer/ping")
def demo_transfer_ping():
    return _refusal() or jsonify(ok=True, version=APP_VERSION)


@app.route("/demo-transfer/receive", methods=["POST"])
def demo_transfer_receive():
    refusal = _refusal()
    if refusal:
        return refusal
    length = request.content_length
    if not length or length > MAX_PACKAGE_BYTES:
        return _refuse("Das Datenpaket fehlt oder ist zu groß.", 413)
    with tempfile.NamedTemporaryFile(suffix=".zip") as package:
        while chunk := request.stream.read(1024 * 1024):
            package.write(chunk)
        package.flush()
        try:
            summary = apply_package(package.name)
        except TransferError as exc:
            return _refuse(str(exc), 409)
        except Exception:
            app.logger.exception("Datenübernahme in die Demo fehlgeschlagen")
            return _refuse("Die Übernahme ist in der Demo fehlgeschlagen, der alte Stand bleibt. Näheres steht im Log der Demo.", 500)
    return jsonify(ok=True, **summary)
