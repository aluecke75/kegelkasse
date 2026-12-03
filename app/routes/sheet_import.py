"""Ausgefüllten Notfallbogen hochladen, prüfen und als Kegelabend übernehmen.

Es wird nichts verbucht: Der Abend landet im Schritt "Barzahlungen" des normalen Ablaufs,
die gelesenen Zahlungen stehen dort nur als Vorschlag. Das hochgeladene Original wird beim
Übernehmen als Dokument zum Kegelabend abgelegt.
"""
import io
import json
import re
import secrets
import shutil
import tempfile
import time
from datetime import datetime
from pathlib import Path

from flask import request, flash, redirect, url_for, render_template
from flask_login import login_required, current_user
from PIL import Image

from extensions import app
from auth import role_required
from models import (
    db, AppSetting, Member, BowlingEvent, EventParticipant, EventEditLock, ParticipantPenalty, PenaltyType,
    Document,
)
from services.audit import audit_log
from services.emergency_sheet import AMOUNT_STEP_CENTS, ATTEND_KEYS
from services.money import cents_to_euro, euro_to_cents
from services.settings import set_setting_value, setting_value
from services.sheet_reader import CROSSED, UNSURE, SheetReadError, read_sheet
from routes.events import (
    active_penalty_types, event_average_present_penalty_cents, event_has_started_entries,
    get_or_create_participant_penalty, participant_penalty_cents,
)
from routes.penalty_balances import member_penalty_balance
from routes.documents import DOCUMENT_DIR, SHEET_DOCUMENT_CATEGORY

MAX_UPLOAD_BYTES = 25 * 1024 * 1024
PREFILL_KEY = "sheet_prefill_{}"
STATUS_VALUES = ("present", "excused", "unexcused", "skip")
PAID_VALUES = ("none", "evening", "all", "amount")
# Zwischen Auslesen und Übernehmen liegt das Original hier, bewusst außerhalb der Dokumentenablage.
PENDING_DIR = Path(tempfile.gettempdir()) / "kegelkasse_notfallboegen"
PENDING_MAX_AGE_SECONDS = 7 * 24 * 3600
PENDING_NAME = re.compile(r"[0-9a-f]{32}\.[a-z]{3,4}")
SCAN_MIME_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg"}


def _scan_suffix(data):
    """Dateiendung nach dem Inhalt, nicht nach dem Namen der hochgeladenen Datei."""
    if data[:5] == b"%PDF-":
        return "pdf"
    if data[:2] == b"\xff\xd8":
        return "jpg"
    with Image.open(io.BytesIO(data)) as image:
        return image.format.lower()


def keep_pending_scan(data):
    """Hochgeladene Datei bis zum Übernehmen merken; liefert den Namen. Räumt Liegengebliebenes weg."""
    PENDING_DIR.mkdir(parents=True, exist_ok=True)
    for old in PENDING_DIR.iterdir():
        if time.time() - old.stat().st_mtime > PENDING_MAX_AGE_SECONDS:
            old.unlink(missing_ok=True)
    name = f"{secrets.token_hex(16)}.{_scan_suffix(data)}"
    (PENDING_DIR / name).write_bytes(data)
    return name


def pending_scan_path(name):
    """Pfad zur gemerkten Datei oder None. Nur selbst vergebene Namen, kein Pfad von außen."""
    if not isinstance(name, str) or not PENDING_NAME.fullmatch(name):
        return None
    path = PENDING_DIR / name
    return path if path.is_file() else None


