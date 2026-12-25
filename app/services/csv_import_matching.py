"""CSV-Kontoauszug-Import: Vorschläge (Kategorie/Person) je CSV-Zeile mit
Konfidenz-Stufe, ein "Lerneffekt" für künftige ähnliche Zeilen, sowie ein
rein informativer Dubletten-Hinweis gegen bereits gebuchte Monatsbeiträge.

Verwendet von routes/monthly_contributions.py (Route
monthly_bank_closing_csv_import, Review-Tabelle "Buchungen prüfen &
übernehmen").
"""
import re
import unicodedata

from models import db, CsvImportRule, Member, MonthlyContributionBatch, MonthlyContributionPayment

CONFIDENCE_LEARNED = "learned"
CONFIDENCE_GUESSED = "guessed"
CONFIDENCE_NONE = "none"

# Namensteile unter dieser Länge werden für den Vermutet-Abgleich ignoriert -
# zu kurze Vor-/Nachnamen (z. B. "Al", "Ute") führen sonst zu willkürlichen
# Zufallstreffern in beliebigem Fließtext.
MIN_NAME_MATCH_LENGTH = 3

_DIGIT_RUN_RE = re.compile(r"\d+")
_WHITESPACE_RE = re.compile(r"\s+")

_UMLAUT_TRANSLATION = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "ae", "Ö": "oe", "Ü": "ue"})
_UMLAUT_PLAIN_TRANSLATION = str.maketrans({"ä": "a", "ö": "o", "ü": "u", "Ä": "a", "Ö": "o", "Ü": "u"})


def _fold(text, translation):
    # NFC zuerst: ein zerlegtes "ö" (o + Trema, kommt aus manchen Browsern und
    # PDF-Texten) würde sonst an der Umlaut-Tabelle vorbeilaufen und still zu "o".
    text = unicodedata.normalize("NFC", text or "").translate(translation).casefold()
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def _norm(text):
    """Vereinheitlicht Text für den Namensvergleich: Kleinschreibung, Umlaute
    als ae/oe/ue, ß als ss, Akzente entfernt. Banken schreiben Namen je nach
    Export unterschiedlich ("Lücke", "Luecke", "LUECKE", "Meßner", "Renè")."""
    return _fold(text, _UMLAUT_TRANSLATION)


def _norm_plain(text):
    """Wie _norm, aber Umlaute ohne "e" (ö -> o). Manche Banken lassen die
    Punkte einfach weg ("KOHLER" für Köhler, "MULLER" für Müller)."""
    return _fold(text, _UMLAUT_PLAIN_TRANSLATION)


def _name_variants(text):
    """Beide Schreibweisen eines Textes (ö -> oe und ö -> o)."""
    return {_norm(text), _norm_plain(text)}


def _haystacks(text):
    """Durchsuchbare Fassungen eines Buchungstextes (beide Umlaut-Schreibweisen)."""
    return tuple(_name_variants(text))


_PERSON_QUOTES_RE = re.compile(r"[„“”\"'‚‘’]")
_PERSON_HYPHEN_RE = re.compile(r"\s*-\s*")


def _person_keys(text):
    """Vergleichsschlüssel für einen ganzen Personennamen: Groß/klein,
    Umlaute (beide Schreibweisen), Akzente, Anführungszeichen, Leerzeichen
    und Leerzeichen um Bindestriche spielen keine Rolle."""
    text = _PERSON_QUOTES_RE.sub(" ", text or "")
    text = _PERSON_HYPHEN_RE.sub("-", text)
    text = _WHITESPACE_RE.sub(" ", text).strip()
    if not text:
        return set()
    return _name_variants(text)


def member_name_keys(member):
    """Alle Vergleichsschlüssel, unter denen ein Mitglied im Feld "Person"
    stehen kann: Anzeigename (mit Spitzname) und Vor- + Nachname ohne Spitzname."""
    keys = set()
    plain_name = f"{member.first_name or ''} {member.last_name or ''}"
    for name in (member.display_name(), plain_name):
        keys |= _person_keys(name)
    return keys


