"""Kegelkasse - Testskript für Kern-Abläufe.

Prüft nicht nur (wie ein reiner GET-Test), ob sich Seiten öffnen lassen,
sondern auch, ob die wichtigsten SCHREIBENDEN Abläufe funktionieren
(Formular absenden, Datenbank ändern). Genau diese Lücke hat den
audit_log-Importfehler in v0.99.9 monatelang unbemerkt gelassen - ein reiner
GET-Test hätte ihn nie gefunden.

Ausführen (im laufenden Container):
    docker exec kegelkasse python3 tests/run_checks.py

Läuft als eigener Python-Prozess gegen die Datenbank (Flask-Test-Client,
keine echten HTTP-Requests gegen den laufenden Server nötig). Jeder Test
räumt seine eigenen Testdaten wieder auf. Bricht bei einem Fehlschlag NICHT
sofort ab, sondern sammelt alle Ergebnisse und zeigt am Ende eine
Zusammenfassung. Exit-Code 0 nur wenn alles bestanden hat - geeignet, um
nach jeder größeren Änderung (vor allem nach einem Rebuild) kurz
gegenzuprüfen, dass nichts Grundlegendes kaputtgegangen ist.
"""
import os
import sys

# Läuft als "python3 tests/run_checks.py" - Python legt dabei nur das Skript-
# Verzeichnis (tests/) auf sys.path, nicht das übergeordnete app/-Verzeichnis
# mit app.py/models.py. Ohne diese Zeile: "ModuleNotFoundError: No module named 'app'".
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from datetime import datetime, timedelta

from app import app
from models import db, User, BowlingEvent, EventParticipant, AuditLog

results = []


def check(name, passed, detail=""):
    results.append((name, passed, detail))
    status = "OK    " if passed else "FEHLER"
    print(f"[{status}] {name}" + (f" - {detail}" if detail and not passed else ""))


def fake_login(sess, user_id):
    """Sitzung wie nach einer Anmeldung, siehe app.load_user (auch nach einer Datenübernahme in die Demo)."""
    from services.settings import setting_value

    with app.app_context():
        stamp = setting_value("demo_data_stamp", "")
    sess["_user_id"] = str(user_id)
    sess["data_stamp"] = stamp


GET_ROUTES = [
    "/", "/account", "/admin", "/branding/logo",
    "/documents",
    "/verwaltung/backups/", "/import-export", "/members", "/members/new", "/members/1/edit",
    "/settings/rates", "/settings/event-rhythm", "/settings/rates/new",
    "/settings/penalty-types", "/settings/penalty-types/new", "/settings/penalty-types/1/edit",
    "/admin/demo-transfer",
    "/cashbook/opening-balances", "/search", "/search?q=a", "/annual-closings",
    "/cash-audits", "/interest", "/cashbook", "/settings/finance",
    "/finance/monthly-bank-closing", "/finance/monthly-contributions",
    "/audit-log", "/reports", "/exports", "/my-event", "/my-event/data",
    "/my-stats", "/events", "/events/new", "/events/1", "/penalty-balances",
]


def check_get_routes(client):
    for route in GET_ROUTES:
        r = client.get(route)
        check(f"GET {route}", r.status_code == 200, f"Status {r.status_code}")


def check_document_download_preview(client):
    """Download und Vorschau eines Dokuments mit eigener Testdatei (früher fest Dokument 1,
    dessen Datei im Testcontainer fehlt). Fehlende Datei = Hinweis und Rückleitung.
    HTML wird nie inline angezeigt. Alles wird danach wieder entfernt."""
    from routes.documents import DOCUMENT_DIR
    from models import Document

    tag = "KKDocTest"
    files = {"pdf": f"{tag}.pdf", "html": f"{tag}.html", "missing": f"{tag}_fehlt.pdf"}
    DOCUMENT_DIR.mkdir(parents=True, exist_ok=True)
    (DOCUMENT_DIR / files["pdf"]).write_bytes(b"%PDF-1.4\n% Selbsttest\n%%EOF\n")
    (DOCUMENT_DIR / files["html"]).write_text("<script>alert(1)</script>", encoding="utf-8")
    ids = {}
    with app.app_context():
        for key, filename in files.items():
            doc = Document(title=f"{tag} {key}", category="Sonstiges", original_filename=filename,
                           stored_filename=filename, mime_type="application/octet-stream", file_size=10,
                           description="Automatischer Selbsttest - bitte ignorieren")
            db.session.add(doc)
            db.session.flush()
            ids[key] = doc.id
        db.session.commit()
    try:
        r = client.get(f"/documents/download/{ids['pdf']}")
        check("Dokument herunterladen (Testdatei)", r.status_code == 200 and r.data.startswith(b"%PDF")
              and "attachment" in r.headers.get("Content-Disposition", ""), f"Status {r.status_code}")
        r = client.get(f"/documents/preview/{ids['pdf']}")
        check("Dokument-Vorschau PDF (Testdatei)", r.status_code == 200 and r.data.startswith(b"%PDF")
              and "attachment" not in r.headers.get("Content-Disposition", ""), f"Status {r.status_code}")
        r = client.get(f"/documents/preview/{ids['html']}")
        check("HTML-Dokument wird nicht inline angezeigt", r.status_code == 302, f"Status {r.status_code}")
        r = client.get(f"/documents/download/{ids['missing']}")
        check("Fehlende Datei: Rückleitung statt Fehler", r.status_code == 302, f"Status {r.status_code}")
    finally:
        with app.app_context():
            AuditLog.query.filter(AuditLog.object_type == "document",
                                  AuditLog.object_id.in_(list(ids.values()))).delete(synchronize_session=False)
            Document.query.filter(Document.id.in_(list(ids.values()))).delete(synchronize_session=False)
            db.session.commit()
            left = Document.query.filter(Document.title.like(f"{tag}%")).count()
        for filename in files.values():
            (DOCUMENT_DIR / filename).unlink(missing_ok=True)
        check("Selbsttest-Daten (Dokumente) aufgeräumt",
              left == 0 and not any((DOCUMENT_DIR / f).exists() for f in files.values()), f"{left} Reste")