def _add_scan_document(event, scan_path):
    """Original in die Dokumentenablage kopieren und dem Abend zuordnen; liefert den Zielpfad."""
    suffix = scan_path.suffix.lstrip(".")
    stored_filename = f"{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(8)}.{suffix}"
    DOCUMENT_DIR.mkdir(parents=True, exist_ok=True)
    target = DOCUMENT_DIR / stored_filename
    shutil.copyfile(scan_path, target)
    db.session.add(Document(
        title=f"Notfallbogen Kegelabend {event.event_date.strftime('%d.%m.%Y')}",
        category=SHEET_DOCUMENT_CATEGORY,
        document_date=event.event_date,
        description="Ausgefülltes Original, beim Einlesen des Notfallbogens gespeichert.",
        original_filename=f"Notfallbogen_{event.event_date.isoformat()}.{suffix}",
        stored_filename=stored_filename,
        mime_type=SCAN_MIME_TYPES.get(suffix, f"image/{suffix}"),
        file_size=target.stat().st_size,
        event_id=event.id,
        uploaded_by_user_id=current_user.id,
    ))
    return target


def sheet_prefill(event):
    """Aus dem Bogen gelesene Barzahlungen {participant_id: cent} als Vorschlag, sonst {}."""
    try:
        stored = json.loads(setting_value(PREFILL_KEY.format(event.id), "") or "{}")
        if stored.get("date") != event.event_date.isoformat():
            return {}
        return {int(key): int(value) for key, value in stored.get("paid", {}).items()}
    except (ValueError, TypeError, AttributeError):
        return {}


def clear_sheet_prefill(event_id):
    AppSetting.query.filter_by(key=PREFILL_KEY.format(event_id)).delete()


def _attendance(row, notes):
    crossed = [key for key in ATTEND_KEYS if row["attendance"].get(key) == CROSSED]
    unsure = any(row["attendance"].get(key) == UNSURE for key in ATTEND_KEYS)
    if len(crossed) > 1:
        notes.append("Bei der Anwesenheit ist mehr als ein Kästchen angekreuzt.")
        return "", True
    if not crossed:
        notes.append("Keine Anwesenheit angekreuzt, bitte prüfen.")
        return "present", True
    if unsure:
        notes.append("Ein Anwesenheitskästchen ist unklar.")
    return crossed[0], unsure


def _has_marks(row):
    groups = list(row["counts"].values()) + list(row["amounts"].values())
    return (any(g["count"] or g["unsure"] or g.get("field") for g in groups)
            or row["guest_name"] is not None
            or row["paid"]["field"] is not None
            or any(row["paid"][key] in (CROSSED, UNSURE) for key in ("evening", "all")))