def resolve_member_by_person(person_text, members=None):
    """Findet zum Text im Feld "Person" (Kassenbuch, Lernregel) das Mitglied.

    Zuerst exakt über den Anzeigenamen, sonst über member_name_keys - so werden
    Einträge auch nach einer Umbenennung ("Mueller" -> "Müller", "Kohler" ->
    "Köhler") oder einem neuen Spitznamen noch erkannt. Nur ganze Namen zählen,
    keine Teiltreffer. Passt der Text auf mehr als ein Mitglied, gibt es keinen
    Treffer (None) - dann muss der Kassierer von Hand zuordnen.

    members: zu durchsuchende Mitglieder, Standard: alle aktiven.
    """
    text = (person_text or "").strip()
    if not text:
        return None
    if members is None:
        members = Member.query.filter_by(active=True).all()
    exact = [m for m in members if m.display_name() == text]
    if exact:
        return exact[0] if len(exact) == 1 else None
    keys = _person_keys(text)
    hits = [m for m in members if keys & member_name_keys(m)]
    return hits[0] if len(hits) == 1 else None


def normalize_learning_key(text, purpose, recipient=""):
    """Normalisiert Zahler + Buchungstext + Verwendungszweck zu einem stabilen Lernschlüssel.

    Ziffernfolgen (Belegnummern, Mandatsreferenzen, Referenznummern) werden
    entfernt, damit wiederkehrende Lastschriften/Daueraufträge mit leicht
    unterschiedlicher Referenznummer trotzdem denselben Schlüssel ergeben und
    damit als "gelernt" erkannt werden.

    Der Zahler (CSV-Spalte "Beguenstigter/Zahlungspflichtiger") steht vorn im
    Schlüssel: Viele Mitglieder überweisen mit gleichem Buchungstext und gleichem
    Zweck ("Kegelkasse"). Ohne den Zahler würde eine einmal bestätigte Person für
    alle diese Zeilen vorgeschlagen. Vorn, damit der Name beim Kürzen auf
    255 Zeichen nicht abgeschnitten wird.
    """
    combined = f"{recipient or ''} {text or ''} {purpose or ''}"
    combined = _DIGIT_RUN_RE.sub(" ", combined)
    combined = combined.upper()
    combined = _WHITESPACE_RE.sub(" ", combined).strip()
    return combined[:255]


def _matching_active_members(haystack_lower):
    """Sucht unter aktiven Mitgliedern alle Namenstreffer (Teilstring,
    case-insensitive) im Buchungstext/Verwendungszweck/Zahlungsempfänger.

    Gibt eine Liste von (Mitglied, Länge_des_gefundenen_NamensTeils) zurück,
    sortiert nach Länge absteigend. Bei Namen wie "Anna und Max Muster"
    werden beide Mitglieder erkannt.
    """
    return [(member, length) for member, length, _ in _ranked_active_members(haystack_lower)]


def _ranked_active_members(haystack_lower):
    """Wie _matching_active_members, liefert aber (Mitglied, Länge, Trefferstärke)."""
    haystack_lower = _haystacks(haystack_lower)
    scored = []
    seen_ids = set()
    for member in Member.query.filter_by(active=True).all():
        if member.id in seen_ids:
            continue
        score, best_len = _member_name_score(member, haystack_lower)
        if score > 0:
            scored.append((member, score, best_len))
            seen_ids.add(member.id)

    # Nur gleich starke Treffer sind echte Kandidaten: Wer mit Vor- UND
    # Nachnamen im Text steht (z. B. "Max Muster"), verdrängt Mitglieder, die
    # nur über einen gleichen Nachnamen ("Anna Muster") bzw. einen gleichen
    # Vornamen eines anderen Mitglieds mitgetroffen werden.
    full_first_names = {
        _norm(m.first_name) for m, score, _ in scored if score == _SCORE_FULL
    }
    kept = [
        (m, length, score) for m, score, length in scored
        if score == _SCORE_FULL
        or (score == _SCORE_FIRST and _norm(m.first_name) not in full_first_names)
    ]
    if not kept:
        # Nur Nachnamen-Treffer (z. B. "Familie Muster"): alle Träger des Namens.
        kept = [(m, length, score) for m, score, length in scored if score == _SCORE_LAST]

    kept.sort(key=lambda x: x[1], reverse=True)
    return kept