def check_account_edit(client, admin_id, admin_username):
    """Eigenes Konto bearbeiten - hat in v0.99.9 mit NameError abgestürzt (audit_log fehlte)."""
    with app.app_context():
        user = db.session.get(User, admin_id)
        original_email = user.email

    r = client.post("/account", data={
        "username": admin_username,
        "email": "kegelkasse-selftest@example.invalid",
        "current_password": "",
        "new_password": "",
        "new_password_repeat": "",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /account (E-Mail ändern)", ok, f"Status {r.status_code}")

    # zurücksetzen
    client.post("/account", data={
        "username": admin_username,
        "email": original_email or "",
        "current_password": "",
        "new_password": "",
        "new_password_repeat": "",
    })
    with app.app_context():
        user = db.session.get(User, admin_id)
        check("Konto-E-Mail zurückgesetzt", user.email == original_email)


def check_password_forgot(client, admin_id, admin_username):
    """Passwort-vergessen-Formular - hat in v0.99.9 mit NameError abgestürzt (audit_log fehlte).

    Formularfeld heißt "lookup", nicht "username" - das war hier lange falsch
    und hat nur den harmlosen "kein Konto gefunden"-Pfad getestet, nie den
    eigentlichen (audit_log-nutzenden) Erfolgspfad. Erzeugt jetzt echt einen
    Reset-Token für den Admin, deshalb hinterher wieder aufräumen.
    """
    from models import PasswordResetToken, AuditLog

    r = client.post("/password-forgot", data={"lookup": admin_username}, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /password-forgot", ok, f"Status {r.status_code}")

    # Nur den jeweils neuesten (gerade durch diesen Test erzeugten) Token/
    # Revisionsprotokoll-Eintrag löschen - nicht pauschal alle für diesen
    # Admin, das könnte echte frühere Reset-Vorgänge treffen.
    with app.app_context():
        newest_token = PasswordResetToken.query.filter_by(user_id=admin_id).order_by(PasswordResetToken.id.desc()).first()
        if newest_token:
            db.session.delete(newest_token)
        newest_entry = AuditLog.query.filter_by(
            action="password_reset_requested", object_type="User", object_id=admin_id,
        ).order_by(AuditLog.id.desc()).first()
        if newest_entry:
            db.session.delete(newest_entry)
        db.session.commit()


def check_admin_setting_toggle(client):
    """Eine einfache Admin-Einstellung ändern und wieder zurücksetzen."""
    from services.settings import setting_value

    with app.app_context():
        old_value = setting_value("event_closed_confirmation_enabled", "0")
    new_value = "0" if old_value == "1" else "1"

    r = client.post("/admin", data={
        "form_action": "event_settings",
        "event_closed_confirmation_enabled": "1" if new_value == "1" else "",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /admin (Einstellung ändern)", ok, f"Status {r.status_code}")

    client.post("/admin", data={
        "form_action": "event_settings",
        "event_closed_confirmation_enabled": "1" if old_value == "1" else "",
    })
    with app.app_context():
        restored = setting_value("event_closed_confirmation_enabled", "0")
        check("Admin-Einstellung zurückgesetzt", restored == old_value)


def check_backup_lifecycle(client):
    """Lokale Sicherung erstellen, prüfen, löschen - ohne Cloud-Ziel.

    Die allgemeine Datensicherung lebt seit der Umstellung auf das
    gemeinsame DeveloperKit-Backup-Modul unter /verwaltung/backups
    (siehe app.py). Der alte Pfad /backups (Kegelkasse-eigener Code) ist
    entfallen; /backups/import-export (Vereins-Export/-Import) blieb
    unverändert Kegelkasse-eigen."""
    r = client.post("/verwaltung/backups/", data={"form_action": "create_backup"}, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /verwaltung/backups/ (create_backup)", ok, f"Status {r.status_code}")
    if not ok:
        return

    from developerkit.backup.service import backup_file_list

    with app.app_context():
        files = backup_file_list()
        manual = next((f for f in files if f["kind"] == "Manuell"), None)

    if not manual:
        check("Testsicherung gefunden", False, "keine manuelle Sicherung in der Liste")
        return

    r = client.post(
        "/verwaltung/backups/", data={"form_action": "check_backup", "filename": manual["name"]}, follow_redirects=True
    )
    check("POST /verwaltung/backups/ (check_backup)", r.status_code == 200 and b"Internal Server" not in r.data)

    r = client.post(
        "/verwaltung/backups/", data={"form_action": "delete_backup", "filename": manual["name"]}, follow_redirects=True
    )
    check("POST /verwaltung/backups/ (delete_backup, aufräumen)", r.status_code == 200 and b"Internal Server" not in r.data)


def check_event_lifecycle(client):
    """Kegelabend anlegen und als ausgefallen markieren (übt event_created/event_cancelled +
    audit_log/audit_diff_lines). Deckt nicht den vollen Abrechnungs-Ablauf ab (Barzahlungen,
    Bahnkosten) - das erfordert dynamisch benannte Teilnehmerfelder und wurde beim Bau des
    Features bereits ausführlich manuell getestet."""
    r = client.post("/events/new", data={
        "event_date": "2099-01-01",
        "note": "",
        "is_cancelled": "0",
        "force_new": "1",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /events/new (Kegelabend anlegen)", ok, f"Status {r.status_code}")
    if not ok:
        return

    with app.app_context():
        event = BowlingEvent.query.order_by(BowlingEvent.id.desc()).first()
        event_id = event.id if event and str(event.event_date) == "2099-01-01" else None

    if not event_id:
        check("Test-Kegelabend gefunden", False, "konnte angelegten Testabend nicht wiederfinden")
        return

    r = client.post(f"/events/{event_id}", data={
        "action": "cancel_event",
        "cancel_reason": "Automatischer Selbsttest - bitte ignorieren",
        "cancel_note": "",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /events/<id> (cancel_event)", ok, f"Status {r.status_code}")

    with app.app_context():
        EventParticipant.query.filter_by(event_id=event_id).delete()
        db.session.delete(db.session.get(BowlingEvent, event_id))
        db.session.commit()
        check("Test-Kegelabend aufgeräumt", db.session.get(BowlingEvent, event_id) is None)


def check_member_name_resolution():
    """Namenszuordnung nach Umbenennung, mit erfundenen, nicht gespeicherten
    Mitgliedern (unabhängig von den Demo-Daten)."""
    # Umbenennung (Regression Dez. 2026): Kassenbuch-Einträge und Lernregeln mit
    # alter Schreibweise ("Kohler", "Mueller") müssen dem umbenannten Mitglied
    # ("Köhler", "Müller") weiter zugeordnet werden; Banken lassen Umlaut-Punkte weg.
    from models import Member
    from services.csv_import_matching import resolve_member_by_person as _resolve, _member_name_score as _score
    _renamed = [
        Member(id=-1, first_name="Testwolf", last_name="Köhlerix", active=True),
        Member(id=-2, first_name="Testgrete", last_name="Kröntest-Mühlig", active=True),
        Member(id=-3, first_name="Testhans", last_name="Müllerix", nickname="Lucky", active=True),
    ]
    for _text, _expected in [("Testwolf Kohlerix", -1), ("Testwolf Koehlerix", -1), ("TESTWOLF KÖHLERIX", -1),
                             ("Testgrete Krontest - Muhlig", -2), ("Testgrete Kröntest-Mühlig", -2),
                             ("Testhans Muellerix", -3), ("Testhans „Lucky“ Müllerix", -3)]:
        _hit = _resolve(_text, _renamed)
        check(f"Umbenennung: „{_text}“ wird dem Mitglied zugeordnet", _hit is not None and _hit.id == _expected,
              _hit.display_name() if _hit else "kein Treffer")
    check("Umbenennung: nur Vorname ist kein Treffer", _resolve("Testwolf", _renamed) is None)
    check("Bank ohne Umlaut-Punkte: „KOHLERIX“ trifft Köhlerix",
          _score(_renamed[0], "ueberw.-gutschrift testwolf kohlerix kegelclub")[0] == 3)
    _short = Member(id=-4, first_name="Testbert", last_name="Bär", active=True)
    check("Schreibweise ohne „e“ nur als ganzes Wort („Bär“ trifft nicht „Barzahlung“)",
          _score(_short, "barzahlung kasse")[0] == 0 and _score(_short, "gutschrift testbert bar")[0] == 3)


def _cleanup_csv_import_selftest(marker, test_year, test_month):
    """Entfernt alles, was check_csv_import_review anlegt (auch Reste eines
    abgebrochenen Laufs). Betrifft nur Testdaten: Jahr 2099, Marker im Text,
    erfundenes Testmitglied. Committet selbst."""
    from models import (
        Document, CashbookEntry, AccountTransaction, CsvImportRule,
        Member, MonthlyContributionBatch, MonthlyContributionPayment,
    )

    test_docs = Document.query.filter(
        Document.stored_filename.in_(("selftest_csv_import.csv", "selftest_csv_import_missing.pdf")),
        Document.document_date == datetime(test_year, test_month, 1).date(),
    ).all()
    doc_ids = [d.id for d in test_docs]
    if doc_ids:
        CashbookEntry.query.filter(CashbookEntry.source_document_id.in_(doc_ids)).delete(synchronize_session=False)
    AccountTransaction.query.filter_by(category="csv_import").filter(
        AccountTransaction.booking_date >= datetime(test_year, 1, 1).date(),
        AccountTransaction.booking_date <= datetime(test_year, 12, 31).date(),
    ).delete(synchronize_session=False)
    CsvImportRule.query.filter(CsvImportRule.learning_key.like(f"%{marker}%")).delete(synchronize_session=False)
    for batch in MonthlyContributionBatch.query.filter_by(year=test_year, month=test_month).all():
        MonthlyContributionPayment.query.filter_by(batch_id=batch.id).delete(synchronize_session=False)
        db.session.delete(batch)
    for test_doc in test_docs:
        db.session.delete(test_doc)
    for test_member in Member.query.filter_by(first_name="Selbsttestmax", last_name="Csvimportprobe").all():
        MonthlyContributionPayment.query.filter_by(member_id=test_member.id).delete(synchronize_session=False)
        db.session.delete(test_member)
    db.session.commit()


def check_csv_import_review(client):
    """CSV-Kontoauszug-Datenübernahme (Review-Assistent monthly_bank_closing_csv_import):
    Konfidenz-Vorschläge (gelernt/vermutet/kein Treffer), Lerneffekt beim
    Bestätigen, weicher Monatsbeitrags-Dubletten-Hinweis, Sperre für bereits
    abgeschlossene Jahre und Idempotenz (source_document_id/source_row_index -
    keine Doppelbuchung bei erneutem Aufruf)."""
    from pathlib import Path
    from models import (
        Document, CashbookEntry, AccountTransaction, CsvImportRule,
        Member, MonthlyContributionBatch, MonthlyContributionPayment, AnnualClosing,
    )

    marker = "SELBSTTESTCSVIMPORT"
    test_year, test_month = 2099, 1
    month_value = f"{test_year:04d}-{test_month:02d}"

    csv_text = "\n".join([
        "Datum;Buchungstext;Verwendungszweck;Betrag",
        f"01.01.{test_year};Überweisung;{marker} ohne Treffer;12,34",
        f"02.01.{test_year};Lastschrift;{marker} Mitgliedsbeitrag Selbsttestmax Csvimportprobe Re-Nr 000123;20,00",
        f"03.01.{test_year};Dauerauftrag;{marker} Miete Kegelbahn Halle Re-Nr 000555;-45,00",
        f"04.01.{test_year};Buchung;{marker} ungueltige Zeile;abc",
        "05.01.2020;Überweisung;" + marker + " gesperrtes Jahr;10,00",
    ]) + "\n"

    with app.app_context():
        from app import active_database_info

        # Eigenes, erfundenes Testmitglied: der Test hängt nicht mehr an einem
        # bestimmten Demo-Mitglied (früher "Max Mustermann" - fehlte es, fiel der
        # ganze Import-Test still aus). Reste eines abgebrochenen Laufs zuerst weg.
        _cleanup_csv_import_selftest(marker, test_year, test_month)
        member = Member(first_name="Selbsttestmax", last_name="Csvimportprobe", active=True,
                        note="Automatischer Selbsttest - bitte ignorieren")
        db.session.add(member)
        db.session.flush()
        member_id = member.id
        member_display_name = member.display_name()

        documents_dir = Path(active_database_info()["documents_path"])
        documents_dir.mkdir(parents=True, exist_ok=True)
        stored_filename = "selftest_csv_import.csv"
        target = documents_dir / stored_filename
        target.write_text(csv_text, encoding="utf-8")

        document = Document(
            title="Selbsttest Kontoauszug CSV",
            category="Kontoauszug CSV",
            document_date=datetime(test_year, test_month, 1).date(),
            description="Automatischer Selbsttest - bitte ignorieren",
            original_filename="selftest.csv",
            stored_filename=stored_filename,
            mime_type="text/csv",
            file_size=target.stat().st_size,
        )
        db.session.add(document)
        db.session.flush()
        document_id = document.id

        batch = MonthlyContributionBatch(year=test_year, month=test_month, account="bank", status="draft")
        db.session.add(batch)
        db.session.flush()
        db.session.add(MonthlyContributionPayment(
            batch_id=batch.id, member_id=member.id,
            expected_cents=2000, paid_cents=2000,
            paid_date=datetime(test_year, test_month, 7).date(),
        ))

        # Gesperrtes Jahr für Zeile 5. Einen vorhandenen Abschluss 2020 (z. B. nach
        # einer Datenübernahme in die Demo) nie anlegen oder beim Aufräumen löschen.
        created_closing_2020 = AnnualClosing.query.filter_by(year=2020).first() is None
        if created_closing_2020:
            db.session.add(AnnualClosing(year=2020, closing_date=datetime(2021, 1, 15).date()))
        db.session.commit()

        from services.csv_import_matching import suggest_for_row, monthly_contribution_duplicate_hint

        suggestion = suggest_for_row("Lastschrift", f"{marker} Mitgliedsbeitrag Selbsttestmax Csvimportprobe Re-Nr 000123", 2000)
        check(
            "Vermutet-Konfidenz erkennt Mitgliedsnamen im Verwendungszweck",
            suggestion["confidence"] == "guessed" and suggestion["category"] == "Mitgliedsbeitrag" and suggestion["person"] == member_display_name,
            str(suggestion),
        )

        hint = monthly_contribution_duplicate_hint(
            datetime(test_year, test_month, 2).date(), 2000, "Lastschrift", f"{marker} Mitgliedsbeitrag Selbsttestmax Csvimportprobe Re-Nr 000123"
        )
        check("Dubletten-Hinweis erkennt bereits gebuchten Monatsbeitrag (gleicher Betrag/Zeitraum/Name)", hint is not None, str(hint))

    r = client.get(f"/finance/monthly-bank-closing/csv-import?month={month_value}")
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("GET /finance/monthly-bank-closing/csv-import", ok, f"Status {r.status_code}")
    body = r.data.decode("utf-8") if ok else ""
    check("Review-Seite zeigt 'vermutet'-Badge", "vermutet" in body)
    check("Review-Seite zeigt Dubletten-Hinweis-Text", "Möglicher Treffer" in body)

    # Zeile 1 (kein Treffer), 3 (Ausgabe -> soll gelernt werden) und 4/5 (ungültig
    # bzw. gesperrtes Jahr - dürfen trotz "take" NICHT gebucht werden) übernehmen.
    # Zeile 2 (nur "vermutet") wird bewusst NICHT ausgewählt - Design-Vorgabe:
    # kein automatisches Buchen ohne bewusste Bestätigung.
    r = client.post("/finance/monthly-bank-closing/csv-import", data={
        "month": month_value,
        "take": ["1", "3", "4", "5"],
        "category_1": "Sonstige Einnahme",
        "person_1": "",
        "category_3": "Bahnkosten",
        "person_3": "Kegelbahn Selbsttest",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /finance/monthly-bank-closing/csv-import (Zeilen übernehmen)", ok, f"Status {r.status_code}")

    with app.app_context():
        entries = CashbookEntry.query.filter_by(source_document_id=document_id).all()
        booked_indexes = {e.source_row_index for e in entries}

        check("Zeile 1 (kein Treffer, bewusst ausgewählt) wurde gebucht", 1 in booked_indexes)
        check("Zeile 2 (nur vermutet, NICHT ausgewählt) wurde NICHT gebucht", 2 not in booked_indexes)
        check("Zeile 3 (Ausgabe) wurde gebucht", 3 in booked_indexes)
        check("Zeile 4 (ungültiger Betrag) wurde trotz Auswahl NICHT gebucht", 4 not in booked_indexes)
        check("Zeile 5 (gesperrtes Jahr 2020) wurde trotz Auswahl NICHT gebucht", 5 not in booked_indexes)

        entry3 = next((e for e in entries if e.source_row_index == 3), None)
        check(
            "Zeile 3 korrekt als Bank-Ausgabe gebucht (Betrag/Konto/Richtung)",
            entry3 is not None and entry3.direction == "expense" and entry3.account == "bank" and entry3.amount_cents == 4500,
        )

        rule = CsvImportRule.query.filter(CsvImportRule.learning_key.like(f"%{marker}%KEGELBAHN%")).first()
        check("Lerneffekt: Regel für Zeile 3 wurde gespeichert (Kategorie+Person)", rule is not None and rule.category == "Bahnkosten" and rule.person == "Kegelbahn Selbsttest")

        relearned = suggest_for_row("Dauerauftrag", f"{marker} Miete Kegelbahn Halle Re-Nr 000999", -4500)
        check(
            "Gelernte Regel wird bei abweichender Belegnummer als 'gelernt' vorgeschlagen",
            relearned["confidence"] == "learned" and relearned["category"] == "Bahnkosten" and relearned["person"] == "Kegelbahn Selbsttest",
            str(relearned),
        )

        transactions = AccountTransaction.query.filter_by(category="csv_import").filter(
            AccountTransaction.booking_date.in_([datetime(test_year, 1, 1).date(), datetime(test_year, 1, 3).date()])
        ).all()
        check("AccountTransaction je gebuchter CSV-Zeile angelegt", len(transactions) == 2, f"gefunden: {len(transactions)}")

    # Erneuter Aufruf der Review-Seite: bereits übernommene Zeile ist markiert.
    r = client.get(f"/finance/monthly-bank-closing/csv-import?month={month_value}")
    check("Bereits übernommene Zeile wird als solche markiert", "bereits übernommen" in r.data.decode("utf-8"))

    # Kassenprüfer (Rolle "auditor") dürfen die Review-Seite laut @role_required
    # aufrufen - das globale Auditor-Lesemodus-Skript in base.html blendet aber
    # jedes <form method="post"> clientseitig komplett aus. Die Review-Tabelle
    # rendert für sie deshalb bewusst in einem <div> statt <form> (siehe
    # Template). Hier direkt am servergenerierten HTML geprüft, ohne echten
    # Browser/JS.
    with app.app_context():
        auditor = User.query.filter_by(role="auditor", active=True).first()
        admin_for_restore = User.query.filter_by(role="admin", active=True).first()
    if not auditor:
        check("Kassenprüfer-Testbenutzer für Sichtbarkeits-Check gefunden", False, "keine aktive Rolle 'auditor' in der Demo-Datenbank gefunden")
    else:
        # Bewusst derselbe Client (nicht ein zweiter app.test_client()): verschachtelte
        # test_client()-Instanzen teilen sich denselben Flask-Kontext-Stack und können
        # sich gegenseitig die Session "stehlen" (führte hier zu einem Testartefakt -
        # der Prüfer erschien als admin authentifiziert, obwohl seine Session korrekt
        # gesetzt war). Stattdessen: Session desselben Clients kurz umschalten, danach
        # zurück auf admin, damit die nachfolgenden Prüfungen unverändert weiterlaufen.
        with client.session_transaction() as sess:
            fake_login(sess, auditor.id)
            sess["_fresh"] = True
        r = client.get(f"/finance/monthly-bank-closing/csv-import?month={month_value}")
        body = r.data.decode("utf-8")
        check("Kassenprüfer: Review-Seite lädt (Status 200)", r.status_code == 200)
        check(
            "Kassenprüfer: Review-Tabelle steckt in einem <div>, nicht in einem <form> (würde sonst clientseitig komplett ausgeblendet)",
            '<div id="csvImportForm">' in body and '<form method="post" id="csvImportForm">' not in body,
        )
        check("Kassenprüfer: sieht die gebuchte Kategorie 'Bahnkosten' trotzdem im Klartext", "Bahnkosten" in body)
        with client.session_transaction() as sess:
            fake_login(sess, admin_for_restore.id)
            sess["_fresh"] = True

    # Idempotenz: erneutes Übernehmen derselben Zeile darf nicht doppelt buchen.
    client.post("/finance/monthly-bank-closing/csv-import", data={
        "month": month_value, "take": ["1"], "category_1": "Sonstige Einnahme",
    }, follow_redirects=True)
    with app.app_context():
        count_row1 = CashbookEntry.query.filter_by(source_document_id=document_id, source_row_index=1).count()
        check("Erneutes Übernehmen derselben Zeile bucht nicht doppelt (Idempotenz)", count_row1 == 1, f"gefunden: {count_row1}")

    # Ein doppelt übermittelter "take"-Wert innerhalb *eines* Requests (z. B. durch
    # eine manipulierte Anfrage, da das deaktivierte Checkbox-Attribut clientseitig
    # keinen echten Schutz bietet) darf dieselbe, bisher nicht gebuchte Zeile 2
    # trotzdem nur einmal buchen.
    client.post("/finance/monthly-bank-closing/csv-import", data={
        "month": month_value, "take": ["2", "2"],
        "category_2": "Mitgliedsbeitrag", "person_2": member_display_name,
    }, follow_redirects=True)
    with app.app_context():
        count_row2 = CashbookEntry.query.filter_by(source_document_id=document_id, source_row_index=2).count()
        check("Doppelter 'take'-Wert im selben Request bucht nicht doppelt", count_row2 == 1, f"gefunden: {count_row2}")

    # Eine stornierte CSV-Buchung (is_void) muss wieder zur Übernahme angeboten
    # werden - sonst bliebe eine korrigierte Zeile für immer gesperrt, obwohl sie
    # tatsächlich nicht mehr in der Kasse steht.
    with app.app_context():
        entry_row2 = CashbookEntry.query.filter_by(source_document_id=document_id, source_row_index=2).first()
        entry_row2.is_void = True
        db.session.commit()

        from routes.monthly_contributions import build_csv_import_review_rows
        document_obj = db.session.get(Document, document_id)
        _, rows_after_void = build_csv_import_review_rows(document_obj)
        row2_after_void = next((r for r in rows_after_void if r["index"] == 2), None)
        check(
            "Stornierte Zeile gilt wieder als nicht übernommen und kann erneut ausgewählt werden",
            row2_after_void is not None and row2_after_void["already_imported"] is False,
        )

    client.post("/finance/monthly-bank-closing/csv-import", data={
        "month": month_value, "take": ["2"],
        "category_2": "Mitgliedsbeitrag", "person_2": member_display_name,
    }, follow_redirects=True)
    with app.app_context():
        active_row2_count = CashbookEntry.query.filter_by(
            source_document_id=document_id, source_row_index=2, is_void=False
        ).count()
        check(
            "Nach Stornierung erneut übernommene Zeile legt genau eine neue aktive Buchung an",
            active_row2_count == 1, f"gefunden: {active_row2_count}",
        )

    # PDF-Kontoauszug im Sparkassen-Stil: Regression - pdfplumber lieferte eine
    # einzige Tabellenzeile mit mehrzeiligen Zellen, die Auswertung fand 0 Zeilen.
    # Geprüft wird der Text-Parser mit synthetischem Seitentext (keine echten Daten).
    from services.pdf_import import _parse_statement_text
    pdf_rows = _parse_statement_text([
        "\n".join([
            "Datum Erläuterung Betrag EUR",
            "Kontostand am 30.09.2099, Auszug Nr. 9 100,00",
            "01.01.2099Überw.-Gutschrift 1.020,50",
            "Max Mustermann Kegelkasse Januar",
            "02.01.2099Lastschrift 45,00-",
            "Halle Kegelbahn",
            "Re-Nr 000555",
            "03.01.2099Abrechnung 03.01.2099 / Wert: 05.01.2099 1,70",
            "siehe Anlage Nr. 1",
            "Kontostand am 03.01.2099 um 20:05 Uhr 1.077,20",
            "Kreissparkasse Beispielstadt",
        ]),
    ], 5000)
    check("PDF-Text-Parser findet 3 Buchungen", len(pdf_rows) == 3, f"gefunden: {len(pdf_rows)}")
    if len(pdf_rows) == 3:
        check(
            "PDF-Text-Parser: Beträge und Vorzeichen",
            [r["amount_cents"] for r in pdf_rows] == [102050, -4500, 170],
            f"gefunden: {[r['amount_cents'] for r in pdf_rows]}",
        )
        check(
            "PDF-Text-Parser: Detailzeilen als Verwendungszweck, Seitenfuß nicht",
            pdf_rows[0]["purpose"] == "Max Mustermann Kegelkasse Januar"
            and pdf_rows[1]["purpose"] == "Halle Kegelbahn Re-Nr 000555"
            and pdf_rows[2]["purpose"] == "siehe Anlage Nr. 1",
            f"gefunden: {[r['purpose'] for r in pdf_rows]}",
        )
        check("PDF-Text-Parser: Datum als ISO", pdf_rows[0]["date"] == "2099-01-01", pdf_rows[0]["date"])

    # Zinsen: Kontoabschluss-Buchung der Bank ("Abrechnung … siehe Anlage" bzw.
    # "ABSCHLUSS") wird als Zinsen erkannt und als echte Zinsbuchung gebucht.
    from services.pdf_import import _parse_interest_breakdown
    from routes.interest import resolve_interest_breakdown
    from services.csv_import_matching import suggest_for_row as _suggest_for_row
    with app.app_context():
        for label, args, expected_cat in (
            ("PDF-Text", ("Abrechnung 30.10.2099 / Wert: 01.11.2099", "siehe Anlage Nr. 1", 170, ""), "Zinsen"),
            ("CSV ABSCHLUSS", ("ABSCHLUSS", "Abrechnung 30.10.2099 siehe Anlage", 170, ""), "Zinsen"),
            ("Belastung zum Abschluss nicht raten", ("ABSCHLUSS", "Abrechnung 30.10.2099 siehe Anlage", -500, ""), "Sonstige Ausgabe"),
        ):
            got = _suggest_for_row(args[0], args[1], args[2], args[3])
            check(f"Zinsen-Erkennung: {label}", got["category"] == expected_cat, f"{got['category']}")

    breakdown = _parse_interest_breakdown(["\n".join([
        "Rechnungsabschluss: Anlage 1",
        "Zinsen für Guthaben 2,31+",
        "Kapitalertragsteuer 0,58-",
        "Solidaritätszuschlag 0,03-",
        "Abrechnung 31.10.2099 1,70+",
    ])])
    check("Rechnungsabschluss: Brutto und Steuern werden gelesen",
          breakdown == {"gross_cents": 231, "capital_gains_tax_cents": 58, "solidarity_tax_cents": 3, "church_tax_cents": 0},
          f"{breakdown}")
    with app.app_context():
        resolved = resolve_interest_breakdown(170, breakdown)
        check("Zinsaufschlüsselung aus dem Auszug wird übernommen",
              resolved["source"] == "statement" and resolved["gross_cents"] == 231, f"{resolved}")
        resolved = resolve_interest_breakdown(170, {"gross_cents": 999, "capital_gains_tax_cents": 0,
                                                    "solidarity_tax_cents": 0, "church_tax_cents": 0})
        check("Nicht zum Netto passende Aufschlüsselung wird verworfen", resolved["source"] != "statement", f"{resolved}")
        resolved = resolve_interest_breakdown(170, None)
        check("Netto-Zinsen ergeben Brutto minus Steuern (rückgerechnet)",
              resolved["gross_cents"] - resolved["capital_gains_tax_cents"] - resolved["solidarity_tax_cents"]
              - resolved["church_tax_cents"] == 170, f"{resolved}")

    # Namenserkennung: Mitglieder mit gleichem Nachnamen dürfen sich nicht
    # gegenseitig als Treffer "mitziehen" (Regression: bei Empfänger "Max Muster"
    # wurde auch Anna Muster vorgeschlagen). Temporäre Testmitglieder.
    from services.csv_import_matching import suggest_for_row as _suggest_for_row, _norm
    check("Namensvergleich: Umlaut, ß und Akzent werden vereinheitlicht",
          _norm("Meßner LÜCKE Luecke Renè") == "messner luecke luecke rene", _norm("Meßner LÜCKE Luecke Renè"))

    with app.app_context():
        test_members = [
            Member(first_name="Selbsttesta", last_name="Nachnamentest", active=True),
            Member(first_name="Selbsttestb", last_name="Nachnamentest", active=True),
        ]
        db.session.add_all(test_members)
        db.session.commit()
        try:
            only_a = _suggest_for_row("GUTSCHR", "monatl. Beitrag", 2000, "Selbsttesta Nachnamentest")
            check("Namenserkennung: Vor- und Nachname trifft nur dieses Mitglied",
                  len(only_a["suggested_persons"]) == 1 and "Selbsttesta" in only_a["suggested_persons"][0],
                  f"{only_a['suggested_persons']}")
            both = _suggest_for_row("Überw.", "Selbsttesta und Selbsttestb Nachnamentest Beitrag", 2000, "")
            check("Namenserkennung: beide Vornamen genannt = beide Mitglieder",
                  len(both["suggested_persons"]) == 2, f"{both['suggested_persons']}")
            family = _suggest_for_row("Überw.", "Familie Nachnamentest Beitrag", 2000, "")
            check("Namenserkennung: nur gemeinsamer Nachname = alle Träger des Namens",
                  len(family["suggested_persons"]) == 2, f"{family['suggested_persons']}")
        finally:
            for test_member in test_members:
                db.session.delete(test_member)
            db.session.commit()

    # Betrag auf mehrere Mitglieder aufteilen (Prüftabelle "Buchungen prüfen"):
    # Aufteilungs-Hilfen und Validierung der Anteile (synthetische Werte).
    from werkzeug.datastructures import MultiDict
    from routes.monthly_contributions import split_amount_evenly, collect_booking_parts, member_person_options

    check("Aufteilung 40,00 € auf 2 = 20,00 + 20,00", split_amount_evenly(4000, 2) == [2000, 2000])
    check("Aufteilung 10,01 € auf 2: Rest-Cent an den ersten, Summe stimmt",
          split_amount_evenly(1001, 2) == [501, 500])
    check("Aufteilung 1,00 € auf 3 ergibt genau 1,00 €", sum(split_amount_evenly(100, 3)) == 100)

    parts, err = collect_booking_parts(MultiDict([
        ("person_9_1", "Anna Test"), ("amount_9_1", "25,00"),
        ("person_9_2", "Bernd Test"), ("amount_9_2", "15,00"),
    ]), 9, 4000)
    check("Anteile 25,00 + 15,00 von 40,00 € werden angenommen",
          err is None and parts == [("Anna Test", 2500), ("Bernd Test", 1500)], f"{parts} / {err}")

    parts, err = collect_booking_parts(MultiDict([
        ("person_9_1", "Anna Test"), ("amount_9_1", "20,00"),
        ("person_9_2", "Bernd Test"), ("amount_9_2", "10,00"),
    ]), 9, 4000)
    check("Anteile, die nicht die Summe ergeben, werden abgelehnt", parts is None and bool(err), f"{parts} / {err}")

    parts, err = collect_booking_parts(MultiDict([
        ("person_9_1", "Anna Test"), ("amount_9_1", "20,00"),
        ("person_9_2", ""), ("amount_9_2", "20,00"),
    ]), 9, 4000)
    check("Anteil ohne Person wird abgelehnt", parts is None and bool(err), f"{parts} / {err}")

    parts, err = collect_booking_parts(MultiDict([
        ("person_9_1", "__other__"), ("other_9_1", "Gast Meier"), ("amount_9_1", "1,00"),
    ]), 9, 4000)
    check("Ein Anteil: voller Betrag, 'Andere Person' nutzt den Freitext",
          err is None and parts == [("Gast Meier", 4000)], f"{parts} / {err}")

    parts, err = collect_booking_parts(MultiDict([("person_9", "Anna Test")]), 9, 4000)
    check("Altes Feld person_<zeile> gilt weiterhin als ein Anteil",
          err is None and parts == [("Anna Test", 4000)], f"{parts} / {err}")

    with app.app_context():
        options = member_person_options()
        first_names = [name.split(" ")[0].lower() for name in options]
        check("Personen-Dropdown: aktive Mitglieder alphabetisch nach Vorname",
              first_names == sorted(first_names), f"{options[:5]}")

    # Auswahl CSV/PDF ("Auswahl übernehmen"): Regression - das frühere leere
    # Hidden-Feld "statement_type" überlagerte die Radio-Auswahl, die Wahl wurde
    # nie gespeichert. Die Auswahl darf außerdem nichts buchen.
    with app.app_context():
        pdf_document = Document(
            title="Selbsttest Kontoauszug PDF",
            category="Kontoauszug PDF",
            document_date=datetime(test_year, test_month, 1).date(),
            description="Automatischer Selbsttest - bitte ignorieren",
            original_filename="selftest.pdf",
            stored_filename="selftest_csv_import_missing.pdf",
            mime_type="application/pdf",
            file_size=0,
        )
        db.session.add(pdf_document)
        db.session.commit()
        pdf_document_id = pdf_document.id
        entries_before = CashbookEntry.query.count()

    pref_key = f"statement_pref_{test_year}_{test_month}"
    for choice in ("pdf", "csv"):
        client.post(
            f"/finance/monthly-bank-closing/csv-import?month={month_value}",
            data={"action": "select_statement", "statement_type": choice},
            follow_redirects=True,
        )
        with client.session_transaction() as flask_session:
            stored_choice = flask_session.get(pref_key)
        check(f"Auswahl '{choice}' im Kontoauszug-Import wird gespeichert", stored_choice == choice, f"gespeichert: {stored_choice!r}")
    with app.app_context():
        check(
            "Auswahl CSV/PDF bucht nichts",
            CashbookEntry.query.count() == entries_before,
        )
        Document.query.filter_by(id=pdf_document_id).delete(synchronize_session=False)
        db.session.commit()

    # Aufräumen.
    with app.app_context():
        _cleanup_csv_import_selftest(marker, test_year, test_month)
        if created_closing_2020:
            AnnualClosing.query.filter_by(year=2020).delete(synchronize_session=False)
        db.session.commit()
        if target.exists():
            target.unlink()
        check(
            "Selbsttest-Daten (CSV-Import) aufgeräumt",
            CashbookEntry.query.filter_by(source_document_id=document_id).count() == 0
            and Document.query.filter_by(id=document_id).count() == 0
            and db.session.get(Member, member_id) is None
            and MonthlyContributionBatch.query.filter_by(year=test_year, month=test_month).count() == 0,
        )


def check_event_view_no_side_effects(client):
    """T5: Das bloße Ansehen eines Kegelabends legt Teilnehmer nur für einen OFFENEN Abend an
    (Fallback), nie für abgeschlossene Abende und nie für die Leserolle 'auditor'."""
    from datetime import date
    from models import Member, EventEditLock

    marker = "SELBSTTEST-T5"
    with app.app_context():
        admin = User.query.filter_by(role="admin", active=True).first()
        auditor = User.query.filter_by(role="auditor", active=True).first()
        member_count = Member.query.filter_by(active=True).count()
        events = {
            "closed": BowlingEvent(event_date=date(2097, 1, 1), lane_cost_cents=0, status="closed", note=marker),
            "open_auditor": BowlingEvent(event_date=date(2097, 1, 2), lane_cost_cents=0, status="open", note=marker),
            "open_admin": BowlingEvent(event_date=date(2097, 1, 3), lane_cost_cents=0, status="open", note=marker),
        }
        db.session.add_all(events.values())
        db.session.commit()
        ids = {key: ev.id for key, ev in events.items()}
        admin_id = admin.id
        auditor_id = auditor.id if auditor else None

    def open_as(user_id, event_id):
        with client.session_transaction() as sess:
            fake_login(sess, user_id)
            sess["_fresh"] = True
        return client.get(f"/events/{event_id}")

    def participant_count(event_id):
        with app.app_context():
            return EventParticipant.query.filter_by(event_id=event_id).count()

    r = open_as(admin_id, ids["closed"])
    check("T5: abgeschlossener Abend ohne Teilnehmer wird beim Ansehen lesbar geöffnet", r.status_code == 200, f"Status {r.status_code}")
    check("T5: abgeschlossener Abend bekommt beim Ansehen KEINE Teilnehmer", participant_count(ids["closed"]) == 0, f"{participant_count(ids['closed'])} Teilnehmer")

    if auditor_id:
        r = open_as(auditor_id, ids["open_auditor"])
        check("T5: Kassenprüfer sieht offenen Abend (Status 200)", r.status_code == 200, f"Status {r.status_code}")
        check("T5: Kassenprüfer-Ansicht legt KEINE Teilnehmer an", participant_count(ids["open_auditor"]) == 0, f"{participant_count(ids['open_auditor'])} Teilnehmer")
    else:
        check("T5: Kassenprüfer-Testbenutzer gefunden", False, "keine aktive Rolle 'auditor' in der Demo-Datenbank")

    r = open_as(admin_id, ids["open_admin"])
    got = participant_count(ids["open_admin"])
    check("T5: offener Abend ohne Teilnehmer bekommt sie für Admin weiterhin (Fallback)", r.status_code == 200 and got == member_count and got > 0, f"Status {r.status_code}, {got} von {member_count}")

    with client.session_transaction() as sess:
        fake_login(sess, admin_id)
        sess["_fresh"] = True

    with app.app_context():
        for event_id in ids.values():
            EventEditLock.query.filter_by(event_id=event_id).delete(synchronize_session=False)
            EventParticipant.query.filter_by(event_id=event_id).delete(synchronize_session=False)
        BowlingEvent.query.filter(BowlingEvent.id.in_(list(ids.values()))).delete(synchronize_session=False)
        db.session.commit()
        rest = BowlingEvent.query.filter_by(note=marker).count()
    check("Selbsttest-Daten (T5) aufgeräumt", rest == 0, f"{rest} Reste")


def check_penalty_payment_void(client):
    """F11: Storno einer automatischen 'Barzahlung Strafen' im Kassenbuch bucht das Strafkonto zurück.

    Drei Fälle: (1) verknüpfte Buchung -> Strafkonto wird zurückgebucht, (2) alte, nicht
    verknüpfte Buchung -> kein Rückbuchen, aber deutlicher Warnhinweis, (3) verknüpfte
    Buchung, deren Zielbuchung nicht mehr passt -> kein Rückbuchen, Warnhinweis."""
    from datetime import date
    from models import Member, CashbookEntry, AccountTransaction, MemberPenaltyTransaction
    from routes.penalty_balances import member_penalty_balance

    marker = "SELBSTTEST-F11"
    today = date.today()
    entry_ids = {}

    with app.app_context():
        member = Member(first_name=marker, last_name="Storno", active=False, joined_at=today)
        db.session.add(member)
        db.session.flush()
        member_id = member.id

        def make(amount, linked, tx_amount=None, key=""):
            tx = MemberPenaltyTransaction(
                member_id=member_id, category="cash_payment",
                amount_cents=-(tx_amount if tx_amount is not None else amount),
                booking_date=today, description=f"{marker} {key}",
            )
            db.session.add(tx)
            db.session.flush()
            db.session.add(AccountTransaction(
                account="cash", category="event_cash_payment", amount_cents=amount,
                booking_date=today, description=f"{marker} {key}",
            ))
            entry = CashbookEntry(
                booking_date=today, direction="income", account="cash", amount_cents=amount,
                category="Barzahlung Strafen", person=marker, reason=f"{marker} {key}",
                note=f"Automatisch aus Kegelabend-Abrechnung: {marker}",
                penalty_transaction_id=tx.id if linked else None,
            )
            db.session.add(entry)
            db.session.flush()
            entry_ids[key] = entry.id

        make(500, True, key="verknuepft")
        make(300, False, key="alt")
        make(200, True, tx_amount=999, key="abweichend")
        db.session.commit()
        balance_start = member_penalty_balance(member_id)

    def void(key):
        r = client.post(f"/cashbook/{entry_ids[key]}/void", data={"void_reason": "Automatischer Selbsttest"}, follow_redirects=True)
        return r, r.get_data(as_text=True)

    r, html = void("verknuepft")
    with app.app_context():
        balance_1 = member_penalty_balance(member_id)
        void_rows = MemberPenaltyTransaction.query.filter_by(member_id=member_id, category="cash_payment_void").all()
    check("Storno (verknüpft): Route ok", r.status_code == 200 and "Internal Server" not in html, f"Status {r.status_code}")
    check("Storno (verknüpft): Strafkonto um 5,00 € zurückgebucht", balance_1 == balance_start + 500 and len(void_rows) == 1 and void_rows[0].amount_cents == 500, f"Saldo {balance_start} -> {balance_1}")
    check("Storno (verknüpft): Erfolgshinweis sichtbar", "Strafkonto des Mitglieds wurde entsprechend zurückgebucht" in html)

    r, html = void("alt")
    with app.app_context():
        balance_2 = member_penalty_balance(member_id)
    check("Storno (alt, nicht verknüpft): Strafkonto unverändert", balance_2 == balance_1, f"Saldo {balance_1} -> {balance_2}")
    check("Storno (alt, nicht verknüpft): Warnhinweis sichtbar", "NICHT automatisch zurückgebucht" in html)

    r, html = void("abweichend")
    with app.app_context():
        balance_3 = member_penalty_balance(member_id)
        void_count = MemberPenaltyTransaction.query.filter_by(member_id=member_id, category="cash_payment_void").count()
    check("Storno (Zielbuchung passt nicht): keine Rückbuchung", balance_3 == balance_2 and void_count == 1, f"Saldo {balance_2} -> {balance_3}, Rückbuchungen {void_count}")
    check("Storno (Zielbuchung passt nicht): Warnhinweis sichtbar", "passt nicht mehr" in html)

    with app.app_context():
        ids = list(entry_ids.values())
        AuditLog.query.filter(AuditLog.object_type == "CashbookEntry", AuditLog.object_id.in_(ids), AuditLog.action == "cashbook_entry_voided").delete(synchronize_session=False)
        AccountTransaction.query.filter(AccountTransaction.description.like(f"%{marker}%")).delete(synchronize_session=False)
        AccountTransaction.query.filter(AccountTransaction.description.like("Storno Kassenbuch #%: Automatischer Selbsttest")).filter(AccountTransaction.category == "cashbook_void").delete(synchronize_session=False)
        MemberPenaltyTransaction.query.filter_by(member_id=member_id).delete(synchronize_session=False)
        CashbookEntry.query.filter(CashbookEntry.id.in_(ids)).delete(synchronize_session=False)
        Member.query.filter_by(id=member_id).delete(synchronize_session=False)
        db.session.commit()
        rest = CashbookEntry.query.filter(CashbookEntry.id.in_(ids)).count() + MemberPenaltyTransaction.query.filter_by(member_id=member_id).count()
    check("Selbsttest-Daten (Storno/Strafkonto) aufgeräumt", rest == 0, f"{rest} Reste")


def check_ranking_ties(client):
    """Rang mit geteiltem Platz bei Gleichstand (1,1,1,4 statt 1,2,3,4) für Pumpen-/
    Kränze-/Fehltage-Ranglisten, sowohl auf der persönlichen Dashboard-Karte als auch
    auf /reports."""
    from routes.reports import _tie_ranks, competition_rank

    rows = [
        {"member_id": 101, "total": 10},
        {"member_id": 102, "total": 8},
        {"member_id": 103, "total": 8},
        {"member_id": 104, "total": 8},
        {"member_id": 105, "total": 3},
    ]
    ranks = _tie_ranks(rows)
    check("Gleichstand: geteilter Platz (1,2,2,2,5)", ranks == [1, 2, 2, 2, 5], f"{ranks}")
    check("Gleichstand: competition_rank für einzelnes Mitglied", competition_rank(rows, 103) == 2, f"{competition_rank(rows, 103)}")
    check("Gleichstand: competition_rank für unbekanntes Mitglied ist None", competition_rank(rows, 999) is None)
    check("Gleichstand: leere Liste liefert leere Ranganzahl", _tie_ranks([]) == [])


def check_excused_participant_penalty_excluded(client):
    """Zählstrafen (Pumpen/Kränze) eines nachträglich auf entschuldigt/unentschuldigt
    gesetzten Teilnehmers dürfen nicht in die Ranglisten-Zählung einfließen, auch wenn
    im Formular (wie im Browser durch das reine Ausblenden per CSS) noch eine alte,
    von 'anwesend' stammende Anzahl gespeichert ist. Das Geld war schon vorher sicher
    (participant_base_penalty_cents gibt für nicht-anwesende Teilnehmer sofort 0 zurück)."""
    from datetime import date
    from models import Member, PenaltyType, ParticipantPenalty
    from routes.reports import build_count_stat_rows
    from routes.events import participant_base_penalty_cents

    marker = "SELBSTTEST-D7"
    test_year = 2097

    with app.app_context():
        pump_type = PenaltyType.query.filter_by(key="penalty_pump").first()
        if not pump_type:
            check("D7-Test: Strafart 'penalty_pump' gefunden", False, "keine Strafart mit key=penalty_pump in der Demo-Datenbank")
            return

        member = Member(first_name=marker, last_name="Fehlend", active=False, joined_at=date(test_year, 1, 1))
        db.session.add(member)
        event = BowlingEvent(event_date=date(test_year, 1, 5), lane_cost_cents=0, status="closed", note=marker)
        db.session.add(event)
        db.session.flush()

        participant = EventParticipant(event_id=event.id, member_id=member.id, status="present")
        db.session.add(participant)
        db.session.flush()

        penalty = ParticipantPenalty(participant_id=participant.id, penalty_type_id=pump_type.id, quantity=3, amount_cents=0)
        db.session.add(penalty)
        db.session.commit()

        # Nachträglich als entschuldigt fehlend markiert - die Anzahl 3 bleibt stehen,
        # genau wie es das reine display:none im Formular beim Absenden tun würde.
        participant.status = "excused"
        db.session.commit()

        member_id = member.id
        event_id = event.id
        participant_id = participant.id

        money = participant_base_penalty_cents(participant)
        check("D7: Geld für entschuldigt fehlenden Teilnehmer bleibt 0", money == 0, f"{money} Cent")

        pump_rows = build_count_stat_rows(test_year, "penalty_pump")
        in_ranking = any(row["member_id"] == member_id for row in pump_rows)
        check("D7: entschuldigt fehlender Teilnehmer nicht in der Pumpen-Rangliste", not in_ranking, f"pump_rows={pump_rows}")

        ParticipantPenalty.query.filter_by(id=penalty.id).delete(synchronize_session=False)
        EventParticipant.query.filter_by(id=participant_id).delete(synchronize_session=False)
        BowlingEvent.query.filter_by(id=event_id).delete(synchronize_session=False)
        Member.query.filter_by(id=member_id).delete(synchronize_session=False)
        db.session.commit()
        rest = Member.query.filter_by(first_name=marker).count() + BowlingEvent.query.filter_by(note=marker).count()
    check("Selbsttest-Daten (D7) aufgeräumt", rest == 0, f"{rest} Reste")


def check_guest_penalty_policy(client):
    """Gast-Regel (zahlt der Gast neben der Gastgebühr auch die Strafen?): wird im selben
    Formular wie die Euro-Werte angelegt, wirkt sich auf die Berechnung aus, und bei
    gleichem Gültigkeitsdatum gewinnt der zuletzt angelegte Eintrag (zuvor entschied
    bei Gleichstand ein beliebiger Eintrag - "Nein" blieb wirkungslos)."""
    from datetime import date
    from models import AuditLog, GuestPenaltyPolicy, RateSetting, PenaltyType, ParticipantPenalty
    from app import guest_penalties_charged, current_rate_cents
    from routes.events import participant_penalty_cents, participant_base_penalty_cents
    from routes.finance_settings import GUEST_PENALTY_KEY

    marker = "SELBSTTEST-GAST"
    test_day = date(2098, 1, 1)
    check_day = date(2098, 6, 1)

    def post_policy(choice):
        return client.post("/settings/rates/new", data={
            "key": GUEST_PENALTY_KEY,
            "charge_penalties": choice,
            "valid_from": test_day.isoformat(),
            "note": marker,
        }, follow_redirects=True)

    def policy_count():
        with app.app_context():
            return GuestPenaltyPolicy.query.filter_by(valid_from=test_day).count()

    r = client.get("/settings/rates/new")
    check(
        "Gast-Regel: 'Neuen Wert anlegen' bietet sie zur Auswahl an (Ja/Nein statt Betrag)",
        r.status_code == 200 and GUEST_PENALTY_KEY.encode() in r.data and "Nein, nur die feste Gastgebühr".encode() in r.data,
    )

    with app.app_context():
        before_any_rule = guest_penalties_charged(date(1990, 1, 1))
    check("Gast-Regel: ohne gültige Regel gilt das bisherige Verhalten (Gast zahlt Strafen)", before_any_rule is True)

    post_policy("1")
    post_policy("0")
    check("Gast-Regel: zwei Einträge über das Formular angelegt", policy_count() == 2, f"{policy_count()} Einträge")
    with app.app_context():
        charged = guest_penalties_charged(check_day)
    check("Gast-Regel: bei gleichem Datum gilt der zuletzt angelegte Eintrag ('Nein')", charged is False, f"{charged}")

    post_policy("vielleicht")
    check("Gast-Regel: ungültige Auswahl legt nichts an", policy_count() == 2, f"{policy_count()} Einträge")

    with app.app_context():
        pump_type = PenaltyType.query.filter_by(key="penalty_pump").first()
        if not pump_type:
            check("Gast-Regel: Strafart 'penalty_pump' gefunden", False, "keine Strafart mit key=penalty_pump in der Demo-Datenbank")
        else:
            event = BowlingEvent(event_date=check_day, lane_cost_cents=0, status="closed", note=marker)
            db.session.add(event)
            db.session.flush()
            guest = EventParticipant(event_id=event.id, member_id=None, guest_name=marker, status="guest")
            db.session.add(guest)
            db.session.flush()
            db.session.add(ParticipantPenalty(participant_id=guest.id, penalty_type_id=pump_type.id, quantity=3, amount_cents=0))
            db.session.commit()

            guest_fee = current_rate_cents("guest_fee", check_day)
            base = participant_base_penalty_cents(guest)
            check("Gast-Regel: Testgast hat Strafen (sonst wäre die Prüfung wertlos)", base > 0, f"{base} Cent")
            check(
                "Gast-Regel 'Nein': Gast zahlt nur die feste Gastgebühr",
                participant_penalty_cents(guest, check_day) == guest_fee,
                f"{participant_penalty_cents(guest, check_day)} statt {guest_fee} Cent",
            )

    post_policy("1")
    with app.app_context():
        guest = EventParticipant.query.filter_by(guest_name=marker).first()
        if guest:
            guest_fee = current_rate_cents("guest_fee", check_day)
            base = participant_base_penalty_cents(guest)
            check("Gast-Regel: neuerer Eintrag 'Ja' überstimmt 'Nein' bei gleichem Datum", guest_penalties_charged(check_day) is True)
            check(
                "Gast-Regel 'Ja': Gast zahlt Gastgebühr plus Strafen",
                participant_penalty_cents(guest, check_day) == guest_fee + base,
                f"{participant_penalty_cents(guest, check_day)} statt {guest_fee + base} Cent",
            )

    # Gleiche Logik für die Euro-Werte: zwei Werte mit gleichem Datum, der neuere gilt.
    for amount in ("7,00", "9,00"):
        client.post("/settings/rates/new", data={
            "key": "guest_fee", "amount": amount, "valid_from": test_day.isoformat(), "note": marker,
        }, follow_redirects=True)
    with app.app_context():
        fee = current_rate_cents("guest_fee", check_day)
    check("Euro-Wert: bei gleichem Datum gilt der zuletzt angelegte Eintrag (9,00 €)", fee == 900, f"{fee} Cent")

    with app.app_context():
        ParticipantPenalty.query.filter(ParticipantPenalty.participant_id.in_(
            db.session.query(EventParticipant.id).filter_by(guest_name=marker)
        )).delete(synchronize_session=False)
        EventParticipant.query.filter_by(guest_name=marker).delete(synchronize_session=False)
        BowlingEvent.query.filter_by(note=marker).delete(synchronize_session=False)
        GuestPenaltyPolicy.query.filter_by(valid_from=test_day).delete(synchronize_session=False)
        RateSetting.query.filter_by(valid_from=test_day).delete(synchronize_session=False)
        AuditLog.query.filter(AuditLog.category == "settings", AuditLog.new_value.like("%2098-01-01%")).delete(synchronize_session=False)
        db.session.commit()
        rest = (
            GuestPenaltyPolicy.query.filter_by(valid_from=test_day).count()
            + RateSetting.query.filter_by(valid_from=test_day).count()
            + EventParticipant.query.filter_by(guest_name=marker).count()
            + BowlingEvent.query.filter_by(note=marker).count()
        )
    check("Selbsttest-Daten (Gast-Regel) aufgeräumt", rest == 0, f"{rest} Reste")


def check_settings_card_order(client):
    """Reihenfolge der Karten auf /settings/rates: Gastgebühr und die Gast-Regel stehen
    zwischen 'Fehlen unentschuldigt' und 'Bahnkosten Standard' (erst Gastgebühr, dann Regel)."""
    html = client.get("/settings/rates").get_data(as_text=True)
    labels = [
        "Monatsbeitrag", "Fehlen entschuldigt", "Fehlen unentschuldigt",
        "Gastgebühr", "Gast: Strafen zusätzlich zur Gastgebühr?", "Bahnkosten Standard",
    ]
    positions = [html.find(f"<strong>{label}</strong>") for label in labels]
    check("Grundeinstellungen: alle sechs Karten vorhanden", all(p >= 0 for p in positions), f"{positions}")
    check(
        "Grundeinstellungen: Reihenfolge Monatsbeitrag, Fehlen (2x), Gastgebühr, Gast-Regel, Bahnkosten",
        all(p >= 0 for p in positions) and positions == sorted(positions),
        f"{positions}",
    )


def check_guest_cashbook_marking(client):
    """Barzahlung eines Gastkeglers wird im Kassenbuch als 'Gastkegler' kenntlich gemacht
    (Person, Grund, Notiz sowie Kontobuchung), die eines Mitglieds bleibt unverändert. Das
    Storno eines Gast-Eintrags zeigt keinen irreführenden 'Strafkonto nicht zurückgebucht'-
    Hinweis (Gäste haben kein Strafkonto). Der Ablauf läuft über die echte Abrechnung."""
    from datetime import date
    from models import (
        AccountTransaction, CashbookEntry, Member, MemberPenaltyTransaction,
        ParticipantPenalty, PenaltyType,
    )
    from routes.events import participant_penalty_cents

    marker = "SELBSTTEST-GASTKASSE"
    event_day = date(2098, 6, 1)
    void_reason = "Selbsttest-Gastkegler"

    with app.app_context():
        pump_type = PenaltyType.query.filter_by(key="penalty_pump").first()
        if not pump_type:
            check("Gast-Kassenbuch: Strafart 'penalty_pump' gefunden", False, "keine Strafart mit key=penalty_pump in der Demo-Datenbank")
            return

        member = Member(first_name=marker, last_name="Mitglied", active=False, joined_at=event_day)
        db.session.add(member)
        event = BowlingEvent(event_date=event_day, lane_cost_cents=0, status="settlement", note=marker)
        db.session.add(event)
        db.session.flush()

        member_part = EventParticipant(event_id=event.id, member_id=member.id, status="present")
        guest_part = EventParticipant(event_id=event.id, member_id=None, guest_name=marker, status="guest")
        db.session.add_all([member_part, guest_part])
        db.session.flush()
        for part in (member_part, guest_part):
            db.session.add(ParticipantPenalty(participant_id=part.id, penalty_type_id=pump_type.id, quantity=2, amount_cents=0))
        db.session.commit()

        from routes.events import event_average_present_penalty_cents
        average = event_average_present_penalty_cents(event)
        member_due = participant_penalty_cents(member_part, event_day, average)
        guest_due = participant_penalty_cents(guest_part, event_day, average)
        ids = {"event": event.id, "member": member.id, "member_part": member_part.id, "guest_part": guest_part.id}

    def euro(cents):
        return f"{cents / 100:.2f}".replace(".", ",")

    check("Gast-Kassenbuch: Mitglied und Gast haben etwas zu zahlen (sonst wäre die Prüfung wertlos)", member_due > 0 and guest_due > 0, f"Mitglied {member_due}, Gast {guest_due}")

    r = client.post(f"/events/{ids['event']}", data={
        "action": "save_settlement",
        f"paid_{ids['member_part']}": euro(member_due),
        f"paid_{ids['guest_part']}": euro(guest_due),
    }, follow_redirects=True)
    check("Gast-Kassenbuch: Abrechnung verbuchen ok", r.status_code == 200 and "Internal Server" not in r.get_data(as_text=True), f"Status {r.status_code}")

    with app.app_context():
        entries = CashbookEntry.query.filter(CashbookEntry.note.like(f"%Kegelabend #{ids['event']} %")).all()
        guest_entry = next((e for e in entries if marker in (e.person or "") and "Mitglied" not in (e.person or "")), None)
        member_entry = next((e for e in entries if "Mitglied" in (e.person or "")), None)
        guest_tx = AccountTransaction.query.filter(AccountTransaction.description.like(f"%Gastkegler%Kegelabend #{ids['event']} %")).count()

        check("Gast-Kassenbuch: Eintrag für den Gast angelegt", guest_entry is not None and guest_entry.amount_cents == guest_due, f"{len(entries)} Einträge")
        if guest_entry:
            check("Gast-Kassenbuch: Person enthält 'Gastkegler'", "(Gastkegler)" in (guest_entry.person or ""), f"{guest_entry.person!r}")
            check("Gast-Kassenbuch: Grund nennt 'Gastkegler'", "Gastkegler" in (guest_entry.reason or ""), f"{guest_entry.reason!r}")
            check("Gast-Kassenbuch: Notiz nennt 'Gastkegler', Anfang für Storno-Logik unverändert", (guest_entry.note or "").startswith("Automatisch aus Kegelabend-Abrechnung") and "Gastkegler" in (guest_entry.note or ""), f"{guest_entry.note!r}")
            check("Gast-Kassenbuch: Kategorie unverändert 'Barzahlung Strafen'", guest_entry.category == "Barzahlung Strafen", f"{guest_entry.category!r}")
        check("Gast-Kassenbuch: Kontobuchung nennt 'Gastkegler' und behält 'Kegelabend #ID'", guest_tx == 1, f"{guest_tx} Treffer")
        check("Gast-Kassenbuch: Mitglied bleibt unverändert (kein 'Gastkegler')", member_entry is not None and "Gastkegler" not in ((member_entry.person or "") + (member_entry.reason or "") + (member_entry.note or "")), f"{member_entry and (member_entry.person, member_entry.reason)}")
        guest_entry_id = guest_entry.id if guest_entry else None
        entry_ids = [e.id for e in entries]

    if guest_entry_id:
        r = client.post(f"/cashbook/{guest_entry_id}/void", data={"void_reason": void_reason}, follow_redirects=True)
        html = r.get_data(as_text=True)
        check("Gast-Kassenbuch: Storno ok, ohne irreführenden Strafkonto-Hinweis", r.status_code == 200 and "Internal Server" not in html and "NICHT automatisch zurückgebucht" not in html, f"Status {r.status_code}")

    with app.app_context():
        AuditLog.query.filter(
            ((AuditLog.object_type == "BowlingEvent") & (AuditLog.object_id == ids["event"]))
            | ((AuditLog.object_type == "CashbookEntry") & (AuditLog.object_id.in_(entry_ids)))
        ).delete(synchronize_session=False)
        AccountTransaction.query.filter(AccountTransaction.description.like(f"%Kegelabend #{ids['event']} %")).delete(synchronize_session=False)
        AccountTransaction.query.filter(AccountTransaction.category == "cashbook_void", AccountTransaction.description.like(f"Storno Kassenbuch #%: {void_reason}")).delete(synchronize_session=False)
        MemberPenaltyTransaction.query.filter_by(event_id=ids["event"]).delete(synchronize_session=False)
        CashbookEntry.query.filter(CashbookEntry.id.in_(entry_ids)).delete(synchronize_session=False)
        ParticipantPenalty.query.filter(ParticipantPenalty.participant_id.in_([ids["member_part"], ids["guest_part"]])).delete(synchronize_session=False)
        EventParticipant.query.filter_by(event_id=ids["event"]).delete(synchronize_session=False)
        BowlingEvent.query.filter_by(id=ids["event"]).delete(synchronize_session=False)
        Member.query.filter_by(id=ids["member"]).delete(synchronize_session=False)
        db.session.commit()
        rest = (
            CashbookEntry.query.filter(CashbookEntry.id.in_(entry_ids)).count()
            + BowlingEvent.query.filter_by(note=marker).count()
            + Member.query.filter_by(first_name=marker).count()
            + EventParticipant.query.filter_by(guest_name=marker).count()
        )
    check("Selbsttest-Daten (Gast-Kassenbuch) aufgeräumt", rest == 0, f"{rest} Reste")


def check_event_cashbook_reset(client):
    """K1/V1/V2: Neuabrechnen, Ausfallen und Löschen eines Kegelabends lassen keine
    Kassenbuch-Einträge doppelt oder als Waisen stehen. Kassenbuch-Summe (nicht storniert)
    und Kontostand der Barkasse bewegen sich immer gleich."""
    from datetime import date
    from models import (
        AccountTransaction, CashbookEntry, Document, Member, MemberPenaltyTransaction,
        ParticipantPenalty, PenaltyType,
    )
    from routes.cashbook import account_balance
    from routes.events import event_cashbook_entries

    marker = "SELBSTTEST-KASSENBUCH"
    event_day = date(2098, 7, 1)

    def cashbook_sum(event_id):
        with app.app_context():
            event = db.session.get(BowlingEvent, event_id)
            return sum(e.signed_amount_cents() for e in event_cashbook_entries(event)) if event else 0

    with app.app_context():
        pump_type = PenaltyType.query.filter_by(key="penalty_pump").first()
        if not pump_type:
            check("Kassenbuch-Neuabrechnung: Strafart gefunden", False, "keine Strafart penalty_pump")
            return
        member = Member(first_name=marker, last_name="Mitglied", active=False, joined_at=event_day)
        db.session.add(member)
        event = BowlingEvent(event_date=event_day, lane_cost_cents=0, status="settlement", note=marker)
        db.session.add(event)
        db.session.flush()
        part = EventParticipant(event_id=event.id, member_id=member.id, status="present")
        db.session.add(part)
        db.session.flush()
        db.session.add(ParticipantPenalty(participant_id=part.id, penalty_type_id=pump_type.id, quantity=2, amount_cents=0))
        db.session.commit()
        ids = {"event": event.id, "member": member.id, "part": part.id}
        start_balance = account_balance("cash")

    eid = ids["event"]

    def post(action, **fields):
        data = {"action": action, **fields}
        r = client.post(f"/events/{eid}", data=data, follow_redirects=True)
        return r.status_code == 200 and "Internal Server" not in r.get_data(as_text=True)

    def balance_delta():
        with app.app_context():
            return account_balance("cash") - start_balance

    def set_status(status):
        with app.app_context():
            db.session.get(BowlingEvent, eid).status = status
            db.session.commit()

    # 1. Abrechnung: 4,00 € bar, Bahnkosten 18,50 €
    ok = post("save_settlement", **{f"paid_{ids['part']}": "4,00"})
    ok = post("final_close", lane_cost="18,50") and ok
    check("Kassenbuch-Neuabrechnung: erste Abrechnung und Abschluss ok", ok)
    check("Kassenbuch-Neuabrechnung: Kassenbuch und Kontostand stimmen nach erster Abrechnung",
          cashbook_sum(eid) == balance_delta() == 400 - 1850, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")

    # Beleg an den Bahnkosten-Eintrag hängen
    with app.app_context():
        lane_entry = next(e for e in event_cashbook_entries(db.session.get(BowlingEvent, eid)) if e.category == "Bahnkosten")
        doc = Document(
            title=marker, category="Kegelbahn-Rechnung", document_date=event_day, original_filename="x.pdf",
            stored_filename=f"{marker}.pdf", mime_type="application/pdf", file_size=0, event_id=eid,
            cashbook_entry_id=lane_entry.id,
        )
        db.session.add(doc)
        db.session.commit()
        doc_id, old_lane_id = doc.id, lane_entry.id

    # 2. Wieder öffnen, neu abrechnen (6,00 € bar), erneut abschließen
    ok = post("reopen")
    set_status("settlement")
    ok = post("save_settlement", **{f"paid_{ids['part']}": "6,00"}) and ok
    with app.app_context():
        void_entries = [e for e in event_cashbook_entries(db.session.get(BowlingEvent, eid), include_void=True) if e.is_void]
        check("Kassenbuch-Neuabrechnung: alte Einträge storniert mit Grund", len(void_entries) == 2 and all(e.void_reason for e in void_entries), f"{len(void_entries)} storniert")
    check("Kassenbuch-Neuabrechnung: nach Neuabrechnung nur 6,00 € aktiv (Bahnkosten noch offen)",
          cashbook_sum(eid) == balance_delta() == 600, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")
    ok = post("final_close", lane_cost="18,50") and ok
    check("Kassenbuch-Neuabrechnung: Wiedereröffnen und erneuter Abschluss ok", ok)
    check("Kassenbuch-Neuabrechnung: keine doppelten Einträge, Kassenbuch gleich Kontostand",
          cashbook_sum(eid) == balance_delta() == 600 - 1850, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")
    with app.app_context():
        new_lane = next(e for e in event_cashbook_entries(db.session.get(BowlingEvent, eid)) if e.category == "Bahnkosten")
        check("Kassenbuch-Neuabrechnung: Beleg zeigt auf den neuen Bahnkosten-Eintrag",
              db.session.get(Document, doc_id).cashbook_entry_id == new_lane.id != old_lane_id)

    # 3. Von Hand stornierter Eintrag, danach neu abrechnen: Storno-Kontobewegung darf nicht übrig bleiben
    with app.app_context():
        pay_entry = next(e for e in event_cashbook_entries(db.session.get(BowlingEvent, eid)) if e.category == "Barzahlung Strafen")
        pay_id = pay_entry.id
    r = client.post(f"/cashbook/{pay_id}/void", data={"void_reason": "Selbsttest Handstorno"}, follow_redirects=True)
    check("Kassenbuch-Neuabrechnung: Handstorno ok", r.status_code == 200)
    ok = post("reopen")
    set_status("settlement")
    ok = post("save_settlement", **{f"paid_{ids['part']}": "5,00"}) and ok
    check("Kassenbuch-Neuabrechnung: nach Handstorno + Neuabrechnung stimmen Kassenbuch und Konto",
          cashbook_sum(eid) == balance_delta() == 500, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")

    # 4. Ausfallen lassen: nichts bleibt aktiv
    ok = post("reopen") and ok  # "Ausgefallen" ist nur bei einem offenen Abend möglich
    ok = post("cancel_event", cancel_reason="Selbsttest") and ok
    check("Kassenbuch-Ausfall: keine aktiven Einträge, Kontostand wie am Anfang",
          cashbook_sum(eid) == 0 and balance_delta() == 0, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")

    # 5. Löschen (Admin): auch hier keine aktiven Waisen
    set_status("settlement")
    ok = post("save_settlement", **{f"paid_{ids['part']}": "3,00"}) and ok
    check("Kassenbuch-Löschen: vor dem Löschen 3,00 € aktiv", cashbook_sum(eid) == balance_delta() == 300, f"Kassenbuch {cashbook_sum(eid)}, Konto {balance_delta()}")
    r = client.post(f"/events/{eid}/delete", follow_redirects=True)
    check("Kassenbuch-Löschen: Löschen ok", r.status_code == 200 and "Internal Server" not in r.get_data(as_text=True))
    with app.app_context():
        orphans = CashbookEntry.query.filter(
            CashbookEntry.note.like(f"Automatisch%Kegelabend #{eid} %"), CashbookEntry.is_void == False,  # noqa: E712
        ).count()
    check("Kassenbuch-Löschen: keine aktiven Kassenbuch-Waisen, Kontostand wie am Anfang", orphans == 0 and balance_delta() == 0, f"{orphans} Waisen, Konto {balance_delta()}")

    with app.app_context():
        AuditLog.query.filter(
            ((AuditLog.object_type == "BowlingEvent") & (AuditLog.object_id == eid))
            | ((AuditLog.object_type == "CashbookEntry") & (AuditLog.details.like(f"%Kegelabend #{eid} %")))
        ).delete(synchronize_session=False)
        old_ids = [e.id for e in CashbookEntry.query.filter(CashbookEntry.note.like(f"Automatisch%Kegelabend #{eid} %")).all()]
        Document.query.filter_by(id=doc_id).delete(synchronize_session=False)
        AccountTransaction.query.filter(AccountTransaction.description.like(f"%Kegelabend #{eid} %")).delete(synchronize_session=False)
        for old_id in old_ids:
            AccountTransaction.query.filter(AccountTransaction.description.like(f"Storno Kassenbuch #{old_id}:%")).delete(synchronize_session=False)
        MemberPenaltyTransaction.query.filter_by(event_id=eid).delete(synchronize_session=False)
        CashbookEntry.query.filter(CashbookEntry.id.in_(old_ids)).delete(synchronize_session=False)
        ParticipantPenalty.query.filter_by(participant_id=ids["part"]).delete(synchronize_session=False)
        EventParticipant.query.filter_by(event_id=eid).delete(synchronize_session=False)
        BowlingEvent.query.filter_by(id=eid).delete(synchronize_session=False)
        Member.query.filter_by(id=ids["member"]).delete(synchronize_session=False)
        db.session.commit()
        rest = (
            CashbookEntry.query.filter(CashbookEntry.id.in_(old_ids)).count()
            + BowlingEvent.query.filter_by(note=marker).count()
            + Member.query.filter_by(first_name=marker).count()
            + Document.query.filter_by(title=marker).count()
        )
    check("Selbsttest-Daten (Kassenbuch-Neuabrechnung) aufgeräumt", rest == 0 and balance_delta() == 0, f"{rest} Reste, Konto {balance_delta()}")


def check_annual_closing_cutoff(client):
    """K2: Der Jahresabschluss rechnet Kontostände und Strafkonten zum 31.12. des Jahres,
    nicht mit dem heutigen Stand (Buchungen des Folgejahres zählen nicht mit)."""
    from datetime import date
    from models import AccountTransaction, Member, MemberPenaltyTransaction
    from routes.annual_closings import annual_year_summary

    marker = "SELBSTTEST-STICHTAG"
    with app.app_context():
        member = Member(first_name=marker, last_name="Mitglied", active=False, joined_at=date(2097, 1, 1))
        db.session.add(member)
        db.session.flush()
        before = annual_year_summary(2098)
        db.session.add_all([
            AccountTransaction(account="bank", category="selbsttest", amount_cents=100_00, booking_date=date(2098, 12, 31), description=marker),
            AccountTransaction(account="bank", category="selbsttest", amount_cents=7_00, booking_date=date(2099, 1, 5), description=marker),
            AccountTransaction(account="cash", category="selbsttest", amount_cents=-3_00, booking_date=date(2099, 2, 1), description=marker),
            MemberPenaltyTransaction(member_id=member.id, category="penalty", amount_cents=5_00, booking_date=date(2098, 12, 30), description=marker),
            MemberPenaltyTransaction(member_id=member.id, category="penalty", amount_cents=9_00, booking_date=date(2099, 1, 2), description=marker),
        ])
        db.session.commit()
        after = annual_year_summary(2098)
        diff = lambda key: after[key] - before[key]
        check("Jahresabschluss-Stichtag: Bank zählt nur Buchungen bis 31.12.", diff("bank_balance_cents") == 100_00, f"Differenz {diff('bank_balance_cents')}")
        check("Jahresabschluss-Stichtag: Barkasse ignoriert Buchung im Folgejahr", diff("cash_balance_cents") == 0, f"Differenz {diff('cash_balance_cents')}")
        check("Jahresabschluss-Stichtag: Offene Strafen nur bis 31.12.", diff("open_penalties_cents") == 5_00, f"Differenz {diff('open_penalties_cents')}")

        AccountTransaction.query.filter_by(description=marker).delete(synchronize_session=False)
        MemberPenaltyTransaction.query.filter_by(description=marker).delete(synchronize_session=False)
        Member.query.filter_by(first_name=marker).delete(synchronize_session=False)
        db.session.commit()
        rest = AccountTransaction.query.filter_by(description=marker).count() + Member.query.filter_by(first_name=marker).count()
    check("Selbsttest-Daten (Jahresabschluss-Stichtag) aufgeräumt", rest == 0, f"{rest} Reste")


def check_web_security(admin_id):
    """Sicherheits-Grundpaket (Prüfbericht 2026-12-21, Schritt 3): Formulare nur von der eigenen
    Seite, Abmelden per POST, Sicherheits-Kopfzeilen, Cookie-Einstellungen, Größenlimit,
    Geheimschlüssel ohne Platzhalter, Mail-Anmeldung nur mit TLS. Läuft außerhalb des
    festhaltenden Test-Clients. Ändert keine Daten außer der Abmeldung des Test-Clients."""
    import tempfile
    from services import web_security
    from services.mail import send_system_mail
    import services.mail as mail_module

    def admin_client():
        c = app.test_client()
        with c.session_transaction() as sess:
            fake_login(sess, admin_id)
            sess["_fresh"] = True
        return c

    c = admin_client()
    # Harmlose ändernde Anfrage: Logout. Fremde Herkunft muss abgelehnt werden und darf nicht abmelden.
    r = c.post("/logout", headers={"Origin": "https://boese.example"})
    check("CSRF: Formular von fremder Seite (Origin) wird abgelehnt", r.status_code == 403, f"Status {r.status_code}")
    check("CSRF: abgelehnte Anfrage meldet nicht ab", c.get("/").status_code == 200)
    r = c.post("/logout", headers={"Referer": "https://boese.example/seite"})
    check("CSRF: fremde Herkunft nur per Referer wird abgelehnt", r.status_code == 403, f"Status {r.status_code}")
    r = c.post("/logout", headers={"Origin": "null"})
    check("CSRF: Origin „null“ wird abgelehnt", r.status_code == 403, f"Status {r.status_code}")
    r = c.post("/logout", headers={"Origin": "http://localhost.boese.example"})
    check("CSRF: ähnlich klingender fremder Host wird abgelehnt", r.status_code == 403, f"Status {r.status_code}")

    # Eigene Seite: erlaubt (Origin mit und ohne Standard-Port, Referer, keine Kopfzeile)
    for label, headers in (("Origin eigene Seite", {"Origin": "http://localhost"}),
                           ("Origin mit Port 80", {"Origin": "http://localhost:80"}),
                           ("Referer eigene Seite", {"Referer": "http://localhost/events"}),
                           ("ohne Origin/Referer (kein Browser)", {})):
        c = admin_client()
        r = c.post("/logout", headers=headers)
        check(f"CSRF: {label} ist erlaubt", r.status_code == 302 and "/login" in r.headers.get("Location", ""),
              f"Status {r.status_code}")

    old_base = os.environ.get("PUBLIC_BASE_URL")
    os.environ["PUBLIC_BASE_URL"] = "https://kasse.example.test"
    try:
        c = admin_client()
        r = c.post("/logout", headers={"Origin": "https://kasse.example.test"})
        check("CSRF: öffentliche Adresse (PUBLIC_BASE_URL) ist erlaubt, auch wenn der Proxy den Host umschreibt",
              r.status_code == 302, f"Status {r.status_code}")
    finally:
        if old_base is None:
            os.environ.pop("PUBLIC_BASE_URL", None)
        else:
            os.environ["PUBLIC_BASE_URL"] = old_base

    # Abmelden per GET meldet nicht mehr ab, zeigt nur eine Abfrage
    c = admin_client()
    r = c.get("/logout")
    body = r.get_data(as_text=True)
    check("Abmelden per GET zeigt Abfrage statt abzumelden",
          r.status_code == 200 and 'action="/logout"' in body and c.get("/").status_code == 200, f"Status {r.status_code}")
    html = c.get("/").get_data(as_text=True)
    check("Navigation: Abmelden ist ein Formular mit POST",
          'class="logout-form"' in html and '<a href="/logout"' not in html)

    # Sicherheits-Kopfzeilen
    r = c.get("/")
    check("Kopfzeilen: nosniff, Rahmen nur eigene Seite, Referrer-Policy",
          r.headers.get("X-Content-Type-Options") == "nosniff"
          and r.headers.get("X-Frame-Options") == "SAMEORIGIN"
          and "frame-ancestors 'self'" in r.headers.get("Content-Security-Policy", "")
          and r.headers.get("Referrer-Policy") == "same-origin", dict(r.headers))
    check("Kopfzeilen: angemeldete Seiten werden nicht zwischengespeichert", r.headers.get("Cache-Control") == "no-store",
          r.headers.get("Cache-Control"))
    anon = app.test_client()
    r = anon.get("/login")
    check("Kopfzeilen: Anmeldeseite hat nosniff, aber kein no-store-Zwang",
          r.headers.get("X-Content-Type-Options") == "nosniff" and r.headers.get("Cache-Control") != "no-store")

    # Cookies
    check("Cookie: SameSite=Lax und HttpOnly",
          app.config.get("SESSION_COOKIE_SAMESITE") == "Lax" and app.config.get("SESSION_COOKIE_HTTPONLY") is True)
    r = anon.post("/login", data={"username": "kein_solcher_benutzer_xyz", "password": "x"})
    cookie_header = "; ".join(r.headers.getlist("Set-Cookie"))
    check("Cookie: Set-Cookie trägt SameSite=Lax", (not cookie_header) or "SameSite=Lax" in cookie_header, cookie_header)
    from config import is_demo_instance
    expected_name = "kegelkasse_demo_session" if is_demo_instance() else "session"
    check("Cookie: eigener Name in der Demo (sonst überschreiben sich die Anmeldungen)",
          app.config.get("SESSION_COOKIE_NAME") == expected_name, app.config.get("SESSION_COOKIE_NAME"))

    # Größenlimit
    check("Upload-Limit gesetzt (Standard 200 MB)", app.config.get("MAX_CONTENT_LENGTH") == 200 * 1024 * 1024,
          app.config.get("MAX_CONTENT_LENGTH"))
    old_limit = app.config.get("MAX_CONTENT_LENGTH")
    app.config["MAX_CONTENT_LENGTH"] = 1024
    try:
        r = admin_client().post("/account", data={"x": "y" * 5000})
        check("Zu große Anfrage ergibt 413 mit deutscher Meldung",
              r.status_code == 413 and "zu groß" in r.get_data(as_text=True), f"Status {r.status_code}")
    finally:
        app.config["MAX_CONTENT_LENGTH"] = old_limit

    # Geheimschlüssel
    check("SECRET_KEY: Platzhalter werden erkannt",
          all(web_security.is_placeholder_secret(v) for v in ("", "dev-secret-change-me", "change-me", "change-me-demo", "kurz"))
          and not web_security.is_placeholder_secret("a" * 64))
    check("SECRET_KEY: laufende App nutzt keinen Platzhalter", not web_security.is_placeholder_secret(app.config["SECRET_KEY"]))
    old_secret = os.environ.get("SECRET_KEY")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["SECRET_KEY"] = "change-me"
        try:
            first = web_security.resolve_secret_key(tmp)
            second = web_security.resolve_secret_key(tmp)
            key_file = os.path.join(tmp, web_security.SECRET_KEY_FILENAME)
            check("SECRET_KEY: Platzhalter ergibt eigenen, dauerhaft gespeicherten Schlüssel",
                  first == second and len(first) == 64 and (os.stat(key_file).st_mode & 0o777) == 0o600)
            os.environ["SECRET_KEY"] = "x" * 40
            check("SECRET_KEY: echter Schlüssel aus der Umgebung hat Vorrang", web_security.resolve_secret_key(tmp) == "x" * 40)
        finally:
            if old_secret is None:
                os.environ.pop("SECRET_KEY", None)
            else:
                os.environ["SECRET_KEY"] = old_secret

    # Mail: Anmeldung nie ohne TLS (ohne echte Verbindung geprüft)
    if not is_demo_instance():
        original_settings = mail_module.mail_settings
        mail_module.mail_settings = lambda: {"enabled": True, "host": "mail.example.invalid", "port": 25,
                                             "username": "u", "password": "p", "from_email": "a@example.invalid",
                                             "from_name": "", "use_tls": False}
        try:
            sent, message = send_system_mail("b@example.invalid", "Test", "Test")
        finally:
            mail_module.mail_settings = original_settings
        check("Mail: Anmeldung ohne TLS wird verweigert", sent is False and "TLS" in message, message)
    else:
        check("Mail: Anmeldung ohne TLS wird verweigert (in der Demo ist Mail ganz gesperrt, übersprungen)", True)


def check_block1_hardening(admin_id):
    """Sicherungspaket 2026-12 (Demo und Jahressperre):
    - Die Demo versendet nie E-Mail.
    - Die Dokumente-Vorgabe beim Kopieren in die Demo ist aus.
    - Login-Sperre auch pro öffentlicher IP (interne Adressen nie), Zähler wachsen nicht unbegrenzt.
    - Jahressperre: Kassierer/Mitglied können in einem abgeschlossenen Jahr weder Abende anlegen,
      absagen oder wieder öffnen, noch Storno, Zinsstorno oder Startbestand ändern; Admin darf (mit Hinweis).
    Läuft bewusst außerhalb von "with app.test_client()": der äußere Client behält sonst seine
    Admin-Anmeldung im Flask-Kontext, und alle anderen Anfragen liefen faktisch als Admin.
    Alle Testdaten werden am Ende wieder entfernt."""
    import sys
    from datetime import date
    from werkzeug.security import generate_password_hash
    from config import is_demo_instance
    from models import (
        AccountTransaction, AnnualClosing, CashbookEntry, InterestBooking,
    )
    from services.mail import send_system_mail

    appmod = sys.modules["app"]

    # --- Mail in der Demo
    if is_demo_instance():
        with app.app_context():
            sent, message = send_system_mail("blk1@example.invalid", "Test", "Test")
        check("Demo: Mailversand ist hart gesperrt", sent is False and "Demo" in message, message)
    else:
        check("Demo: Mailversand ist hart gesperrt (nur in der Demo prüfbar, übersprungen)", True)

    # --- Dokumente beim Kopieren standardmäßig aus
    template = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "templates", "demo_transfer.html")
    with open(template, encoding="utf-8") as handle:
        html = handle.read()
    check("Demo-Daten: Dokumente mitkopieren ist standardmäßig aus",
          'name="include_documents" value="1">' in html and 'name="include_documents" value="1" checked' not in html)

    # --- Login-Sperre pro IP
    appmod._LOGIN_FAILED_BY_IP.clear()
    appmod._LOGIN_FAILED_ATTEMPTS.clear()

    def try_login(ip, name):
        c = app.test_client()
        r = c.post("/login", data={"username": name, "password": "falsch"}, environ_base={"REMOTE_ADDR": ip})
        return "Zu viele Fehlversuche" in r.get_data(as_text=True)

    outsider = "8.8.4.4"  # öffentlich (Dokumentationsbereiche wie 203.0.113.x gelten als privat)
    locked_early = any(try_login(outsider, f"blk1_name_{i}") for i in range(appmod._LOGIN_IP_MAX_ATTEMPTS - 1))
    last_before = try_login(outsider, "blk1_name_last")
    after = try_login(outsider, "blk1_name_after")
    check("Login-Sperre: öffentliche IP wird erst nach dem Limit gesperrt", not locked_early and not last_before)
    check("Login-Sperre: öffentliche IP ist danach auch mit neuem Namen gesperrt", after)
    internal_locked = any(try_login("192.168.77.5", f"blk1_int_{i}") for i in range(appmod._LOGIN_IP_MAX_ATTEMPTS + 10))
    check("Login-Sperre: interne Adresse wird nie nach IP gesperrt", not internal_locked)
    appmod._LOGIN_FAILED_BY_IP.clear()
    appmod._LOGIN_FAILED_ATTEMPTS.clear()
    for i in range(appmod._LOGIN_TRACKED_MAX + 500):
        appmod._login_record_failed_attempt(f"blk1_flood_{i}")
    size = len(appmod._LOGIN_FAILED_ATTEMPTS)
    check("Login-Sperre: Zähler wachsen nicht über die Obergrenze", size <= appmod._LOGIN_TRACKED_MAX, f"{size} Einträge")
    appmod._LOGIN_FAILED_ATTEMPTS.clear()

    # --- Jahressperre
    year = 2096
    marker = "SELBSTTEST-JAHRESSPERRE"
    ids = {}
    with app.app_context():
        cashier = User(username="blk1_cashier", password_hash=generate_password_hash("x"), role="cashier", active=True)
        member = User(username="blk1_member", password_hash=generate_password_hash("x"), role="member", active=True)
        db.session.add_all([cashier, member])
        db.session.add(AnnualClosing(year=year, closing_date=date(year + 1, 1, 10)))
        open_event = BowlingEvent(event_date=date(year, 3, 1), lane_cost_cents=0, status="open", note=marker)
        closed_event = BowlingEvent(event_date=date(year, 4, 1), lane_cost_cents=0, status="closed", note=marker)
        closed_event2 = BowlingEvent(event_date=date(year, 4, 8), lane_cost_cents=0, status="closed", note=marker)
        entry = CashbookEntry(booking_date=date(year, 6, 1), direction="income", account="bank", amount_cents=500,
                              category="Sonstige Einnahme", reason=marker, created_by_user_id=None)
        entry2 = CashbookEntry(booking_date=date(year, 6, 2), direction="income", account="bank", amount_cents=300,
                               category="Sonstige Einnahme", reason=marker, created_by_user_id=None)
        interest = InterestBooking(booking_date=date(year, 7, 1), period_start=date(year, 6, 1), period_end=date(year, 6, 30),
                                   net_interest_cents=100, actual_interest_cents=100)
        db.session.add_all([open_event, closed_event, closed_event2, entry, entry2, interest])
        db.session.commit()
        ids = {
            "cashier": cashier.id, "member": member.id, "open": open_event.id, "closed": closed_event.id,
            "closed2": closed_event2.id, "entry": entry.id, "entry2": entry2.id, "interest": interest.id,
        }
        opening_before = AccountTransaction.query.filter_by(category="opening_balance").count()

    def as_user(user_id):
        c = app.test_client()
        with c.session_transaction() as sess:
            fake_login(sess, user_id)
            sess["_fresh"] = True
        return c

    def status_of(event_id):
        with app.app_context():
            event = db.session.get(BowlingEvent, event_id)
            return event.status if event else "gelöscht"

    try:
        mem, cash, client = as_user(ids["member"]), as_user(ids["cashier"]), as_user(admin_id)

        mem.post(f"/events/{ids['open']}", data={"action": "cancel_event", "cancel_reason": "Sommerfest"})
        check("Jahressperre: Mitglied kann Abend im abgeschlossenen Jahr nicht absagen", status_of(ids["open"]) == "open", status_of(ids["open"]))

        cash.post(f"/events/{ids['closed']}", data={"action": "reopen"})
        check("Jahressperre: Kassierer kann Abend im abgeschlossenen Jahr nicht wieder öffnen", status_of(ids["closed"]) == "closed", status_of(ids["closed"]))

        mem.post("/events/new", data={"event_date": f"{year}-05-05", "is_cancelled": "1", "cancel_reason": "Sommerfest"})
        with app.app_context():
            created = BowlingEvent.query.filter_by(event_date=date(year, 5, 5)).count()
        check("Jahressperre: Mitglied kann im abgeschlossenen Jahr keinen Abend anlegen", created == 0, f"{created} angelegt")

        cash.post(f"/cashbook/{ids['entry']}/void", data={"void_reason": marker})
        with app.app_context():
            voided = db.session.get(CashbookEntry, ids["entry"]).is_void
        check("Jahressperre: Kassierer kann Kassenbuch-Eintrag eines abgeschlossenen Jahres nicht stornieren", voided is False)

        cash.post(f"/interest/{ids['interest']}/cancel", data={"cancel_reason": marker})
        with app.app_context():
            cancelled = db.session.get(InterestBooking, ids["interest"]).is_cancelled
        check("Jahressperre: Kassierer kann Zinsbuchung eines abgeschlossenen Jahres nicht stornieren", cancelled is False)

        cash.post("/cashbook/opening-balances", data={
            "cash_amount": "1,00", "bank_amount": "1,00", "booking_date": f"{year}-01-01", "description": marker,
        })
        with app.app_context():
            opening_after = AccountTransaction.query.filter_by(category="opening_balance").count()
            marker_rows = AccountTransaction.query.filter_by(description=marker).count()
        check("Jahressperre: Kassierer kann keinen Startbestand in einem abgeschlossenen Jahr anlegen",
              opening_after == opening_before and marker_rows == 0, f"{opening_before}->{opening_after}, Marker {marker_rows}")

        r = cash.post("/cashbook/opening-balances", data={"cash_amount": "1,00", "bank_amount": "1,00", "booking_date": "", "description": marker})
        check("Startbestand: leeres Datum gibt eine Meldung statt eines Serverfehlers", r.status_code in (200, 302), f"Status {r.status_code}")

        # Admin darf weiter (mit Hinweis auf das abgeschlossene Jahr)
        client.post(f"/events/{ids['closed']}", data={"action": "reopen"})
        check("Jahressperre: Admin darf einen Abend im abgeschlossenen Jahr weiter öffnen", status_of(ids["closed"]) == "open", status_of(ids["closed"]))
        client.post(f"/events/{ids['closed2']}/delete")
        check("Jahressperre: Admin darf einen Abend im abgeschlossenen Jahr weiter löschen", status_of(ids["closed2"]) == "gelöscht", status_of(ids["closed2"]))
        client.post(f"/cashbook/{ids['entry2']}/void", data={"void_reason": marker})
        with app.app_context():
            admin_voided = db.session.get(CashbookEntry, ids["entry2"]).is_void
        check("Jahressperre: Admin darf einen Kassenbuch-Eintrag weiter stornieren", admin_voided is True)
    finally:
        with app.app_context():
            from models import EventEditLock
            for event_id in (ids.get("open"), ids.get("closed"), ids.get("closed2")):
                if event_id:
                    EventEditLock.query.filter_by(event_id=event_id).delete(synchronize_session=False)
            BowlingEvent.query.filter_by(note=marker).delete(synchronize_session=False)
            BowlingEvent.query.filter(BowlingEvent.event_date == date(year, 5, 5)).delete(synchronize_session=False)
            InterestBooking.query.filter_by(id=ids.get("interest")).delete(synchronize_session=False)
            AccountTransaction.query.filter(AccountTransaction.description.like(f"%{marker}%")).delete(synchronize_session=False)
            CashbookEntry.query.filter_by(reason=marker).delete(synchronize_session=False)
            AnnualClosing.query.filter_by(year=year).delete(synchronize_session=False)
            User.query.filter(User.username.in_(["blk1_cashier", "blk1_member"])).delete(synchronize_session=False)
            AuditLog.query.filter(AuditLog.details.like(f"%{marker}%")).delete(synchronize_session=False)
            db.session.commit()
            rest = (
                BowlingEvent.query.filter_by(note=marker).count()
                + CashbookEntry.query.filter_by(reason=marker).count()
                + AnnualClosing.query.filter_by(year=year).count()
                + User.query.filter(User.username.in_(["blk1_cashier", "blk1_member"])).count()
            )
    check("Selbsttest-Daten (Jahressperre) aufgeräumt", rest == 0, f"{rest} Reste")


def check_penalty_bank_transfer(client):
    """K3: Eine Strafgeld-Überweisung (Seite Strafkonten) erscheint im Kassenbuch, senkt das
    Strafkonto, erhöht die Bank - und ein Storno im Kassenbuch bucht das Strafkonto zurück."""
    from datetime import date
    from models import AccountTransaction, AuditLog, CashbookEntry, Member, MemberPenaltyTransaction
    from routes.cashbook import account_balance
    from routes.penalty_balances import member_penalty_balance

    marker = "SELBSTTEST-STRAFUEBERWEISUNG"
    with app.app_context():
        member = Member(first_name=marker, last_name="Mitglied", active=False, joined_at=date(2098, 1, 1))
        db.session.add(member)
        db.session.flush()
        db.session.add(MemberPenaltyTransaction(member_id=member.id, category="event_penalty", amount_cents=1200, booking_date=date(2098, 3, 1), description=marker))
        db.session.commit()
        member_id = member.id
        bank_start = account_balance("bank")

    r = client.post("/penalty-balances", data={
        "member_id": str(member_id), "amount": "12,00", "booking_date": "2098-03-02", "note": "Selbsttest Überweisung",
    }, follow_redirects=True)
    check("Strafgeld-Überweisung: Buchung ok", r.status_code == 200 and "Internal Server" not in r.get_data(as_text=True), f"Status {r.status_code}")

    entry_id = None
    with app.app_context():
        transfer_id = MemberPenaltyTransaction.query.filter_by(member_id=member_id, category="bank_transfer").value(MemberPenaltyTransaction.id)
        entry = CashbookEntry.query.filter_by(penalty_transaction_id=transfer_id).first() if transfer_id else None
        check("Strafgeld-Überweisung: Kassenbuch-Eintrag (Einnahme, Bank, 12,00 €) angelegt",
              entry is not None and entry.direction == "income" and entry.account == "bank" and entry.amount_cents == 1200, f"{entry and (entry.direction, entry.account, entry.amount_cents)}")
        check("Strafgeld-Überweisung: Strafkonto ausgeglichen, Bank +12,00 €",
              member_penalty_balance(member_id) == 0 and account_balance("bank") - bank_start == 1200,
              f"Strafkonto {member_penalty_balance(member_id)}, Bank {account_balance('bank') - bank_start}")
        entry_id = entry.id if entry else None

    if entry_id:
        r = client.post(f"/cashbook/{entry_id}/void", data={"void_reason": "Selbsttest Storno"}, follow_redirects=True)
        html = r.get_data(as_text=True)
        check("Strafgeld-Überweisung: Storno ok, ohne Warnung über nicht zurückgebuchtes Strafkonto",
              r.status_code == 200 and "Internal Server" not in html and "nicht mehr gefunden" not in html, f"Status {r.status_code}")
        with app.app_context():
            check("Strafgeld-Überweisung: nach Storno Strafkonto wieder offen (12,00 €) und Bank wie vorher",
                  member_penalty_balance(member_id) == 1200 and account_balance("bank") == bank_start,
                  f"Strafkonto {member_penalty_balance(member_id)}, Bank {account_balance('bank') - bank_start}")

    with app.app_context():
        AuditLog.query.filter(
            ((AuditLog.object_type == "Member") & (AuditLog.object_id == member_id))
            | ((AuditLog.object_type == "CashbookEntry") & (AuditLog.object_id == entry_id))
        ).delete(synchronize_session=False)
        AccountTransaction.query.filter(
            (AccountTransaction.description.like(f"Überweisung Strafgeld %{marker}%"))
            | (AccountTransaction.description.like(f"Storno Kassenbuch #{entry_id}:%"))
        ).delete(synchronize_session=False)
        MemberPenaltyTransaction.query.filter_by(member_id=member_id).delete(synchronize_session=False)
        CashbookEntry.query.filter_by(id=entry_id).delete(synchronize_session=False)
        Member.query.filter_by(id=member_id).delete(synchronize_session=False)
        db.session.commit()
        rest = Member.query.filter_by(first_name=marker).count()
        bank_back = account_balance("bank") == bank_start
    check("Selbsttest-Daten (Strafgeld-Überweisung) aufgeräumt", rest == 0 and bank_back, f"{rest} Reste, Bank wie vorher: {bank_back}")


def check_emergency_sheet(client):
    """Notfallbogen: Export-Kachel und PDF, nur aktive Mitglieder, Strafkonten nur auf Wunsch,
    Punktcodes mit Paritätsbit, Kästchen bleiben in ihrer Spalte."""
    from datetime import date
    from models import AuditLog, Member, MemberPenaltyTransaction
    from services.emergency_sheet import PAGE_W, build_layout, code_bits, guest_row_count

    marker = "SELBSTTEST-NOTFALLBOGEN"
    with app.app_context():
        first_log_id = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        active = Member(first_name="KKBogenAktiv", last_name="Test", active=True, joined_at=date(2026, 1, 1))
        gone = Member(first_name="KKBogenWeg", last_name="Test", active=False, joined_at=date(2026, 1, 1))
        db.session.add_all([active, gone])
        db.session.flush()
        db.session.add(MemberPenaltyTransaction(member_id=active.id, category="event_penalty", amount_cents=987_65, booking_date=date(2026, 1, 2), description=marker))
        db.session.commit()
        ids = (active.id, gone.id)

    try:
        page = client.get("/exports").get_data(as_text=True)
        check("Notfallbogen: Kachel auf der Export-Seite, Häkchen Strafkonten standardmäßig aus",
              "Notfallbogen erstellen" in page and 'name="include_balances" value="1">' in page)

        r = client.get("/exports/download?type=emergency_sheet")
        check("Notfallbogen: PDF wird erzeugt", r.status_code == 200 and r.mimetype == "application/pdf" and r.data.startswith(b"%PDF"), f"Status {r.status_code}")
        check("Notfallbogen: aktives Mitglied drauf, inaktives nicht", b"KKBogenAktiv" in r.data and b"KKBogenWeg" not in r.data)
        check("Notfallbogen: ohne Häkchen keine Strafkonten", b"NOCH OFFEN" not in r.data and b"987,65" not in r.data)

        check("Notfallbogen: Kästchen 'Abend'/'alles' bei Bar bezahlt", b"(Abend)" in r.data and b"(alles)" in r.data)

        r = client.get("/exports/download?type=emergency_sheet&include_balances=1")
        check("Notfallbogen: mit Häkchen offene Strafkonten", r.status_code == 200 and b"NOCH OFFEN" in r.data and b"987,65" in r.data)

        check("Notfallbogen: Punktcode mit Start- und Paritätsbit", code_bits(5, 4) == [1, 0, 1, 0, 1, 0] and code_bits(7, 4)[-1] == 1)
        inside = True
        for columns, amounts, balances in ((4, 1, False), (4, 1, True), (7, 2, True)):
            layout = build_layout(columns, amounts, balances)
            inside = inside and max(dx + w for dx, _, w, _ in layout["count_boxes"]) <= layout["count_w"]
            inside = inside and max(dx + w for dx, _, w, _ in layout["amount_boxes"]) < layout["amount_field_dx"] < layout["amount_w"] - 10
            inside = inside and layout["paid_boxes"][-1][0] + layout["paid_boxes"][-1][2] < layout["paid_field_x"]
            inside = inside and layout["paid_x"] < PAGE_W
        check("Notfallbogen: Kästchen bleiben in ihrer Spalte, auch bei mehr Strafarten", inside)
        check("Notfallbogen: Gastzeilen füllen die Seite", [guest_row_count(n) for n in (10, 11, 12)] == [3, 2, 3])
    finally:
        with app.app_context():
            MemberPenaltyTransaction.query.filter_by(description=marker).delete(synchronize_session=False)
            Member.query.filter(Member.id.in_(ids)).delete(synchronize_session=False)
            AuditLog.query.filter(AuditLog.id > first_log_id, AuditLog.new_value == "Notfallbogen Kegelabend").delete(synchronize_session=False)
            db.session.commit()
            rest = Member.query.filter(Member.id.in_(ids)).count()
    check("Selbsttest-Daten (Notfallbogen) aufgeräumt", rest == 0, f"{rest} Reste")


def check_sheet_import(client):
    """Notfallbogen einlesen: künstlich ausgefüllten, schief "fotografierten" Bogen lesen,
    über die Prüfansicht als Kegelabend im Schritt Barzahlungen übernehmen, nichts verbuchen."""
    import html
    import io
    import json
    import re
    from datetime import date

    import pypdfium2 as pdfium
    from PIL import ImageDraw

    from models import AppSetting, AuditLog, CashbookEntry, Document, ParticipantPenalty
    from routes.documents import DOCUMENT_DIR
    from routes.events import build_emergency_sheet, build_event_protocol_pdf
    from routes.sheet_import import pending_scan_path
    from services import emergency_sheet as sheet
    from services.sheet_reader import SheetReadError, read_sheet

    day = date(2098, 5, 5)
    with app.app_context():
        first_log_id = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        pdf = build_emergency_sheet()
        cashbook_before = CashbookEntry.query.count()
    document = pdfium.PdfDocument(pdf)
    scale = 3.5
    image = document[0].render(scale=scale).to_pil().convert("L")
    document.close()
    empty = read_sheet(pdf)
    count_n, amount_n = len(empty["count_ids"]), len(empty["amount_ids"])
    marks = [g["count"] + g["unsure"] for r in empty["rows"] for g in [*r["counts"].values(), *r["amounts"].values()]]
    check("Bogen einlesen: leerer Bogen ergibt keine Kreuze und keine Handschrift",
          sum(marks) == 0 and not any(empty["fields"].values()) and not any(r["paid"]["field"] for r in empty["rows"]),
          f"Kreuze {sum(marks)}, Felder {[k for k, v in empty['fields'].items() if v]}")

    layout = sheet.build_layout(count_n, amount_n, False)
    draw = ImageDraw.Draw(image)

    def mark(row, column_x, box, filled=False):
        x, dy, w, h = box
        left, top_y = (column_x + x) * scale, (sheet.PAGE_H - (sheet.ROWS_TOP - row * sheet.ROW_H + dy + h)) * scale
        right, bottom = left + w * scale, top_y + h * scale
        if filled:
            draw.rectangle((left + 2, top_y + 2, right - 2, bottom - 2), fill=40)
        else:
            draw.line((left + 2, top_y + 2, right - 1, bottom - 1), fill=40, width=3)
            draw.line((left + 1, bottom - 2, right + 2, top_y - 1), fill=40, width=3)

    for index in (0, 1, 2):
        mark(0, layout["count_x"][0], layout["count_boxes"][index])
    for index in range(4):
        mark(0, layout["amount_x"][0], layout["amount_boxes"][index])
    mark(0, 0, layout["attend_boxes"][0])
    mark(0, 0, layout["paid_boxes"][0])
    mark(1, 0, layout["attend_boxes"][1], filled=True)
    mark(1, 0, layout["attend_boxes"][2])

    def png(picture):
        buffer = io.BytesIO()
        picture.save(buffer, "PNG")
        return buffer.getvalue()

    crooked = image.rotate(1.6, expand=True, fillcolor=255)
    for label, picture in (("schief", crooked), ("auf dem Kopf", crooked.rotate(180))):
        result = read_sheet(png(picture))
        first, second = result["rows"][0], result["rows"][1]
        counts = [g["count"] for g in first["counts"].values()]
        check(f"Bogen einlesen ({label}): Kreuze, Geld Spiel, Abend",
              counts == [3] + [0] * (count_n - 1) and list(first["amounts"].values())[0]["count"] == 4
              and first["attendance"]["present"] == "crossed" and first["paid"]["evening"] == "crossed" and first["paid"]["all"] == "empty",
              f"{counts} {first['attendance']} {first['paid']['evening']}")
        check(f"Bogen einlesen ({label}): ausgemaltes Kästchen zählt nicht",
              second["attendance"] == {"present": "empty", "excused": "filled", "unexcused": "crossed"}, f"{second['attendance']}")

    try:
        read_sheet(png(image.crop((0, 0, image.width // 2, image.height))))
        refused = False
    except SheetReadError:
        refused = True
    check("Bogen einlesen: halber Bogen wird abgelehnt", refused)

    r = client.post("/events/scan", data={"sheet_file": (io.BytesIO(png(crooked)), "bogen.png")}, content_type="multipart/form-data")
    page = r.get_data(as_text=True)
    found = re.search(r'name="review" value="([^"]*)"', page)
    check("Bogen einlesen: Upload zeigt die Prüfansicht", r.status_code == 200 and "Prüfansicht" in page and found is not None, f"Status {r.status_code}")
    if not found:
        return
    review = json.loads(html.unescape(found.group(1)))
    form = {"review": json.dumps(review), "event_date": day.isoformat(), "lane_cost": "19,00"}
    for row in review["rows"]:
        key = row["key"]
        form[f"{key}_status"] = row["status"] or "skip"
        form[f"{key}_paid"] = row["paid"] or "none"
        for item in row["counts"]:
            form[f"{key}_count_{item['id']}"] = item["value"]
        for item in row["amounts"]:
            form[f"{key}_amount_{item['id']}"] = item["value"] or "0"

    r = client.post("/events/scan/apply", data={**form, "event_date": ""})
    check("Bogen einlesen: ohne Datum wird nichts angelegt", r.status_code == 200 and "Bitte das Datum" in r.get_data(as_text=True))
    r = client.post("/events/scan/apply", data=form)
    match = re.search(r"/events/(\d+)$", r.headers.get("Location", ""))
    check("Bogen einlesen: Übernehmen legt den Abend an", r.status_code == 302 and match is not None, f"Status {r.status_code}")
    if not match:
        return
    event_id = int(match.group(1))
    try:
        with app.app_context():
            event = db.session.get(BowlingEvent, event_id)
            person = EventParticipant.query.filter_by(event_id=event_id, member_id=review["rows"][0]["member_id"]).first()
            quantities = {p.penalty_type_id: (p.quantity, p.amount_cents) for p in ParticipantPenalty.query.filter_by(participant_id=person.id)}
            stored = AppSetting.query.filter_by(key=f"sheet_prefill_{event_id}").first()
            paid = json.loads(stored.value)["paid"][str(person.id)] if stored else 0
            check("Bogen einlesen: Schritt Barzahlungen, Bahnkosten und Strafen übernommen",
                  event.status == "settlement" and event.lane_cost_cents == 1900
                  and quantities[review["count_types"][0]["id"]][0] == 3 and quantities[review["amount_types"][0]["id"]][1] == 80)
            check("Bogen einlesen: 'Abend' ergibt den errechneten Betrag als Vorschlag, nichts verbucht",
                  paid > 0 and CashbookEntry.query.count() == cashbook_before, f"Vorschlag {paid}")
            participant_id = person.id
        body = client.get(f"/events/{event_id}").get_data(as_text=True)
        shown = f"{paid / 100:.2f}".replace(".", ",")
        check("Bogen einlesen: Vorschlag steht im Barzahlungs-Feld", f'name="paid_{participant_id}" value="{shown}"' in body, shown)

        with app.app_context():
            documents = Document.query.filter_by(event_id=event_id).all()
            document_ids = [d.id for d in documents]
            original = documents[0] if len(documents) == 1 else None
            check("Bogen einlesen: Original liegt unverändert als Dokument beim Abend",
                  original is not None and original.category == "Notfallbögen" and original.document_date == day
                  and (DOCUMENT_DIR / original.stored_filename).read_bytes() == png(crooked), f"{len(documents)} Dokumente")
        check("Bogen einlesen: Zwischenlager ist wieder leer", pending_scan_path(review.get("scan")) is None)
        if document_ids:
            r = client.get(f"/documents/preview/{document_ids[0]}")
            check("Bogen einlesen: Dokument-Vorschau zeigt das Original", r.status_code == 200 and r.data == png(crooked), f"Status {r.status_code}")
            r.close()

        r = client.post("/events/scan/apply", data=form, follow_redirects=True)
        check("Bogen einlesen: zweites Absenden verlangt neuen Upload", "nicht mehr zwischengespeichert" in r.get_data(as_text=True))
        r = client.post("/events/scan/apply", data={**form, "review": json.dumps({**review, "scan": "../../etc/passwd"})}, follow_redirects=True)
        check("Bogen einlesen: fremder Dateipfad wird nicht angenommen", "nicht mehr zwischengespeichert" in r.get_data(as_text=True))
        again = client.post("/events/scan", data={"sheet_file": (io.BytesIO(png(crooked)), "bogen.png")}, content_type="multipart/form-data")
        second = re.search(r'name="review" value="([^"]*)"', again.get_data(as_text=True))
        r = client.post("/events/scan/apply", data={**form, "review": html.unescape(second.group(1))})
        check("Bogen einlesen: derselbe Abend wird nicht doppelt angelegt", r.status_code == 200 and "schon einen Kegelabend" in r.get_data(as_text=True))

        # Protokoll: "Teilnehmer gesamt" zählt Anwesende und Gäste, nicht die Fehlenden.
        with app.app_context():
            db.session.add(EventParticipant(event_id=event_id, guest_name="Testgast", status="guest"))
            db.session.flush()
            present = EventParticipant.query.filter_by(event_id=event_id, status="present").count()
            listed = EventParticipant.query.filter_by(event_id=event_id).count()
            protocol = pdfium.PdfDocument(build_event_protocol_pdf(db.session.get(BowlingEvent, event_id)))
            text = protocol[len(protocol) - 1].get_textpage().get_text_range()
            protocol.close()
            db.session.rollback()
        expected = f"{present + 1} (inkl. 1 Gast)"
        check("Protokoll: Teilnehmer gesamt ohne Fehlende", expected in text and present + 1 < listed, f"erwartet {expected} von {listed}")
    finally:
        client.post(f"/events/{event_id}/delete", follow_redirects=True)
        with app.app_context():
            gone = db.session.get(BowlingEvent, event_id) is None
            prefill_gone = AppSetting.query.filter_by(key=f"sheet_prefill_{event_id}").count() == 0
            leftovers = Document.query.filter(Document.category == "Notfallbögen", Document.document_date == day).all()
            unlinked = bool(leftovers) and all(d.event_id is None for d in leftovers)
            for document in leftovers:
                (DOCUMENT_DIR / document.stored_filename).unlink(missing_ok=True)
                db.session.delete(document)
            AuditLog.query.filter(AuditLog.id > first_log_id, AuditLog.object_type.in_(("BowlingEvent", "Export", "document"))).delete(synchronize_session=False)
            db.session.commit()
        check("Bogen einlesen: Löschen des Abends behält das Dokument ohne Zuordnung", unlinked)
        check("Selbsttest-Daten (Bogen einlesen) aufgeräumt, Vorschlag mit gelöscht", gone and prefill_gone)


def check_export_without_credentials(client):
    """Vereins-Export: keine Zugangsdaten in der Datei (auch nicht in freien Bereichen der
    SQLite-Datei), die laufende Datenbank bleibt unverändert, die Importvorschau zählt richtig."""
    import io
    import sqlite3
    import tempfile
    import zipfile
    from pathlib import Path

    from developerkit.backup.models import setting as dk_setting, set_setting as dk_set_setting
    from models import AuditLog, Member, PasswordResetToken
    from routes.backups import validate_club_export_zip
    from services.settings import setting_value, set_setting_value

    own_keys = ("mail_password", "mail_username", "mail_enabled", "backup_dropbox_app_key", "dropbox_account_label")
    dk_keys = ("dropbox_refresh_token", "backup_dropbox_app_secret", "backup_encryption_password", "backup_extra_target_enabled")
    marker = "GEHEIM-SELBSTTEST-"
    with app.app_context():
        first_log_id = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        old_own = {k: setting_value(k, "") for k in own_keys}
        old_dk = {k: dk_setting(k) for k in dk_keys}
        for key in own_keys:
            set_setting_value(key, "1" if key.endswith("enabled") else marker + key)
        for key in dk_keys:
            dk_set_setting(key, "1" if key.endswith("enabled") else marker + "dk-" + key)
        user_id = User.query.filter_by(role="admin", active=True).first().id
        db.session.add(PasswordResetToken(user_id=user_id, token=marker + "reset", expires_at=datetime.utcnow() + timedelta(hours=1)))
        db.session.commit()
        member_count = Member.query.count()
    try:
        r = client.get("/club/export/download")
        with zipfile.ZipFile(io.BytesIO(r.data)) as archive, tempfile.TemporaryDirectory() as work:
            raw = archive.read("kegelkasse.db")
            settings_json = archive.read("app_settings.json")
            package = Path(work) / "export.zip"
            package.write_bytes(r.data)
            database = Path(work) / "kegelkasse.db"
            database.write_bytes(raw)
            con = sqlite3.connect(str(database))
            tokens = con.execute("SELECT COUNT(*) FROM password_reset_tokens").fetchone()[0]
            switches = dict(con.execute("SELECT key, value FROM developerkit_backup_settings WHERE key='backup_extra_target_enabled'"))
            con.close()
            with app.app_context():
                preview = validate_club_export_zip(package)
        check("Vereins-Export: keine Zugangsdaten in der Datenbankdatei", marker.encode() not in raw, f"{raw.count(marker.encode())} Fundstellen")
        check("Vereins-Export: keine Zugangsdaten in app_settings.json", marker.encode() not in settings_json)
        check("Vereins-Export: Reset-Links entfernt, Zusatzziel ausgeschaltet", tokens == 0 and switches.get("backup_extra_target_enabled") == "0", f"{tokens} {switches}")
        check("Vereins-Import: Vorschau zählt die Mitglieder", preview["counts"].get("member") == member_count, f"{preview['counts']}")
        with app.app_context():
            check("Vereins-Export: laufende Datenbank unverändert",
                  setting_value("mail_password") == marker + "mail_password" and dk_setting("dropbox_refresh_token") == marker + "dk-dropbox_refresh_token")
    finally:
        with app.app_context():
            for key, value in old_own.items():
                set_setting_value(key, value)
            for key, value in old_dk.items():
                dk_set_setting(key, value or "")
            PasswordResetToken.query.filter(PasswordResetToken.token == marker + "reset").delete()
            AuditLog.query.filter(AuditLog.id > first_log_id, AuditLog.object_type == "ClubExport").delete(synchronize_session=False)
            db.session.commit()


def check_demo_transfer(client):
    """Echte Daten in die Demo: Empfang nur mit Schlüssel und nur auf einer Demo; die Demo behält
    ihre eigenen Einstellungen, alte Sitzungen werden abgemeldet."""
    import io
    import json
    import re
    import sqlite3
    import tempfile
    import zipfile
    from pathlib import Path

    import routes.demo_transfer as pages
    from config import get_document_dir
    from developerkit.backup.models import setting as dk_setting, set_setting as dk_set_setting
    from models import AuditLog
    from services.demo_transfer import KEY_HEADER, TransferError, build_package, check_demo_url
    from services.settings import setting_value, set_setting_value

    watched = ("club_name", "mail_from_name", "logo_display_mode", "demo_receive_key_hash", "demo_data_stamp", "demo_data_received_at")
    with app.app_context():
        first_log_id = db.session.query(db.func.max(AuditLog.id)).scalar() or 0
        before = {k: setting_value(k, "") for k in watched}
        old_dk = dk_setting("backup_keep_count")
        set_setting_value("mail_from_name", "EIGEN-der-Demo")
        set_setting_value("logo_display_mode", before["logo_display_mode"] or "none")
        set_setting_value("demo_receive_key_hash", "")
        dk_set_setting("backup_keep_count", "17")
        db.session.commit()
        own_logo_mode = setting_value("logo_display_mode", "")
    extra_file = get_document_dir() / "selbsttest_demo_uebertragung.txt"
    machine = app.test_client()
    try:
        check("Demo-Daten: ohne eingeschalteten Empfang abgelehnt", machine.get("/demo-transfer/ping", headers={KEY_HEADER: "x" * 40}).status_code == 403)
        page = client.get("/admin/demo-transfer").get_data(as_text=True)
        token = re.search(r'name="csrf_token" value="([^"]+)"', page)
        check("Demo-Daten: Demo zeigt die Empfangsseite", "Datenempfang" in page and token is not None)
        r = client.post("/admin/demo-transfer", data={"form_action": "enable"})
        check("Demo-Daten: Formular ohne Merkmal abgelehnt", r.status_code == 400, f"Status {r.status_code}")
        page = client.post("/admin/demo-transfer", data={"form_action": "enable", "csrf_token": token.group(1)}).get_data(as_text=True)
        found = re.search(r'readonly value="([A-Za-z0-9_-]{40,})"', page)
        check("Demo-Daten: Einschalten zeigt einmalig den Schlüssel", found is not None)
        key = found.group(1)
        headers = {KEY_HEADER: key}
        check("Demo-Daten: falscher Schlüssel abgelehnt", machine.get("/demo-transfer/ping", headers={KEY_HEADER: key[::-1]}).status_code == 403)
        check("Demo-Daten: richtiger Schlüssel angenommen", machine.get("/demo-transfer/ping", headers=headers).get_json().get("ok") is True)

        with tempfile.TemporaryDirectory() as work:
            package = Path(work) / "paket.zip"
            with app.app_context():
                extra_file.parent.mkdir(parents=True, exist_ok=True)
                extra_file.write_text("nur im Paket")
                build_package(package, True)
                extra_file.unlink()
            with zipfile.ZipFile(package) as archive:
                files = {n: archive.read(n) for n in archive.namelist()}
            database = Path(work) / "kegelkasse.db"
            database.write_bytes(files["kegelkasse.db"])
            con = sqlite3.connect(str(database))
            local = con.execute("SELECT COUNT(*) FROM app_settings WHERE key LIKE 'mail_%' OR key LIKE 'demo_%' OR key='logo_display_mode'").fetchone()[0]
            dk_rows = con.execute("SELECT COUNT(*) FROM developerkit_backup_settings").fetchone()[0]
            check("Demo-Daten: Paket enthält keine Betriebseinstellungen", local == 0 and dk_rows == 0, f"{local} {dk_rows}")
            con.execute("DELETE FROM app_settings WHERE key='club_name'")
            con.execute("INSERT INTO app_settings (key, value) VALUES ('club_name', 'Verein aus dem Paket')")
            con.execute("INSERT INTO app_settings (key, value) VALUES ('mail_from_name', 'FREMD')")
            con.commit()
            con.close()

            def pack(**changes):
                buffer = io.BytesIO()
                with zipfile.ZipFile(buffer, "w") as archive:
                    for name, content in {**files, "kegelkasse.db": database.read_bytes(), **changes}.items():
                        archive.writestr(name, content)
                return buffer.getvalue()

            def send(data):
                return machine.post("/demo-transfer/receive", headers=headers, data=data, content_type="application/zip")

            info = json.loads(files["demo_info.json"])
            r = send(pack(**{"demo_info.json": json.dumps({**info, "app_version": "999.0.0"})}))
            check("Demo-Daten: Paket einer neueren Version abgelehnt", r.status_code == 409 and "älter" in r.get_json()["message"], f"Status {r.status_code}")
            r = send(pack(**{"documents/../../ausbruch.txt": b"x"}))
            check("Demo-Daten: Paket mit Pfad nach draußen abgelehnt", r.status_code == 409, f"Status {r.status_code}")
            check("Demo-Daten: beliebige Datei abgelehnt", send(b"kein zip").status_code == 409)
            with app.app_context():
                check("Demo-Daten: nach Ablehnungen nichts verändert", setting_value("club_name", "") == before["club_name"])

            original_gate = pages.is_demo_instance
            pages.is_demo_instance = lambda: False
            try:
                check("Demo-Daten: eine echte Kasse nimmt nichts an", send(pack()).status_code == 403)
            finally:
                pages.is_demo_instance = original_gate

            r = send(pack())
            answer = r.get_json() or {}
            check("Demo-Daten: Übernahme gelingt", r.status_code == 200 and answer.get("ok") is True and answer["counts"]["Mitglieder"] > 0, f"{r.status_code} {answer}")
            with app.app_context():
                check("Demo-Daten: Daten aus dem Paket sind da", setting_value("club_name", "") == "Verein aus dem Paket" and extra_file.read_text() == "nur im Paket")
                check("Demo-Daten: Demo behält Mail, Logo-Anzeige, Datensicherung und Empfang",
                      setting_value("mail_from_name", "") == "EIGEN-der-Demo" and setting_value("logo_display_mode", "") == own_logo_mode
                      and dk_setting("backup_keep_count") == "17" and bool(setting_value("demo_receive_key_hash", "")))
            r = client.get("/admin/demo-transfer")
            check("Demo-Daten: alte Sitzung ist abgemeldet", r.status_code == 302 and "/login" in r.headers.get("Location", ""), f"Status {r.status_code}")

        def refused(url):
            try:
                check_demo_url(url)
                return False
            except TransferError:
                return True

        check("Demo-Daten: http nur im eigenen Netz",
              refused("http://8.8.8.8:8092") and refused("ftp://192.168.1.10") and refused("http://a:b@192.168.1.10")
              and not refused("http://192.168.1.10:8092") and not refused("https://demo.example.org"))
    finally:
        extra_file.unlink(missing_ok=True)
        with app.app_context():
            for name, value in before.items():
                set_setting_value(name, value)
            dk_set_setting("backup_keep_count", old_dk or "")
            AuditLog.query.filter(AuditLog.id > first_log_id, AuditLog.object_type == "ClubImport").delete(synchronize_session=False)
            AuditLog.query.filter(AuditLog.id > first_log_id, AuditLog.action.like("demo_%")).delete(synchronize_session=False)
            db.session.commit()


def check_audit_log_cleanup(client):
    """Revisionsprotokoll bereinigen: Aufbewahrungsfrist speichern, alte
    operative Einträge werden gelöscht, geschützte Kategorien bleiben
    unberührt, manuelles Einzel-Löschen funktioniert."""
    from services.audit import cleanup_old_audit_log_entries
    from services.settings import setting_value, set_setting_value

    old_retention = setting_value("audit_log_retention_days", "0")

    with app.app_context():
        old_ts = datetime.utcnow() - timedelta(days=1000)
        operational = AuditLog(
            created_at=old_ts, category="Datensicherung", action="selftest",
            title="Selbsttest - alt, operativ (sollte gelöscht werden)",
        )
        protected = AuditLog(
            created_at=old_ts, category="finance", action="selftest",
            title="Selbsttest - alt, geschützt (sollte bleiben)",
        )
        db.session.add_all([operational, protected])
        db.session.commit()
        operational_id, protected_id = operational.id, protected.id

        deleted = cleanup_old_audit_log_entries(365)
        db.session.commit()
        check("Bereinigung löscht mindestens den Test-Eintrag", deleted >= 1, f"deleted={deleted}")
        check("Operativer Test-Eintrag wurde gelöscht", db.session.get(AuditLog, operational_id) is None)
        check("Geschützter Test-Eintrag (finance) blieb erhalten", db.session.get(AuditLog, protected_id) is not None)

    r = client.post("/audit-log", data={
        "form_action": "audit_log_retention_settings",
        "audit_log_retention_days": "730",
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /audit-log (Aufbewahrungsfrist speichern)", ok, f"Status {r.status_code}")

    with app.app_context():
        manual_entry = AuditLog(category="finance", action="selftest", title="Selbsttest - manuell löschen")
        db.session.add(manual_entry)
        db.session.commit()
        manual_id = manual_entry.id

    r = client.post("/audit-log", data={
        "form_action": "audit_log_delete_entries",
        "selected_entries": str(manual_id),
    }, follow_redirects=True)
    ok = r.status_code == 200 and b"Internal Server" not in r.data
    check("POST /audit-log (manuell löschen)", ok, f"Status {r.status_code}")
    with app.app_context():
        check("Manuell ausgewählter Eintrag wurde gelöscht", db.session.get(AuditLog, manual_id) is None)
        # etwaigen "Bereinigung"-Revisionsprotokoll-Eintrag mit aufräumen
        AuditLog.query.filter(AuditLog.title.ilike("Selbsttest%")).delete(synchronize_session=False)
        db.session.commit()

    with app.app_context():
        set_setting_value("audit_log_retention_days", old_retention or "0")
        db.session.commit()
        restored = setting_value("audit_log_retention_days", "0")
        check("Aufbewahrungsfrist zurückgesetzt", restored == (old_retention or "0"))


def check_import_monthly_contributions(client):
    """Kontoauszug-Import -> Schritt 2 "Monatsbeiträge": übernommene Mitgliedsbeiträge
    zählen dort als bezahlt; ein voll bezahlter Monat wird abgeschlossen, OHNE die
    Beiträge ein zweites Mal ins Kassenbuch zu buchen; ein Abschluss in Schritt 2 bucht
    nur den nicht importierten Rest; importierte Beträge lassen sich dort nicht
    herabsetzen; ein Storno im Kassenbuch führt den Beitrag wieder als offen;
    Altbuchungen ohne Verknüpfung lassen sich per Knopf nachträglich übernehmen.
    Testdaten liegen im Jahr 2098 und werden am Ende wieder entfernt."""
    from pathlib import Path
    from models import (
        Document, CashbookEntry, AccountTransaction, CsvImportRule,
        Member, MonthlyContributionBatch, MonthlyContributionPayment,
    )

    marker = "SELBSTTESTBEITRAG"
    test_year = 2098
    start, end = datetime(test_year, 1, 1).date(), datetime(test_year, 12, 31).date()
    document_ids, stored_files, voided_entry_ids = [], [], []

    with app.app_context():
        from app import active_database_info, current_rate_cents

        members = Member.query.filter_by(active=True).order_by(Member.id).all()
        names = [m.display_name() for m in members]
        if len(members) < 2 or len(set(names)) != len(names):
            check("Monatsbeiträge-Import: mind. 2 aktive Mitglieder mit eindeutigem Namen", False, f"{len(members)} Mitglieder")
            return
        member_ids = [m.id for m in members]
        member_names = dict(zip(member_ids, names))
        value_days = {m.id: m.monthly_value_day for m in members}
        rate = current_rate_cents("monthly_fee", datetime(test_year, 2, 1).date())
        if not rate or rate <= 0:
            check("Monatsbeiträge-Import: Monatsbeitrag > 0 hinterlegt", False, f"Satz: {rate}")
            return
        documents_dir = Path(active_database_info()["documents_path"])
        documents_dir.mkdir(parents=True, exist_ok=True)

    def euro(cents):
        return f"{cents // 100},{cents % 100:02d}"

    def make_statement(month, ids):
        """Kontoauszug-CSV für den Monat mit je einer Beitragszeile (2. des Monats)."""
        lines = ["Datum;Buchungstext;Verwendungszweck;Betrag"]
        for member_id in ids:
            lines.append(f"02.{month:02d}.{test_year};Gutschrift;{marker} Beitrag {member_names[member_id]};{euro(rate)}")
        with app.app_context():
            stored = f"selftest_beitrag_{test_year}_{month:02d}.csv"
            target = documents_dir / stored
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
            stored_files.append(target)
            document = Document(
                title="Selbsttest Kontoauszug Beiträge", category="Kontoauszug CSV",
                document_date=datetime(test_year, month, 1).date(),
                description="Automatischer Selbsttest - bitte ignorieren",
                original_filename=f"selftest_beitrag_{month:02d}.csv", stored_filename=stored,
                mime_type="text/csv", file_size=target.stat().st_size,
            )
            db.session.add(document)
            db.session.commit()
            document_ids.append(document.id)
            return document.id

    def import_all_rows(month, ids):
        data = {"month": f"{test_year:04d}-{month:02d}", "take": [str(i) for i in range(1, len(ids) + 1)]}
        for i, member_id in enumerate(ids, start=1):
            data[f"category_{i}"] = "Mitgliedsbeitrag"
            data[f"person_{i}"] = member_names[member_id]
        return client.post("/finance/monthly-bank-closing/csv-import", data=data, follow_redirects=True)

    def month_state(month):
        """(batch, {member_id: payment}, Mitgliedsbeitrag-Einträge, monthly_contribution-Transaktionen)"""
        m_start = datetime(test_year, month, 1).date()
        m_end = datetime(test_year, month, 28).date()
        batch = MonthlyContributionBatch.query.filter_by(year=test_year, month=month).first()
        payments = {p.member_id: p for p in (batch.payments if batch else [])}
        entries = CashbookEntry.query.filter(
            CashbookEntry.category == "Mitgliedsbeitrag", CashbookEntry.is_void == False,  # noqa: E712
            CashbookEntry.booking_date.between(m_start, m_end),
        ).all()
        transactions = AccountTransaction.query.filter(
            AccountTransaction.category == "monthly_contribution",
            AccountTransaction.booking_date.between(m_start, m_end),
        ).all()
        return batch, payments, entries, transactions

    try:
        # A) Alle Mitglieder zahlen per Überweisung -> Monat abgeschlossen, keine Doppelbuchung.
        make_statement(2, member_ids)
        r = import_all_rows(2, member_ids)
        check("Monatsbeiträge-Import A: Übernahme ohne Fehler", r.status_code == 200 and b"Internal Server" not in r.data, f"Status {r.status_code}")
        with app.app_context():
            batch, payments, entries, transactions = month_state(2)
            check("Monatsbeiträge-Import A: Monat automatisch abgeschlossen", batch is not None and batch.status == "finalized",
                  f"{batch.status if batch else 'kein Batch'}")
            check("Monatsbeiträge-Import A: jedes Mitglied als bezahlt eingetragen (Betrag, Wertstellung)",
                  all(member_id in payments and payments[member_id].paid_cents == rate
                      and payments[member_id].paid_date == datetime(test_year, 2, 2).date() for member_id in member_ids))
            check("Monatsbeiträge-Import A: genau eine Kassenbuchung je Mitglied (keine Doppelbuchung)",
                  len(entries) == len(member_ids), f"{len(entries)} statt {len(member_ids)}")
            check("Monatsbeiträge-Import A: alle Kassenbuchungen mit der Zahlung verknüpft",
                  all(e.monthly_contribution_payment_id == payments[m_id].id
                      for e in entries for m_id in member_ids if e.person == member_names[m_id]))
            check("Monatsbeiträge-Import A: keine zusätzliche Kontobuchung beim Abschluss", len(transactions) == 0, f"{len(transactions)}")
        body = client.get(f"/finance/monthly-bank-closing?month={test_year}-02").get_data(as_text=True)
        check("Monatsbeiträge-Import A: Monatsabschluss zeigt alle Beiträge bezahlt und Monat verbucht",
              f"{len(member_ids)} / {len(member_ids)} bezahlt, Monat verbucht" in body)

        # B) Alle bis auf einen per Überweisung, der Letzte wird in Schritt 2 bestätigt.
        last_id, first_id = member_ids[-1], member_ids[0]
        make_statement(3, member_ids[:-1])
        import_all_rows(3, member_ids[:-1])
        with app.app_context():
            batch, payments, entries, _ = month_state(3)
            check("Monatsbeiträge-Import B: Monat bleibt offen, solange einer fehlt",
                  batch is not None and batch.status == "draft" and payments[last_id].paid_cents == 0)
        form = {"month": f"{test_year}-03", "account": "bank", "action": f"confirm_{last_id}"}
        for member_id in member_ids:
            form[f"expected_{member_id}"] = euro(rate)
            form[f"paid_{member_id}"] = "0" if member_id in (last_id, first_id) else euro(rate)  # first_id: Herabsetzen-Versuch
            form[f"paid_date_{member_id}"] = f"{test_year}-03-02"
        r = client.post("/finance/monthly-contributions", data=form, follow_redirects=True)
        check("Monatsbeiträge-Import B: Bestätigen in Schritt 2 ohne Fehler", r.status_code == 200 and b"Internal Server" not in r.data)
        with app.app_context():
            batch, payments, entries, transactions = month_state(3)
            check("Monatsbeiträge-Import B: Monat nach Bestätigung abgeschlossen", batch.status == "finalized", batch.status)
            check("Monatsbeiträge-Import B: importierter Betrag lässt sich nicht herabsetzen",
                  payments[first_id].paid_cents == rate, f"{payments[first_id].paid_cents}")
            check("Monatsbeiträge-Import B: nur der Rest wird gebucht (eine Kassenbuchung je Mitglied)",
                  len(entries) == len(member_ids), f"{len(entries)} statt {len(member_ids)}")
            check("Monatsbeiträge-Import B: genau eine Kontobuchung für den in Schritt 2 bestätigten Beitrag",
                  len(transactions) == 1 and transactions[0].amount_cents == rate, f"{[t.amount_cents for t in transactions]}")
            new_entry = next((e for e in entries if e.source_document_id is None), None)
            check("Monatsbeiträge-Import B: neue Kassenbuchung ist mit der Zahlung verknüpft",
                  new_entry is not None and new_entry.monthly_contribution_payment_id == payments[last_id].id)

        # C) Storno einer importierten Beitragsbuchung -> Beitrag wieder offen.
        make_statement(4, [first_id])
        import_all_rows(4, [first_id])
        with app.app_context():
            _, payments, entries, _ = month_state(4)
            entry_id = entries[0].id if entries else None
            check("Monatsbeiträge-Import C: Beitrag nach Import bezahlt", payments.get(first_id) is not None and payments[first_id].paid_cents == rate)
        if entry_id:
            voided_entry_ids.append(entry_id)
            client.post(f"/cashbook/{entry_id}/void", data={"void_reason": f"{marker} Storno-Test"}, follow_redirects=True)
        with app.app_context():
            batch, payments, _, _ = month_state(4)
            payment = payments.get(first_id)
            check("Monatsbeiträge-Import C: nach Storno wieder offen (0 €, ohne Datum)",
                  payment is not None and payment.paid_cents == 0 and payment.paid_date is None and batch.status == "draft",
                  f"{payment.paid_cents if payment else None} / {payment.paid_date if payment else None}")

        # D) Altbuchung (Import ohne Verknüpfung) per Knopf in Schritt 2 übernehmen.
        doc_id = make_statement(5, [first_id])
        with app.app_context():
            db.session.add(CashbookEntry(
                booking_date=datetime(test_year, 5, 2).date(), direction="income", account="bank",
                amount_cents=rate, category="Mitgliedsbeitrag", person=member_names[first_id],
                reason=f"{marker} Altbuchung", source_document_id=doc_id, source_row_index=1,
            ))
            db.session.commit()
        body = client.get(f"/finance/monthly-contributions?month={test_year}-05").get_data(as_text=True)
        check("Monatsbeiträge-Import D: Schritt 2 bietet 'Aus Kontoauszug übernehmen' an",
              "Aus Kontoauszug übernehmen" in body and 'value="link_imported"' in body)
        client.post("/finance/monthly-contributions", data={"month": f"{test_year}-05", "action": "link_imported"}, follow_redirects=True)
        with app.app_context():
            batch, payments, entries, _ = month_state(5)
            check("Monatsbeiträge-Import D: Altbuchung als bezahlt eingetragen und verknüpft",
                  payments.get(first_id) is not None and payments[first_id].paid_cents == rate
                  and len(entries) == 1 and entries[0].monthly_contribution_payment_id == payments[first_id].id)
        body = client.get(f"/finance/monthly-contributions?month={test_year}-05").get_data(as_text=True)
        check("Monatsbeiträge-Import D: Knopf danach nicht mehr angeboten", 'value="link_imported"' not in body)

        def step2_post(month, paid_ids, action="save"):
            form = {"month": f"{test_year}-{month:02d}", "account": "bank", "action": action}
            for member_id in member_ids:
                form[f"expected_{member_id}"] = euro(rate)
                form[f"paid_{member_id}"] = euro(rate) if member_id in paid_ids else "0"
                form[f"paid_date_{member_id}"] = f"{test_year}-{month:02d}-03"
            return client.post("/finance/monthly-contributions", data=form, follow_redirects=True)

        def add_legacy_entry(month, person):
            """Import-Buchung ohne Verknüpfung (wie vor dieser Version übernommen)."""
            doc = make_statement(month, [first_id])
            with app.app_context():
                db.session.add(CashbookEntry(
                    booking_date=datetime(test_year, month, 2).date(), direction="income", account="bank",
                    amount_cents=rate, category="Mitgliedsbeitrag", person=person,
                    reason=f"{marker} Altbuchung", source_document_id=doc, source_row_index=1,
                ))
                db.session.commit()

        # E) Ohne Import: Abschluss in Schritt 2 wie bisher (je Mitglied eine Kassen- und Kontobuchung).
        r = step2_post(6, member_ids)
        with app.app_context():
            batch, _, entries, transactions = month_state(6)
            check("Monatsbeiträge ohne Import E: Abschluss bucht wie bisher je Mitglied einmal",
                  batch is not None and batch.status == "finalized" and len(entries) == len(member_ids)
                  and len(transactions) == len(member_ids) and all(t.amount_cents == rate for t in transactions),
                  f"{batch.status if batch else None}, {len(entries)} Einträge, {len(transactions)} Kontobuchungen")

        # F) Altbuchung ohne Verknüpfung + "Prüfung speichern" statt Knopf: wird automatisch
        #    eingetragen, KEINE Doppelbuchung (Prüfbericht H1).
        add_legacy_entry(7, member_names[first_id])
        r = step2_post(7, member_ids)
        with app.app_context():
            batch, payments, entries, transactions = month_state(7)
            check("Monatsbeiträge-Import F: Speichern trägt Altbuchung automatisch ein, keine Doppelbuchung",
                  batch.status == "finalized" and len(entries) == len(member_ids) and len(transactions) == len(member_ids) - 1,
                  f"{batch.status}, {len(entries)} Einträge, {len(transactions)} Kontobuchungen")

        # G) Nicht zuordenbare Import-Buchung blockiert den Abschluss in Schritt 2.
        add_legacy_entry(8, f"{marker} Unbekannte Person")
        r = step2_post(8, member_ids)
        with app.app_context():
            batch, _, entries, transactions = month_state(8)
            check("Monatsbeiträge-Import G: nicht zuordenbare Buchung verhindert den Abschluss",
                  batch.status == "draft" and len(entries) == 1 and len(transactions) == 0,
                  f"{batch.status}, {len(entries)} Einträge, {len(transactions)} Kontobuchungen")
        check("Monatsbeiträge-Import G: deutlicher Hinweis", "Monat nicht abgeschlossen" in r.get_data(as_text=True))

        # H) Von Hand eingetragener Betrag + Import desselben Mitglieds: Hinweis, kein
        #    automatischer Abschluss; erst das nächste Speichern schließt ab.
        step2_post(9, member_ids[:-1])
        make_statement(9, [first_id, last_id])
        r = import_all_rows(9, [first_id, last_id])
        html = r.get_data(as_text=True)
        with app.app_context():
            batch, payments, _, _ = month_state(9)
            check("Monatsbeiträge-Import H: Hinweis 'als dieselbe Zahlung gewertet'", "als dieselbe Zahlung gewertet" in html)
            check("Monatsbeiträge-Import H: Monat trotz vollständiger Zahlung nicht automatisch abgeschlossen",
                  batch.status == "draft" and payments[last_id].paid_cents == rate, batch.status)
        step2_post(9, member_ids)
        with app.app_context():
            batch, _, entries, transactions = month_state(9)
            check("Monatsbeiträge-Import H: Speichern schließt ab, keine Doppelbuchung",
                  batch.status == "finalized" and len(entries) == len(member_ids) and len(transactions) == len(member_ids) - 2,
                  f"{batch.status}, {len(entries)} Einträge, {len(transactions)} Kontobuchungen")
    finally:
        with app.app_context():
            from models import AuditLog

            batch_ids = [b.id for b in MonthlyContributionBatch.query.filter_by(year=test_year).all()]
            payment_ids = [p.id for p in MonthlyContributionPayment.query.filter(MonthlyContributionPayment.batch_id.in_(batch_ids)).all()] if batch_ids else []
            entry_ids = [e.id for e in CashbookEntry.query.filter(CashbookEntry.booking_date.between(start, end)).all()]
            for object_type, ids in (
                ("MonthlyContributionBatch", batch_ids), ("MonthlyContributionPayment", payment_ids),
                ("CashbookEntry", entry_ids), ("Document", document_ids),
            ):
                if ids:
                    AuditLog.query.filter(AuditLog.object_type == object_type, AuditLog.object_id.in_(ids)).delete(synchronize_session=False)
            if batch_ids:
                MonthlyContributionPayment.query.filter(MonthlyContributionPayment.batch_id.in_(batch_ids)).delete(synchronize_session=False)
                MonthlyContributionBatch.query.filter(MonthlyContributionBatch.id.in_(batch_ids)).delete(synchronize_session=False)
            CashbookEntry.query.filter(CashbookEntry.booking_date.between(start, end)).delete(synchronize_session=False)
            AccountTransaction.query.filter(AccountTransaction.booking_date.between(start, end)).delete(synchronize_session=False)
            for entry_id in voided_entry_ids:
                AccountTransaction.query.filter(
                    AccountTransaction.category == "cashbook_void",
                    AccountTransaction.description.like(f"Storno Kassenbuch #{entry_id}:%"),
                ).delete(synchronize_session=False)
            CsvImportRule.query.filter(CsvImportRule.learning_key.like(f"%{marker}%")).delete(synchronize_session=False)
            if document_ids:
                Document.query.filter(Document.id.in_(document_ids)).delete(synchronize_session=False)
            for member in Member.query.filter(Member.id.in_(list(value_days))).all():
                member.monthly_value_day = value_days[member.id]
            db.session.commit()
        for target in stored_files:
            try:
                target.unlink()
            except OSError:
                pass


def check_booking_consistency(client):
    """"Monatsabschluss Bank" und "Monatsbeiträge" laufen Hand in Hand:
    - Namenserkennung berücksichtigt den Betrag (ein Beitrag = ein Mitglied) und
      wählt bei Gleichstand nicht selbst;
    - der Lernschlüssel enthält den Zahler (gleicher Zweck, andere Person);
    - übernommene Beiträge stehen in "Monatsbeiträge" als "gebucht (Kontoauszug)",
      noch nicht übernommene als "noch nicht gebucht"; beide Seiten zeigen dieselben Zahlen;
    - dieselbe Buchung aus einem zweiten Kontoauszug-Dokument desselben Monats wird nicht
      noch einmal angeboten und nicht doppelt gebucht;
    - ein Mitgliedsbeitrag ohne Person wird nicht gebucht.
    Testdaten liegen im Jahr 2097 und werden am Ende wieder entfernt."""
    from pathlib import Path
    from models import (
        Document, CashbookEntry, AccountTransaction, CsvImportRule, Member,
        MonthlyContributionBatch, MonthlyContributionPayment,
    )
    from services.csv_import_matching import suggest_for_row, learn_from_confirmation, normalize_learning_key
    from routes.monthly_contributions import build_csv_import_review_rows

    marker = "SELBSTTESTKONSISTENZ"
    test_year = 2097
    start, end = datetime(test_year, 1, 1).date(), datetime(test_year, 12, 31).date()
    document_ids, stored_files, temp_member_ids = [], [], []
    value_days = {}

    try:
        # --- 1) Namenserkennung mit Betrag, Lernschlüssel mit Zahler ---
        with app.app_context():
            temp_members = [
                Member(first_name="Selbsttestu", last_name="Pruefling", active=True),
                Member(first_name="Selbsttesth", last_name="Zufallsname", active=True),
            ]
            db.session.add_all(temp_members)
            db.session.commit()
            temp_member_ids.extend(m.id for m in temp_members)

            text = "Selbsttestu und Selbsttesth Pruefling"
            without_fee = suggest_for_row("Überw.", text, 2000, "")
            check("Betragserkennung: ohne Monatsbeitrag bleiben beide Namenstreffer (wie bisher)",
                  len(without_fee["suggested_persons"]) == 2, f"{without_fee['suggested_persons']}")
            one_fee = suggest_for_row("Überw.", text, 2000, "", 2000)
            check("Betragserkennung: ein Monatsbeitrag = nur das Mitglied mit Vor- und Nachname",
                  len(one_fee["suggested_persons"]) == 1 and "Selbsttestu" in one_fee["suggested_persons"][0],
                  f"{one_fee['suggested_persons']}")
            two_fees = suggest_for_row("Überw.", text, 4000, "", 2000)
            check("Betragserkennung: zwei Monatsbeiträge = beide Mitglieder",
                  len(two_fees["suggested_persons"]) == 2, f"{two_fees['suggested_persons']}")

            third = Member(first_name="Selbsttesth", last_name="Pruefling", active=True)
            db.session.add(third)
            db.session.commit()
            temp_member_ids.append(third.id)
            ambiguous = suggest_for_row("Überw.", text, 2000, "", 2000)
            check("Betragserkennung: zwei gleich gute Treffer, ein Beitrag - keine Person vorbelegt, Auswahl nötig",
                  ambiguous.get("needs_choice") is True and ambiguous["suggested_persons"] == [] and ambiguous["person"] == "",
                  f"{ambiguous}")

            learn_from_confirmation("GUTSCHR", f"{marker} Kegelkasse", "Mitgliedsbeitrag", "Selbsttestu Pruefling", "Zahler Alpha")
            db.session.add(CsvImportRule(
                learning_key=normalize_learning_key("GUTSCHR", f"{marker} Bahn"), category="Bahnkosten", person=None))
            db.session.add(CsvImportRule(
                learning_key=normalize_learning_key("GUTSCHR", f"{marker} Altregel"),
                category="Mitgliedsbeitrag", person="Selbsttestu Pruefling"))
            db.session.commit()
            same_payer = suggest_for_row("GUTSCHR", f"{marker} Kegelkasse", 2000, "Zahler Alpha")
            other_payer = suggest_for_row("GUTSCHR", f"{marker} Kegelkasse", 2000, "Zahler Beta")
            check("Lernschlüssel: derselbe Zahler wird als 'gelernt' erkannt", same_payer["confidence"] == "learned")
            check("Lernschlüssel: anderer Zahler mit gleichem Zweck erbt die Person NICHT",
                  other_payer["confidence"] != "learned" and "Selbsttestu" not in (other_payer.get("person") or ""),
                  f"{other_payer['confidence']} / {other_payer.get('person')}")
            legacy_plain = suggest_for_row("GUTSCHR", f"{marker} Bahn", -1000, "Irgendwer")
            legacy_person = suggest_for_row("GUTSCHR", f"{marker} Altregel", 2000, "Irgendwer")
            check("Lernschlüssel: alte Regel ohne Person gilt weiter", legacy_plain["confidence"] == "learned"
                  and legacy_plain["category"] == "Bahnkosten", f"{legacy_plain['confidence']}")
            check("Lernschlüssel: alte Regel mit fester Person gilt nicht für beliebige Zahler",
                  legacy_person["confidence"] != "learned", f"{legacy_person['confidence']}")

        # --- 2) Zusammenspiel beider Seiten ---
        with app.app_context():
            from app import active_database_info, current_rate_cents

            members = Member.query.filter(Member.active == True, ~Member.id.in_(temp_member_ids)).order_by(Member.id).all()  # noqa: E712
            names = [m.display_name() for m in members]
            if len(members) < 3 or len(set(names)) != len(names):
                check("Monatsbeiträge-Zusammenspiel: mind. 3 aktive Mitglieder mit eindeutigem Namen", False, f"{len(members)}")
                return
            # Die Testmitglieder aus 1) sind aktiv und würden als Mitglieder des Monats mitzählen.
            for temp_id in temp_member_ids:
                temp = db.session.get(Member, temp_id)
                if temp:
                    temp.active = False
            db.session.commit()
            member_ids = [m.id for m in members]
            member_names = dict(zip(member_ids, names))
            value_days = {m.id: m.monthly_value_day for m in members}
            rate = current_rate_cents("monthly_fee", datetime(test_year, 2, 1).date())
            if not rate or rate <= 0:
                check("Monatsbeiträge-Zusammenspiel: Monatsbeitrag > 0 hinterlegt", False, f"Satz: {rate}")
                return
            documents_dir = Path(active_database_info()["documents_path"])
            documents_dir.mkdir(parents=True, exist_ok=True)

        n = len(member_ids)

        def euro(cents):
            return f"{cents // 100},{cents % 100:02d}"

        def payer(index):
            # Ziffern fallen im Lernschlüssel weg, deshalb Buchstaben statt Zahlen.
            return "Zahler " + "".join(chr(97 + int(d)) for d in str(index))

        def make_statement(month, ids, tag):
            lines = ["Datum;Buchungstext;Verwendungszweck;Beguenstigter/Zahlungspflichtiger;Betrag"]
            for position, member_id in enumerate(ids, start=1):
                lines.append(f"02.{month:02d}.{test_year};Gutschrift;{marker} Beitrag;{payer(member_ids.index(member_id) + 1)};{euro(rate)}")
            with app.app_context():
                stored = f"selftest_konsistenz_{test_year}_{month:02d}_{tag}.csv"
                target = documents_dir / stored
                target.write_text("\n".join(lines) + "\n", encoding="utf-8")
                stored_files.append(target)
                document = Document(
                    title="Selbsttest Kontoauszug Konsistenz", category="Kontoauszug CSV",
                    document_date=datetime(test_year, month, 1).date(),
                    description="Automatischer Selbsttest - bitte ignorieren",
                    original_filename=f"selftest_konsistenz_{month:02d}_{tag}.csv", stored_filename=stored,
                    mime_type="text/csv", file_size=target.stat().st_size,
                )
                db.session.add(document)
                db.session.commit()
                document_ids.append(document.id)
                return document.id

        def import_rows(month, ids):
            data = {"month": f"{test_year:04d}-{month:02d}", "take": [str(i) for i in range(1, len(ids) + 1)]}
            for i, member_id in enumerate(ids, start=1):
                data[f"category_{i}"] = "Mitgliedsbeitrag"
                data[f"person_{i}"] = member_names[member_id]
            return client.post("/finance/monthly-bank-closing/csv-import", data=data, follow_redirects=True)

        def contribution_entries(month):
            return CashbookEntry.query.filter(
                CashbookEntry.category == "Mitgliedsbeitrag", CashbookEntry.is_void == False,  # noqa: E712
                CashbookEntry.booking_date.between(datetime(test_year, month, 1).date(), datetime(test_year, month, 28).date()),
            ).all()

        # A) Voller Monat per Kontoauszug: beide Seiten zeigen "gebucht".
        make_statement(2, member_ids, "a")
        import_rows(2, member_ids)
        body = client.get(f"/finance/monthly-contributions?month={test_year}-02").get_data(as_text=True)
        check("Zusammenspiel A: Monatsbeiträge zeigt jedes Mitglied als 'gebucht (Kontoauszug)'",
              body.count("gebucht (Kontoauszug)") == n, f"{body.count('gebucht (Kontoauszug)')} von {n}")
        check("Zusammenspiel A: Kennzahl 'Im Kassenbuch gebucht' = alle", f"<strong>{n} / {n}</strong>" in body)
        bank = client.get(f"/finance/monthly-bank-closing?month={test_year}-02").get_data(as_text=True)
        check("Zusammenspiel A: Monatsabschluss Bank nennt dieselben Zahlen",
              f"{n} / {n} bezahlt, Monat verbucht" in bank and f"({n} / {n})" in bank)

        # B) Zweites Dokument desselben Monats (z. B. erneut hochgeladen): keine Doppelbuchung.
        doc2_id = make_statement(2, member_ids, "b")
        with app.app_context():
            _, review = build_csv_import_review_rows(db.session.get(Document, doc2_id))
            check("Zusammenspiel B: alle Zeilen des zweiten Dokuments gelten als bereits übernommen",
                  len(review) == n and all(r["already_imported"] and r["imported_elsewhere"] for r in review),
                  f"{[(r['already_imported'], r['imported_elsewhere']) for r in review][:3]}")
        before = len(contribution_entries(2))
        import_rows(2, member_ids)
        with app.app_context():
            check("Zusammenspiel B: erneuter Import bucht nichts doppelt", len(contribution_entries(2)) == before,
                  f"{len(contribution_entries(2))} statt {before}")

        # C) Lernen je Zahler: gleicher Zweck, jede Zeile bekommt IHRE Person.
        doc3_id = make_statement(3, member_ids[:-1], "a")
        with app.app_context():
            _, review = build_csv_import_review_rows(db.session.get(Document, doc3_id))
            correct = [
                r["person"] == member_names[member_ids[i]] and r["confidence"] == "learned"
                for i, r in enumerate(review)
            ]
            check("Zusammenspiel C: gleicher Zweck, aber jede Zeile erkennt ihre eigene gelernte Person",
                  len(review) == n - 1 and all(correct), f"{sum(correct)} von {len(review)}")
        import_rows(3, member_ids[:-1])
        body = client.get(f"/finance/monthly-contributions?month={test_year}-03").get_data(as_text=True)
        check("Zusammenspiel C: Teil-Monat: n-1 'gebucht (Kontoauszug)', das fehlende Mitglied 'offen' (nichts zu buchen)",
              body.count("gebucht (Kontoauszug)") == n - 1 and body.count("noch nicht gebucht") == 0 and ">offen<" in body,
              f"{body.count('gebucht (Kontoauszug)')} / {body.count('noch nicht gebucht')}")
        # Von Hand eingetragen, aber nur gespeichert (nicht abgeschlossen): bezahlt, noch nicht gebucht.
        form = {"month": f"{test_year}-05", "account": "bank", "action": "save"}
        for i, member_id in enumerate(member_ids):
            form[f"expected_{member_id}"] = euro(rate)
            form[f"paid_{member_id}"] = euro(rate) if i == 0 else "0"
            form[f"paid_date_{member_id}"] = f"{test_year}-05-03"
        client.post("/finance/monthly-contributions", data=form, follow_redirects=True)
        body = client.get(f"/finance/monthly-contributions?month={test_year}-05").get_data(as_text=True)
        check("Zusammenspiel C: von Hand eingetragen, Monat offen = 'noch nicht gebucht'",
              body.count("noch nicht gebucht") == 1 and body.count("gebucht (Kontoauszug)") == 0,
              f"{body.count('noch nicht gebucht')} / {body.count('gebucht (Kontoauszug)')}")
        bank = client.get(f"/finance/monthly-bank-closing?month={test_year}-03").get_data(as_text=True)
        check("Zusammenspiel C: Monatsabschluss Bank zeigt denselben Teilstand",
              f"{n - 1} / {n} bezahlt, {n - 1} gebucht" in bank, "Text nicht gefunden")

        # D) Mitgliedsbeitrag ohne Person wird nicht gebucht.
        make_statement(4, member_ids[:1], "a")
        r = client.post("/finance/monthly-bank-closing/csv-import", data={
            "month": f"{test_year}-04", "take": ["1"], "category_1": "Mitgliedsbeitrag", "person_1": "",
        }, follow_redirects=True)
        with app.app_context():
            check("Zusammenspiel D: Mitgliedsbeitrag ohne Person wird nicht gebucht", len(contribution_entries(4)) == 0,
                  f"{len(contribution_entries(4))}")
        check("Zusammenspiel D: deutlicher Hinweis", "kein Mitglied gewählt" in r.get_data(as_text=True))
    finally:
        with app.app_context():
            from models import AuditLog

            batch_ids = [b.id for b in MonthlyContributionBatch.query.filter_by(year=test_year).all()]
            payment_ids = [p.id for p in MonthlyContributionPayment.query.filter(MonthlyContributionPayment.batch_id.in_(batch_ids)).all()] if batch_ids else []
            entry_ids = [e.id for e in CashbookEntry.query.filter(CashbookEntry.booking_date.between(start, end)).all()]
            for object_type, ids in (
                ("MonthlyContributionBatch", batch_ids), ("MonthlyContributionPayment", payment_ids),
                ("CashbookEntry", entry_ids), ("Document", document_ids),
            ):
                if ids:
                    AuditLog.query.filter(AuditLog.object_type == object_type, AuditLog.object_id.in_(ids)).delete(synchronize_session=False)
            if batch_ids:
                MonthlyContributionPayment.query.filter(MonthlyContributionPayment.batch_id.in_(batch_ids)).delete(synchronize_session=False)
                MonthlyContributionBatch.query.filter(MonthlyContributionBatch.id.in_(batch_ids)).delete(synchronize_session=False)
            CashbookEntry.query.filter(CashbookEntry.booking_date.between(start, end)).delete(synchronize_session=False)
            AccountTransaction.query.filter(AccountTransaction.booking_date.between(start, end)).delete(synchronize_session=False)
            CsvImportRule.query.filter(CsvImportRule.learning_key.like(f"%{marker}%")).delete(synchronize_session=False)
            if document_ids:
                Document.query.filter(Document.id.in_(document_ids)).delete(synchronize_session=False)
            for member in Member.query.filter(Member.id.in_(list(value_days))).all():
                member.monthly_value_day = value_days[member.id]
            if temp_member_ids:
                Member.query.filter(Member.id.in_(temp_member_ids)).delete(synchronize_session=False)
            db.session.commit()
        for target in stored_files:
            try:
                target.unlink()
            except OSError:
                pass
    check("Selbsttest-Daten (Zusammenspiel Monatsabschluss/Monatsbeiträge) aufgeräumt", True)


def check_security_hardening(admin_id):
    """Sicherheitsfixes aus der Fehlerprüfung (T1, T7, T9, T10):
    - T7: Mitgliederliste ist für die Rolle "Mitglied" gesperrt (403);
    - T9: Ein deaktiviertes Konto ist mit bestehender Sitzung sofort abgemeldet;
    - T10: Ein Kassierer kann das Login eines Admins weder ändern noch das Admin-Mitglied
      löschen; ein normales Mitglied kann er weiter pflegen;
    - T1: Der Reset-Link in der Mail nutzt PUBLIC_BASE_URL, nicht den Host-Header.
    Läuft bewusst außerhalb von "with app.test_client()": der äußere Client behält sonst seine
    Admin-Anmeldung im Flask-Kontext, und alle Anfragen oben liefen faktisch als Admin.
    Alle Testdaten werden am Ende wieder entfernt."""
    import sys
    from werkzeug.security import generate_password_hash
    from models import Member, PasswordResetToken

    appmod = sys.modules["app"]
    tag = "KKSec"
    created = {}

    def make_user(name, role, active=True, email=None):
        user = User(username=f"{tag}_{name}", password_hash=generate_password_hash("x"), role=role,
                    active=active, email=email)
        db.session.add(user)
        db.session.flush()
        return user

    with app.app_context():
        cashier = make_user("cashier", "cashier")
        member_user = make_user("member", "member")
        locked = make_user("locked", "member", active=False)
        admin2 = make_user("admin2", "admin")
        normal = make_user("normal", "member")
        reset_user = make_user("reset", "member", email="kksec@example.invalid")
        m_admin = Member(first_name=tag, last_name="AdminMitglied", active=True, user_id=admin2.id)
        m_normal = Member(first_name=tag, last_name="NormalMitglied", active=True, user_id=normal.id)
        db.session.add_all([m_admin, m_normal])
        db.session.commit()
        created = {
            "cashier": cashier.id, "member": member_user.id, "locked": locked.id, "admin2": admin2.id,
            "normal": normal.id, "reset": reset_user.id, "m_admin": m_admin.id, "m_normal": m_normal.id,
        }

    def as_user(user_id):
        c = app.test_client()
        with c.session_transaction() as sess:
            fake_login(sess, user_id)
            sess["_fresh"] = True
        return c

    try:
        # T7
        r = as_user(created["member"]).get("/members")
        check("T7: Mitgliederliste für Rolle Mitglied gesperrt", r.status_code == 403, f"Status {r.status_code}")
        r = as_user(created["cashier"]).get("/members")
        check("T7: Mitgliederliste für Kassierer weiter erreichbar", r.status_code == 200, f"Status {r.status_code}")

        # T9
        r = as_user(created["locked"]).get("/", follow_redirects=False)
        check("T9: deaktiviertes Konto mit alter Sitzung wird abgemeldet",
              r.status_code in (301, 302) and "login" in r.headers.get("Location", ""),
              f"Status {r.status_code}, Ziel {r.headers.get('Location')}")

        # T10
        cashier_client = as_user(created["cashier"])
        cashier_client.post(f"/members/{created['m_admin']}/edit", data={
            "first_name": tag, "last_name": "AdminMitglied", "email": "", "note": "", "active": "on",
            "username": f"{tag}_admin2", "role": "member", "password": "NeuesPasswort1!",
        }, follow_redirects=True)
        with app.app_context():
            u = db.session.get(User, created["admin2"])
            unchanged = u.role == "admin" and bool(u.active)
        check("T10: Kassierer kann Login/Rolle eines Admins nicht ändern", unchanged)

        cashier_client.post(f"/members/{created['m_admin']}/delete", follow_redirects=True)
        with app.app_context():
            still = db.session.get(Member, created["m_admin"]) is not None and db.session.get(User, created["admin2"]) is not None
        check("T10: Kassierer kann Mitglied mit Admin-Login nicht löschen", still)

        cashier_client.post(f"/members/{created['m_normal']}/edit", data={
            "first_name": tag, "last_name": "NormalMitglied2", "email": "", "note": "", "active": "on",
        }, follow_redirects=True)
        with app.app_context():
            m = db.session.get(Member, created["m_normal"])
            u = db.session.get(User, created["normal"])
            ok = m.last_name == "NormalMitglied2" and not u.active
        check("T10: Kassierer kann normales Mitglied weiter pflegen (Login deaktivieren)", ok)

        # Letzter aktiver Admin
        from routes.members import is_last_active_admin
        with app.app_context():
            admins = User.query.filter_by(role="admin", active=True).all()
            check("T10: einziger aktiver Admin wird erkannt", (len(admins) != 1) or is_last_active_admin(admins[0]))
            check("T10: Nicht-Admin gilt nie als letzter Admin", not is_last_active_admin(db.session.get(User, created["cashier"])))

        # T1
        sent = []
        original_mail = appmod.send_system_mail
        appmod.send_system_mail = lambda to, subject, body, *a, **k: (sent.append(body) or (True, "ok"))
        old_base = os.environ.get("PUBLIC_BASE_URL")
        os.environ["PUBLIC_BASE_URL"] = "https://kegelkasse.example.test"
        try:
            as_user(created["cashier"])
            anon = app.test_client()
            forgot = anon.post("/password-forgot", data={"lookup": f"{tag}_reset"},
                               headers={"Host": "evil.example", "X-Forwarded-Host": "evil.example"})
        finally:
            appmod.send_system_mail = original_mail
            if old_base is None:
                os.environ.pop("PUBLIC_BASE_URL", None)
            else:
                os.environ["PUBLIC_BASE_URL"] = old_base
        body = sent[0] if sent else ""
        check("T1: Reset-Link nutzt PUBLIC_BASE_URL", "https://kegelkasse.example.test/" in body,
              f"Status {forgot.status_code}, Mails {len(sent)}, Text {body[:120]!r}")
        check("T1: gefälschter Host-Header taucht im Link nicht auf", "evil.example" not in body)

        # Admin selbst darf weiterhin (Positivfall)
        as_user(admin_id).post(f"/members/{created['m_normal']}/delete", follow_redirects=True)
        with app.app_context():
            gone = db.session.get(Member, created["m_normal"]) is None
        check("T10: Admin kann ein Mitglied weiter löschen", gone)
    finally:
        with app.app_context():
            ids = [v for k, v in created.items() if k in ("cashier", "member", "locked", "admin2", "normal", "reset")]
            PasswordResetToken.query.filter(PasswordResetToken.user_id.in_(ids)).delete(synchronize_session=False)
            AuditLog.query.filter(AuditLog.object_type == "Member",
                                  AuditLog.object_id.in_([created["m_admin"], created["m_normal"]])).delete(synchronize_session=False)
            AuditLog.query.filter(AuditLog.object_type == "User", AuditLog.object_id.in_(ids)).delete(synchronize_session=False)
            Member.query.filter(Member.id.in_([created["m_admin"], created["m_normal"]])).delete(synchronize_session=False)
            User.query.filter(User.id.in_(ids)).delete(synchronize_session=False)
            db.session.commit()
        with app.app_context():
            left = User.query.filter(User.username.like(f"{tag}_%")).count() + Member.query.filter(Member.first_name == tag).count()
        check("Selbsttest-Daten (Sicherheitsfixes) aufgeräumt", left == 0, f"{left} Reste")


def check_pwa():
    """PWA: Manifest, Service Worker und Offline-Seite sind ohne Anmeldung abrufbar, der
    Service Worker deckt die ganze App ab und die Seiten enthalten die Einbindung."""
    import json

    anon = app.test_client()  # bewusst ohne Anmeldung

    r = anon.get("/manifest.webmanifest")
    manifest = json.loads(r.get_data(as_text=True)) if r.status_code == 200 else {}
    check("PWA: Manifest ohne Anmeldung abrufbar", r.status_code == 200 and "manifest+json" in r.headers.get("Content-Type", ""))
    sizes = {icon.get("sizes") for icon in manifest.get("icons", [])}
    check(
        "PWA: Manifest installierbar (standalone, Icons 192+512)",
        manifest.get("display") == "standalone" and {"192x192", "512x512"} <= sizes and bool(manifest.get("start_url")),
        f"{manifest.get('display')} {sizes}",
    )
    icons_ok = all(anon.get(icon["src"]).status_code == 200 for icon in manifest.get("icons", []))
    check("PWA: alle Manifest-Icons ladbar", bool(manifest.get("icons")) and icons_ok)

    r = anon.get("/service-worker.js")
    js = r.get_data(as_text=True)
    check(
        "PWA: Service Worker unter / mit Scope-Freigabe",
        r.status_code == 200 and "javascript" in r.headers.get("Content-Type", "") and r.headers.get("Service-Worker-Allowed") == "/",
        f"{r.status_code} {r.headers.get('Service-Worker-Allowed')}",
    )
    check(
        "PWA: Service Worker speichert keine Seiten (nur /static/ + Offline-Seite)",
        'request.mode === "navigate"' in js and "cache.put" in js and js.count("cache.put") == 1 and "STATIC_PREFIX" in js,
    )

    r = anon.get("/offline")
    check("PWA: Offline-Seite abrufbar", r.status_code == 200 and "Keine Verbindung" in r.get_data(as_text=True))

    html = anon.get("/login", follow_redirects=True).get_data(as_text=True)
    check(
        "PWA: Seiten binden Manifest, Apple-Icon und Service-Worker-Registrierung ein",
        'rel="manifest"' in html and "apple-touch-icon" in html and "serviceWorker.register" in html,
    )
    # Der Button ist standardmäßig unsichtbar (am PC bleibt er es) und wird nur per Skript auf
    # Handys/Tablets eingeblendet.
    check(
        "PWA: Button 'App installieren' standardmäßig ausgeblendet, Einblenden nur auf Mobilgeräten",
        'id="installBtn"' in html and ".install-btn { display:none" in html and "if (standalone || !isMobile || !touch) { return; }" in html,
    )
    # Der Button steht in einer eigenen Zeile unter Name und Version (am Handy sonst rechts abgeschnitten)
    # und hat den gleichen Gelbton wie der Update-Hinweis, nicht mehr Grün.
    check(
        "PWA: Button 'App installieren' unter Name/Version, im gleichen Gelb wie der Update-Hinweis",
        html.index('class="brand-line"') < html.index('id="installBtn"')
        and ".install-btn { display:none" in html
        and "background:#fbbf24; border:1px solid #f59e0b" in html.split(".install-btn {", 1)[1].split("}", 1)[0],
    )
    # Firefox (Android): Menü -> "Mehr" -> "App zum Startbildschirm hinzufügen"
    check(
        "PWA: Firefox-Anleitung 'Mehr' -> 'App zum Startbildschirm hinzufügen'",
        '/Firefox/.test(ua)' in html
        and 'öffnen, \\"Mehr\\" antippen und \\"App zum Startbildschirm hinzufügen\\" wählen' in html,
    )


def run():
    from config import get_active_database_profile

    profile = get_active_database_profile()
    if profile == "production" and os.getenv("KEGELKASSE_ALLOW_TEST_ON_PRODUCTION") != "1":
        print(
            "ABGEBROCHEN: aktive Datenbank ist 'production' (die echte Vereinsdatenbank), "
            "nicht die Demo-Datenbank. Dieses Skript legt/ändert/löscht testweise echte "
            "Datensätze (auch wenn es sie danach wieder aufräumt) - das soll nur gegen "
            "die Demo-Datenbank laufen, z. B. im Demo-Container: "
            "docker exec kegelkasse-demo python3 tests/run_checks.py - oder falls das "
            "wirklich gewollt ist: KEGELKASSE_ALLOW_TEST_ON_PRODUCTION=1 setzen."
        )
        sys.exit(2)

    with app.app_context():
        admin = User.query.filter_by(role="admin", active=True).first()
    if not admin:
        print("ABGEBROCHEN: kein aktiver Admin-Benutzer gefunden, gegen den getestet werden könnte.")
        sys.exit(2)

    with app.test_client() as client:
        with client.session_transaction() as sess:
            fake_login(sess, admin.id)
            sess["_fresh"] = True

        check_get_routes(client)
        check_document_download_preview(client)
        check_account_edit(client, admin.id, admin.username)
        check_password_forgot(client, admin.id, admin.username)
        check_admin_setting_toggle(client)
        check_backup_lifecycle(client)
        check_event_lifecycle(client)
        check_event_view_no_side_effects(client)
        check_csv_import_review(client)
        check_member_name_resolution()
        check_import_monthly_contributions(client)
        check_booking_consistency(client)
        check_penalty_payment_void(client)
        check_ranking_ties(client)
        check_excused_participant_penalty_excluded(client)
        check_guest_penalty_policy(client)
        check_settings_card_order(client)
        check_guest_cashbook_marking(client)
        check_event_cashbook_reset(client)
        check_annual_closing_cutoff(client)
        check_penalty_bank_transfer(client)
        check_emergency_sheet(client)
        check_sheet_import(client)
        check_audit_log_cleanup(client)
        check_export_without_credentials(client)
        check_demo_transfer(client)  # zuletzt: meldet alte Sitzungen ab

    check_pwa()
    check_security_hardening(admin.id)
    check_block1_hardening(admin.id)
    check_web_security(admin.id)

    failed = [r for r in results if not r[1]]
    print()
    print(f"{len(results) - len(failed)}/{len(results)} Prüfungen bestanden.")
    if failed:
        print("Fehlgeschlagen:")
        for name, _, detail in failed:
            print(f"  - {name}: {detail}")
        sys.exit(1)
    sys.exit(0)


if __name__ == "__main__":
    run()