def build_review(result):
    """Leseergebnis in die (JSON-fähige) Prüfansicht übersetzen."""
    from app import current_rate_cents

    types = {p.id: p for p in PenaltyType.query.all()}
    warnings = []
    count_types, amount_types = [], []
    for ids, target in ((result["count_ids"], count_types), (result["amount_ids"], amount_types)):
        for type_id in ids:
            penalty_type = types.get(type_id)
            if penalty_type and penalty_type.active:
                target.append({"id": type_id, "name": penalty_type.name})
            else:
                warnings.append(f"Eine Spalte des Bogens gehört zu einer Strafart, die es nicht mehr gibt (Nr. {type_id}). Sie wird nicht übernommen.")

    rows, seen = [], set()
    guest_number = 0
    for sheet_row in result["rows"]:
        member = db.session.get(Member, sheet_row["member_id"]) if sheet_row["member_id"] else None
        if sheet_row["member_id"] and not member:
            warnings.append(f"Eine Zeile gehört zu einem gelöschten Mitglied (Nr. {sheet_row['member_id']}) und wird nicht übernommen.")
            continue
        if not sheet_row["member_id"]:
            if not _has_marks(sheet_row):
                continue
            guest_number += 1
        else:
            seen.add(member.id)

        notes = []
        status, status_flag = _attendance(sheet_row, notes) if member else ("present", False)
        counts = []
        for item in count_types:
            group = sheet_row["counts"][item["id"]]
            if group["unsure"]:
                notes.append(f"{item['name']}: {group['unsure']} Kästchen unklar.")
            counts.append({"id": item["id"], "value": str(group["count"]), "flag": bool(group["unsure"])})
        amounts = []
        for item in amount_types:
            group = sheet_row["amounts"][item["id"]]
            if group["unsure"]:
                notes.append(f"{item['name']}: {group['unsure']} Kästchen unklar.")
            amounts.append({
                "id": item["id"],
                # Handschrift geht den Kästchen vor und muss abgetippt werden.
                "value": "" if group["field"] else cents_to_euro(group["count"] * AMOUNT_STEP_CENTS),
                "crop": group["field"],
                "flag": bool(group["field"] or group["unsure"]),
            })

        paid_marks = [key for key in ("evening", "all") if sheet_row["paid"][key] == CROSSED]
        paid_unsure = any(sheet_row["paid"][key] == UNSURE for key in ("evening", "all"))
        if sheet_row["paid"]["field"]:
            paid = "amount"
        elif len(paid_marks) > 1:
            paid = ""
            notes.append("Bar bezahlt: \"Abend\" und \"alles\" sind beide angekreuzt.")
        else:
            paid = paid_marks[0] if paid_marks else "none"
        if paid_unsure:
            notes.append("Bar bezahlt: ein Kästchen ist unklar.")

        has_penalties = any(c["value"] != "0" for c in counts) or any(a["crop"] or a["value"] != "0,00" for a in amounts)
        if status in ("excused", "unexcused") and has_penalties:
            notes.append("Als fehlend angekreuzt, aber Strafen eingetragen. Bei Fehlenden zählen diese Strafen nicht.")
            status_flag = True

        rows.append({
            "key": f"r{len(rows)}",
            "member_id": member.id if member else 0,
            "name": member.display_name() if member else f"Gast {guest_number}",
            "status": status,
            "status_flag": status_flag,
            "counts": counts,
            "amounts": amounts,
            "paid": paid,
            "paid_crop": sheet_row["paid"]["field"],
            "paid_flag": bool(sheet_row["paid"]["field"] or paid_unsure or not paid),
            "name_crop": sheet_row["guest_name"],
            "notes": notes,
        })

    # Mitglieder, die erst nach dem Drucken dazukamen: bewusst ohne Vorauswahl.
    for member in Member.query.filter_by(active=True).order_by(Member.first_name, Member.last_name).all():
        if member.id in seen:
            continue
        rows.append({
            "key": f"r{len(rows)}", "member_id": member.id, "name": member.display_name(),
            "status": "", "status_flag": True,
            "counts": [{"id": t["id"], "value": "0", "flag": False} for t in count_types],
            "amounts": [{"id": t["id"], "value": "0,00", "crop": None, "flag": False} for t in amount_types],
            "paid": "none", "paid_crop": None, "paid_flag": False, "name_crop": None,
            "notes": ["Steht nicht auf dem Bogen. Bitte wählen, wie das Mitglied übernommen wird."],
        })

    return {
        "count_types": count_types,
        "amount_types": amount_types,
        "rows": rows,
        "fields": result["fields"],
        "lane_default": cents_to_euro(current_rate_cents("lane_cost_default", datetime.today().date())),
        "warnings": warnings,
    }


def _money(form, name, label, errors):
    raw = (form.get(name) or "").strip()
    if not raw:
        errors.append(f"{label}: bitte den Betrag eintragen (0, wenn nichts).")
        return 0
    try:
        cents = euro_to_cents(raw)
    except ValueError:
        errors.append(f"{label}: \"{raw[:20]}\" ist kein Betrag.")
        return 0
    if cents < 0 or cents > 1_000_000:
        errors.append(f"{label}: Betrag außerhalb des erlaubten Bereichs.")
        return 0
    return cents