def limit_members_by_fee(ranked, amount_cents, fee_cents):
    """Begrenzt die erkannten Mitglieder anhand des Betrags.

    Überweist ein Paar ("Anna und Max Muster") nur einen Monatsbeitrag,
    ist nur ein Mitglied gemeint - ein zufällig gleicher Vorname eines anderen
    Mitglieds ("Anna") darf dann nicht als zweite Person vorgeschlagen werden.
    Ist der Betrag ein Vielfaches des Monatsbeitrags (n x Beitrag) und gibt es
    mehr als n Kandidaten, bleiben die n mit der stärksten Namenserkennung.

    Rückgabe: (Kandidaten, erwartete_Anzahl_oder_None, mehrdeutig). "mehrdeutig"
    ist True, wenn mehrere gleich starke Kandidaten um die letzten Plätze
    konkurrieren (z. B. zwei Mitglieder mit Vor- und Nachname im Text, aber nur
    ein Beitrag überwiesen) - dann kann nicht automatisch gewählt werden.
    """
    if not fee_cents or fee_cents <= 0 or amount_cents <= 0 or amount_cents % fee_cents:
        return ranked, None, False
    wanted = amount_cents // fee_cents
    if wanted >= len(ranked):
        return ranked, wanted, False

    order = sorted(ranked, key=lambda item: (-item[2], -item[1]))
    cutoff_score = order[wanted - 1][2]
    if order[wanted][2] == cutoff_score:
        # Gleichstand an der Grenze: alle schwächeren Kandidaten verwerfen, die
        # gleich starken bleiben, aber ohne automatische Auswahl.
        tied = [item for item in ranked if item[2] >= cutoff_score]
        return tied, wanted, True
    chosen_ids = {item[0].id for item in order[:wanted]}
    return [item for item in ranked if item[0].id in chosen_ids], wanted, False


# Trefferstärke eines Mitglieds im Text: Vor- und Nachname > nur Vorname > nur Nachname.
_SCORE_FULL = 3
_SCORE_FIRST = 2
_SCORE_LAST = 1


def _member_name_score(member, haystack_lower):
    """Liefert (Trefferstärke, Länge des längsten gefundenen Namensteils).

    Vor- und Nachname gefunden (oder Vorname gefunden und kein verwertbarer
    Nachname vorhanden) = _SCORE_FULL; nur der Vorname = _SCORE_FIRST;
    nur der Nachname = _SCORE_LAST; sonst 0. Zu kurze Namensteile zählen nicht.
    """
    def usable(part):
        return bool(part) and len(part) >= MIN_NAME_MATCH_LENGTH

    # haystack_lower: Ergebnis von _haystacks() (beide Umlaut-Schreibweisen);
    # ein einzelner Text wird hier noch aufbereitet.
    if isinstance(haystack_lower, str):
        haystack_lower = _haystacks(haystack_lower)

    def found(part):
        normal = _norm(part)
        if normal and any(normal in haystack for haystack in haystack_lower):
            return True
        # Schreibweise ohne "e" (Köhler -> kohler) nur als ganzes Wort: sonst
        # träfe z. B. "Bär" (-> "bar") jede "Barzahlung".
        plain = _norm_plain(part)
        if not plain or plain == normal:
            return False
        pattern = re.compile(r"(?<![a-z0-9])" + re.escape(plain) + r"(?![a-z0-9])")
        return any(pattern.search(haystack) for haystack in haystack_lower)

    first_name, last_name = _norm(member.first_name), _norm(member.last_name)
    first_ok, last_ok = usable(first_name), usable(last_name)
    first_hit = first_ok and found(member.first_name)
    last_hit = last_ok and found(member.last_name)

    if first_hit and (last_hit or not last_ok):
        score = _SCORE_FULL
    elif first_hit:
        score = _SCORE_FIRST
    elif last_hit:
        score = _SCORE_LAST
    else:
        return 0, 0

    best_len = max(
        len(first_name) if first_hit else 0,
        len(last_name) if last_hit else 0,
    )
    return score, best_len


def _matching_active_member(haystack_lower):
    """Sucht unter aktiven Mitgliedern den besten Namenstreffer (Teilstring,
    case-insensitive) im Buchungstext/Verwendungszweck. Bei mehreren
    Treffern gewinnt der längste (spezifischste) Namensteil."""
    found = _matching_active_members(haystack_lower)
    return found[0][0] if found else None