def parse_review_form(review, form):
    """Formular der Prüfansicht prüfen. Liefert (Daten, Fehlerliste)."""
    errors = []
    try:
        event_date = datetime.strptime(form.get("event_date", ""), "%Y-%m-%d").date()
    except ValueError:
        event_date = None
        errors.append("Bitte das Datum des Kegelabends eintragen.")
    lane_cents = _money(form, "lane_cost", "Bahnkosten", errors)

    participants = []
    for row in review["rows"]:
        key = row["key"]
        is_guest = not row["member_id"]
        if is_guest and form.get(f"{key}_include") != "1":
            continue
        label = row["name"]
        if is_guest:
            name = (form.get(f"{key}_name") or "").strip()[:120]
            if not name:
                errors.append(f"{label}: bitte den Namen des Gastes eintragen.")
            label, status = name or label, "guest"
        else:
            name = None
            status = form.get(f"{key}_status", "")
            if status not in STATUS_VALUES:
                errors.append(f"{label}: bitte die Anwesenheit wählen.")
                continue
            if status == "skip":
                continue

        counts = {}
        for item in review["count_types"]:
            raw = (form.get(f"{key}_count_{item['id']}") or "0").strip()
            if not raw.isdecimal() or int(raw) > 999:
                errors.append(f"{label}, {item['name']}: bitte eine ganze Zahl eintragen.")
                continue
            counts[item["id"]] = int(raw)
        amounts = {item["id"]: _money(form, f"{key}_amount_{item['id']}", f"{label}, {item['name']}", errors)
                   for item in review["amount_types"]}
        paid = form.get(f"{key}_paid", "")
        paid_cents = 0
        if paid not in PAID_VALUES:
            errors.append(f"{label}: bitte wählen, was bar bezahlt wurde.")
        elif paid == "amount":
            paid_cents = _money(form, f"{key}_paid_amount", f"{label}, bar bezahlt", errors)
        participants.append({
            "member_id": row["member_id"] or None, "guest_name": name, "status": status,
            "counts": counts, "amounts": amounts, "paid": paid, "paid_cents": paid_cents,
        })
    if not participants:
        errors.append("Es wurde niemand zur Übernahme ausgewählt.")
    return {"event_date": event_date, "lane_cents": lane_cents, "participants": participants}, errors


def create_event_from_sheet(data, scan_path):
    """Kegelabend anlegen, Original ablegen und in den Schritt "Barzahlungen" setzen.
    ValueError mit Meldung bei Konflikt."""
    from app import closed_year_block_message

    event_date = data["event_date"]
    blocked = closed_year_block_message(event_date, require_admin_confirmation=False)
    if blocked:
        raise ValueError(blocked)
    existing = BowlingEvent.query.filter(BowlingEvent.event_date == event_date, BowlingEvent.status != "cancelled").all()
    if existing and not (len(existing) == 1 and existing[0].status == "open" and not event_has_started_entries(existing[0])):
        raise ValueError(f"Für den {event_date.strftime('%d.%m.%Y')} gibt es schon einen Kegelabend mit Einträgen. Er wird nicht überschrieben.")

    if existing:
        # Vorab angelegter, noch leerer Abend: der Bogen ersetzt die Teilnehmerliste.
        event = existing[0]
        old_ids = [p.id for p in EventParticipant.query.filter_by(event_id=event.id).all()]
        if old_ids:
            ParticipantPenalty.query.filter(ParticipantPenalty.participant_id.in_(old_ids)).delete(synchronize_session=False)
            EventParticipant.query.filter(EventParticipant.id.in_(old_ids)).delete(synchronize_session=False)
        EventEditLock.query.filter_by(event_id=event.id).delete()
    else:
        event = BowlingEvent(event_date=event_date, lane_cost_cents=0, status="open", note="Aus Notfallbogen eingelesen")
        db.session.add(event)
    db.session.flush()

    penalty_types = active_penalty_types()
    created = []
    for entry in data["participants"]:
        participant = EventParticipant(event_id=event.id, member_id=entry["member_id"],
                                       guest_name=entry["guest_name"], status=entry["status"])
        db.session.add(participant)
        db.session.flush()
        for penalty_type in penalty_types:
            penalty = get_or_create_participant_penalty(participant, penalty_type)
            if penalty_type.kind == "amount":
                penalty.amount_cents = entry["amounts"].get(penalty_type.id, 0)
                penalty.quantity = 1 if penalty.amount_cents else 0
            else:
                penalty.quantity = entry["counts"].get(penalty_type.id, 0)
        created.append((participant.id, entry))

    event.status = "settlement"
    event.lane_cost_cents = data["lane_cents"]
    db.session.flush()
    db.session.expire_all()

    average = event_average_present_penalty_cents(event)
    prefill = {}
    for participant_id, entry in created:
        participant = db.session.get(EventParticipant, participant_id)
        evening = participant_penalty_cents(participant, event.event_date, average)
        if entry["paid"] == "evening":
            cents = evening
        elif entry["paid"] == "all":
            cents = max(0, member_penalty_balance(participant.member_id) + evening) if participant.member_id else evening
        else:
            cents = entry["paid_cents"]
        prefill[str(participant_id)] = cents
    set_setting_value(PREFILL_KEY.format(event.id), json.dumps({"date": event.event_date.isoformat(), "paid": prefill}))
    audit_log(
        "event", "event_imported_from_sheet", f"Kegelabend vom {event.event_date} aus Notfallbogen übernommen",
        details=f"Teilnehmer: {len(created)}; vorgeschlagene Barzahlungen: {cents_to_euro(sum(prefill.values()))} €; Original unter Dokumente abgelegt",
        object_type="BowlingEvent", object_id=event.id,
    )
    stored = _add_scan_document(event, scan_path)
    try:
        db.session.commit()
    except Exception:
        stored.unlink(missing_ok=True)
        raise
    scan_path.unlink(missing_ok=True)
    return event, sum(prefill.values())


def _render_review(review, errors=()):
    return render_template("sheet_import.html", review=review, review_json=json.dumps(review),
                           errors=errors, form=request.form)


@app.route("/events/scan", methods=["GET", "POST"])
@login_required
@role_required("admin", "cashier")
def sheet_upload():
    if request.method == "POST":
        upload = request.files.get("sheet_file")
        data = upload.read(MAX_UPLOAD_BYTES + 1) if upload and upload.filename else b""
        if not data:
            flash("Bitte eine Datei auswählen.", "danger")
        elif len(data) > MAX_UPLOAD_BYTES:
            flash("Die Datei ist größer als 25 MB.", "danger")
        else:
            try:
                review = build_review(read_sheet(data))
                review["scan"] = keep_pending_scan(data)
                return _render_review(review)
            except SheetReadError as exc:
                flash(str(exc), "danger")
        return redirect(url_for("sheet_upload"))
    return render_template("sheet_import.html", review=None)


@app.route("/events/scan/apply", methods=["POST"])
@login_required
@role_required("admin", "cashier")
def sheet_apply():
    try:
        review = json.loads(request.form.get("review", ""))
        crops = list(review["fields"].values())
        crops += [row.get(key) for row in review["rows"] for key in ("paid_crop", "name_crop")]
        crops += [amount.get("crop") for row in review["rows"] for amount in row["amounts"]]
        if any(c and not str(c).startswith("data:image/png;base64,") for c in crops):
            raise ValueError("Ungültige Bilddaten")
        data, errors = parse_review_form(review, request.form)
    except (ValueError, KeyError, TypeError, AttributeError):
        flash("Die Prüfansicht ist abgelaufen oder unvollständig. Bitte den Bogen neu hochladen.", "danger")
        return redirect(url_for("sheet_upload"))
    scan_path = pending_scan_path(review.get("scan"))
    if not scan_path:
        flash("Die hochgeladene Datei ist nicht mehr zwischengespeichert (schon übernommen oder Server neu gestartet). Bitte den Bogen neu hochladen.", "danger")
        return redirect(url_for("sheet_upload"))
    if errors:
        return _render_review(review, errors)
    try:
        event, paid_total = create_event_from_sheet(data, scan_path)
    except ValueError as exc:
        db.session.rollback()
        return _render_review(review, [str(exc)])
    flash(f"Kegelabend übernommen, noch nichts verbucht. Bitte die Barzahlungen prüfen (Vorschlag zusammen {cents_to_euro(paid_total)} €) und verbuchen. Der Bogen liegt unter \"Dokumente\".", "success")
    return redirect(url_for("event_detail", event_id=event.id))