def _persons_from_learned(person_text):
    """Zerlegt den gespeicherten Personentext einer gelernten Regel (z. B.
    "Anna Muster und Max Muster") in einzelne Anzeigenamen aktiver
    Mitglieder, in der Reihenfolge ihres Auftretens. Bleibt ein Text ohne
    Mitgliedstreffer (z. B. ein Nicht-Mitglied), wird er unverändert als
    einzige Person geliefert; leerer Text ergibt eine leere Liste."""
    person_text = (person_text or "").strip()
    if not person_text:
        return []

    members = Member.query.filter_by(active=True).all()

    # Je Teil ("A und B") das Mitglied über den Namen suchen, auch wenn es seit
    # dem Lernen umbenannt wurde (gespeichert ist der Name von damals, z. B.
    # "Hans Mueller" statt heute "Hans Müller"). Vorgeschlagen wird immer der
    # heutige Anzeigename, sonst bucht der Import einen Namen, den Schritt 2
    # keinem Mitglied mehr zuordnen kann.
    parts = [part.strip() for part in re.split(r"\s+und\s+", person_text) if part.strip()]
    resolved = [resolve_member_by_person(part, members) for part in parts]
    if parts and all(resolved):
        return [member.display_name() for member in resolved]

    hits = []
    for member in members:
        name = member.display_name()
        pos = person_text.find(name)
        if name and pos >= 0:
            hits.append((pos, name))
    hits.sort()
    if hits:
        return [name for _, name in hits]
    if any(resolved):
        # Teilweise erkannt (z. B. Mitglied und Nicht-Mitglied): Erkanntes mit
        # heutigem Namen, Rest unverändert.
        return [member.display_name() if member else part for part, member in zip(parts, resolved)]
    return [person_text]


# Schlüsselwörter, die auf eine Zinsgutschrift hindeuten (case-insensitive,
# als Teilstring geprüft). Wird vor der Mitglieds-Erkennung geprüft, damit
# Zinsen nicht fälschlich als Mitgliedsbeitrag kategorisiert werden.
_INTEREST_KEYWORDS = ("zins", "guthabenzins", "verzinsung", "zinsgutschrift")


# Kontoabschluss-Buchung der Bank (Rechnungsabschluss): enthält Zinsen und ggf.
# Entgelte/Steuern, steht z. B. als "ABSCHLUSS" (CSV) bzw. "Abrechnung
# 30.10.2026 / Wert: 01.11.2026 siehe Anlage Nr. 1" (Sparkasse-PDF) im Auszug -
# das Wort "Zins" kommt in der Buchungszeile selbst nicht vor.
_BANK_CLOSING_RE = re.compile(
    r"(rechnungsabschluss|kontoabschluss|\babschluss\b|\babrechnung\s+\d{1,2}\.\d{1,2}\.\d{2,4}|siehe\s+anlage)",
    re.IGNORECASE,
)


def _is_bank_closing_booking(text, purpose, recipient):
    """True bei einer Kontoabschluss-Buchung der Bank (siehe _BANK_CLOSING_RE)."""
    haystack = f"{text or ''} {purpose or ''} {recipient or ''}"
    return bool(_BANK_CLOSING_RE.search(haystack))


def _is_interest_booking(text, purpose, recipient):
    """Prüft, ob die CSV-Zeile eine Zinsgutschrift ist.

    Gibt True zurück, wenn im Buchungstext, Verwendungszweck oder
    Zahlungsempfänger ein Zins-Schlüsselwort vorkommt.
    """
    haystack = f"{text or ''} {purpose or ''} {recipient or ''}".lower()
    return any(kw in haystack for kw in _INTEREST_KEYWORDS)


def suggest_for_row(text, purpose, amount_cents, recipient="", fee_cents=0):
    """Liefert einen Vorschlag (Konfidenz/Kategorie/Person) für eine CSV-Zeile.

    Konfidenz "gelernt" (grün): exakter Treffer im normalisierten
    Lernschlüssel gegen eine zuvor gespeicherte CsvImportRule.
    Konfidenz "vermutet" (gelb): kein gelernter Treffer, aber ein Vor- oder
    Nachname eines aktiven Mitglieds kommt im Buchungstext, Verwendungszweck
    oder Zahlungsempfänger vor - Vorschlag "Mitgliedsbeitrag" mit diesem Mitglied.
    Bei Erkennung von Zinsen (Schlüsselwort "zins") wird die Kategorie
    "Zinsen" vorgeschlagen, ohne ein Mitglied zuzuordnen.
    Sonst "kein Treffer" (grau): keine Vorbefüllung außer einer
    Standardkategorie passend zum Vorzeichen.

    fee_cents (aktueller Monatsbeitrag, optional): Ist der Betrag ein Vielfaches
    davon, bestimmt er, für wie viele Mitglieder gezahlt wurde (siehe
    limit_members_by_fee). Liefert zusätzlich "needs_choice": True, wenn die
    Person nicht eindeutig bestimmbar ist.
    """
    learning_key = normalize_learning_key(text, purpose, recipient)

    if learning_key:
        rule = CsvImportRule.query.filter_by(learning_key=learning_key).first()
        if not rule:
            # Regeln aus der Zeit vor dem Zahler im Schlüssel: nur solche ohne feste
            # Person weiterverwenden (z. B. Zinsen, Bahnkosten). Eine alte Regel mit
            # Person würde sonst für jeden Zahler mit gleichem Zweck gelten.
            legacy_key = normalize_learning_key(text, purpose)
            if legacy_key and legacy_key != learning_key:
                legacy_rule = CsvImportRule.query.filter_by(learning_key=legacy_key).first()
                if legacy_rule and not (legacy_rule.person or "").strip():
                    rule = legacy_rule
        if rule:
            learned_persons = _persons_from_learned(rule.person)
            return {
                "confidence": CONFIDENCE_LEARNED,
                "category": rule.category,
                "person": " und ".join(learned_persons) if learned_persons else (rule.person or ""),
                "suggested_persons": learned_persons,
                "learning_key": learning_key,
            }

    # Zins-Erkennung vor der Mitglieds-Erkennung: Zinsen sollen nicht als
    # Mitgliedsbeitrag falsch kategorisiert werden.
    # Eine Gutschrift der Bank zum Kontoabschluss ("Abrechnung … siehe Anlage",
    # "ABSCHLUSS") sind die Habenzinsen (netto nach Steuern). Nur bei Gutschriften:
    # eine Belastung zum Abschluss wären Entgelte/Sollzinsen, das nicht raten.
    if _is_interest_booking(text, purpose, recipient) or (
        amount_cents > 0 and _is_bank_closing_booking(text, purpose, recipient)
    ):
        return {
            "confidence": CONFIDENCE_GUESSED,
            "category": "Zinsen",
            "person": "",
            "suggested_persons": [],
            "learning_key": learning_key,
        }

    haystack_lower = f"{text or ''} {purpose or ''} {recipient or ''}".lower()
    ranked = _ranked_active_members(haystack_lower)
    ranked, wanted, ambiguous = limit_members_by_fee(ranked, amount_cents, fee_cents)
    members = [(m, length) for m, length, _ in ranked]
    if members and ambiguous:
        # Mehr gleich gute Kandidaten als bezahlte Beiträge: nicht raten.
        names = ", ".join(m.display_name() for m, _ in members)
        return {
            "confidence": CONFIDENCE_GUESSED,
            "category": "Mitgliedsbeitrag",
            "person": "",
            "suggested_persons": [],
            "learning_key": learning_key,
            "needs_choice": True,
            "multi_member_hint": (
                f" (Achtung: Der Betrag entspricht {wanted} Monatsbeitrag/-beiträgen, im Text passen aber "
                f"{len(members)} Mitglieder: {names}. Bitte die richtige Person wählen.)"
            ),
        }
    if members:
        # Bei mehreren Mitgliedern (z. B. "Anna und Max Muster") alle
        # in das Person-Feld eintragen, getrennt durch " und "
        person_names = " und ".join(m.display_name() for m, _ in members)
        multi_hint = ""
        if wanted and wanted > len(members):
            multi_hint = (
                f" (Achtung: Der Betrag entspricht {wanted} Monatsbeiträgen, erkannt wurde nur "
                f"{len(members)} Mitglied – bitte prüfen, ob weitere Personen zu ergänzen sind)"
            )
        elif len(members) > 1 and wanted != len(members):
            multi_hint = f" (Achtung: {len(members)} Mitglieder erkannt – bitte prüfen, ob Betrag aufgeteilt werden muss)"
        return {
            "confidence": CONFIDENCE_GUESSED,
            "category": "Mitgliedsbeitrag",
            "person": person_names,
            "suggested_persons": [m.display_name() for m, _ in members],
            "learning_key": learning_key,
            "multi_member_hint": multi_hint,
        }

    return {
        "confidence": CONFIDENCE_NONE,
        "category": "Sonstige Einnahme" if amount_cents >= 0 else "Sonstige Ausgabe",
        "person": "",
        "suggested_persons": [],
        "learning_key": learning_key,
    }


def learn_from_confirmation(text, purpose, category, person, recipient=""):
    """Legt die (ggf. vom Kassierer korrigierte) Zuordnung als Lernregel an
    oder aktualisiert sie (upsert über den Lernschlüssel, hit_count hoch).

    Committet nicht selbst - wie beim übrigen Kassenbuch-Code ist der
    Aufrufer für den Commit verantwortlich (siehe routes/cashbook.py).
    """
    learning_key = normalize_learning_key(text, purpose, recipient)
    if not learning_key or not category:
        return

    rule = CsvImportRule.query.filter_by(learning_key=learning_key).first()
    if rule:
        rule.category = category
        rule.person = person or None
        rule.hit_count = (rule.hit_count or 0) + 1
    else:
        db.session.add(CsvImportRule(
            learning_key=learning_key,
            category=category,
            person=person or None,
            hit_count=1,
        ))


def _period_candidates(row_date):
    """(Jahr, Monat) des Buchungsdatums plus Vor-/Folgemonat - die Wertstellung
    eines Monatsbeitrags läuft nicht immer im selben Kalendermonat wie der
    spätere Buchungstag auf dem Kontoauszug."""
    periods = set()
    for offset in (-1, 0, 1):
        month = row_date.month + offset
        year = row_date.year
        if month < 1:
            month = 12
            year -= 1
        elif month > 12:
            month = 1
            year += 1
        periods.add((year, month))
    return periods


def monthly_contribution_duplicate_hint(row_date, amount_cents, text, purpose, recipient=""):
    """Weicher Dubletten-Hinweis (nur Anzeige, kein automatischer Ausschluss):
    könnte diese CSV-Zeile zu einem bereits gebuchten Monatsbeitrag passen
    (gleicher Betrag, ähnlicher Zeitraum, Name im Verwendungszweck/
    Buchungstext oder Zahlungsempfänger erkennbar)? Der Kassierer/Admin
    entscheidet pro Zeile selbst, ob trotzdem gebucht wird.
    """
    if not row_date or not amount_cents or amount_cents <= 0:
        return None

    haystack_lower = _haystacks(f"{text or ''} {purpose or ''} {recipient or ''}")
    periods = _period_candidates(row_date)
    # Dieselbe Erkennung wie beim Personen-Vorschlag: "Max Muster" trifft nicht
    # mehr zusätzlich Anna Muster über den gemeinsamen Nachnamen.
    matched_member_ids = {
        m.id for m, _ in _matching_active_members(f"{text or ''} {purpose or ''} {recipient or ''}")
    }

    candidates = (
        MonthlyContributionPayment.query
        .join(MonthlyContributionBatch)
        .filter(MonthlyContributionPayment.paid_cents == amount_cents)
        .all()
    )

    for payment in candidates:
        batch = payment.batch
        if not batch or (batch.year, batch.month) not in periods:
            continue
        member = payment.member
        if not member:
            continue
        # Aktive Mitglieder: Treffer wie beim Vorschlag. Ehemalige Mitglieder
        # tauchen dort nicht auf und werden weiter über ihren Namen erkannt.
        if member.active:
            is_match = member.id in matched_member_ids
        else:
            is_match = _member_name_score(member, haystack_lower)[0] > 0
        if is_match:
            paid_date_label = payment.paid_date.strftime("%d.%m.%Y") if payment.paid_date else "-"
            return (
                f"Möglicher Treffer: Monatsbeitrag {batch.period_label()} für "
                f"{member.display_name()} (Zahlung vom {paid_date_label})"
            )
    return None
