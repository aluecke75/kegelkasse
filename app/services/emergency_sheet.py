"""Notfallbogen: Strichliste zum Vorausdrucken, falls die Kegelkasse am Kegelabend
nicht erreichbar ist.

Der Bogen ist so aufgebaut, dass er sich später einscannen lässt: Eckmarken zum
Geraderücken, feste Ankreuzkästchen und Punktcodes für Blatt (Aufbau), Zeile
(Mitglieds-ID) und Spalte (Strafart-ID). Ein gedruckter Bogen bleibt damit auch
dann zuordenbar, wenn sich Mitglieder oder Strafarten inzwischen geändert haben.

Alle Maße kommen aus build_layout(); ein Scanner muss dieselbe Funktion benutzen.
Wird die Anordnung geändert, SHEET_LAYOUT_VERSION erhöhen.
"""
from services.money import cents_to_euro
from services.pdf import _pdf_text_cmd, _pdf_assemble

SHEET_LAYOUT_VERSION = 2

PAGE_W, PAGE_H = 842, 595
MARGIN = 22
MARKER = 14
ROWS_PER_PAGE = 13
GUEST_ROWS = 3
MIN_GUEST_ROWS = 2
ROW_H = 24
ROWS_TOP = 488

CODE_COL_W = 28
NAME_COL_W = 104
ATTEND_BOX_PITCH = 16
ATTEND_KEYS = ("present", "excused", "unexcused")
ATTEND_LABELS = ("anw.", "ent.", "unent.")
PAID_COL_W = 86
BALANCE_COL_W = 48

# Betragsstrafen (z. B. Geld Spiel): je Kästchen dieser Betrag, Sonderfälle ins Schreibfeld.
AMOUNT_STEP_CENTS = 20
AMOUNT_BOXES_PER_ROW = 5
AMOUNT_FIELD_W = 30
# "Bar bezahlt": zwei Kästchen (genau der Abendbetrag / alles inklusive Altschuld) plus Schreibfeld.
PAID_KEYS = ("evening", "all")
PAID_LABELS = ("Abend", "alles")
PAID_BOX_PITCH = 20

MAX_BOX_PITCH = 10.6
BOX_GAP = 1.4
GROUP_GAP = 4

CODE_SQUARE = 3.6
CODE_PITCH = 4.4

MEMBER_ID_BITS = 10
TYPE_ID_BITS = 8
SHEET_CODE_BITS = 13
MEMBER_CODE_PER_ROW = 6
SHEET_CODE_ORIGIN = (662, PAGE_H - 30)
TYPE_CODE_Y = 495

# Schreibfelder außerhalb der Tabelle: (x von, Textgrundlinie, x bis); die Linie liegt 2 pt darunter.
# Auch der Scanner nutzt diese Werte.
PAGE_FIELDS = {
    "date": (334, PAGE_H - 34, 440),
    "lane_cost": (100, 158, 170),
    "cash_taken": (398, 158, 470),
    "cash_counted": (592, 158, 680),
    "remarks": (100, 132, 470),
}


def guest_row_count(member_count):
    """Drei Gastzeilen; bei knapp voller Seite lieber auf zwei kürzen als eine zweite Seite drucken."""
    free = ROWS_PER_PAGE - member_count
    return free if free == MIN_GUEST_ROWS else GUEST_ROWS


def code_bits(value, width):
    """Punktcode: Startbit (immer 1), Wert (höchstes Bit zuerst), gerades Paritätsbit."""
    if value < 0 or value >= (1 << width):
        raise ValueError(f"Wert {value} passt nicht in {width} Bit")
    data = [(value >> shift) & 1 for shift in range(width - 1, -1, -1)]
    return [1] + data + [sum(data) % 2]


def sheet_code_value(count_columns, amount_columns, include_balances, page_no):
    """13 Bit: Version (4), Zählspalten (4), Betragsspalten (2), Strafkonten (1), Seite (2)."""
    return (
        (SHEET_LAYOUT_VERSION << 9)
        | (count_columns << 5)
        | (amount_columns << 3)
        | (int(include_balances) << 2)
        | (page_no - 1)
    )


def _box_grid(per_row, pitch):
    """Zwei Reihen Kästchen; Versatz relativ zu (Spalten-x, Zeilenoberkante)."""
    box = pitch - BOX_GAP
    boxes = []
    for line in range(2):
        for index in range(per_row):
            dx = 4 + index * pitch + (GROUP_GAP if index >= 5 else 0)
            dy = -(2 + box) - line * (box + 2)
            boxes.append((dx, dy, box, box))
    return boxes


def build_layout(count_columns, amount_columns, include_balances):
    """Positionen (PDF-Punkte, Ursprung unten links) aller Spalten und Kästchen."""
    name_x = MARGIN + CODE_COL_W
    attend_x = name_x + NAME_COL_W
    count_x = attend_x + ATTEND_BOX_PITCH * len(ATTEND_KEYS)
    right_w = PAID_COL_W + (BALANCE_COL_W if include_balances else 0)
    free = PAGE_W - MARGIN - count_x - right_w

    # Breite einer Spalte = Kästchenreihe * Abstand + fester Anteil (Ränder, Fünferlücke, Schreibfeld).
    count_fixed = 8 + GROUP_GAP
    amount_fixed = 8 + AMOUNT_FIELD_W
    fixed = count_columns * count_fixed + amount_columns * amount_fixed

    def pitch_for(per_row):
        slots = count_columns * per_row + amount_columns * AMOUNT_BOXES_PER_ROW
        return min(MAX_BOX_PITCH, (free - fixed) / slots) if slots else MAX_BOX_PITCH

    per_row = 10
    pitch = pitch_for(per_row)
    if pitch < 7.5:
        per_row = 5
        pitch = pitch_for(per_row)
    if pitch < 6:
        raise ValueError("Zu viele Strafarten für den Notfallbogen.")

    count_w = count_fixed + per_row * pitch
    amount_w = amount_fixed + AMOUNT_BOXES_PER_ROW * pitch
    columns = count_columns + amount_columns
    spare = (free - count_columns * count_w - amount_columns * amount_w) / columns if columns else 0
    count_w += spare
    amount_w += spare

    amount_x = count_x + count_columns * count_w
    paid_x = count_x + free
    return {
        "name_x": name_x,
        "attend_x": attend_x,
        "attend_boxes": [(attend_x + 3 + i * ATTEND_BOX_PITCH, -17, 10, 10) for i in range(len(ATTEND_KEYS))],
        "count_x": [count_x + i * count_w for i in range(count_columns)],
        "count_w": count_w,
        "count_boxes": _box_grid(per_row, pitch),
        "amount_x": [amount_x + i * amount_w for i in range(amount_columns)],
        "amount_w": amount_w,
        "amount_boxes": _box_grid(AMOUNT_BOXES_PER_ROW, pitch),
        "amount_field_dx": 4 + AMOUNT_BOXES_PER_ROW * pitch + 2,
        "paid_x": paid_x,
        "paid_boxes": [(paid_x + 5 + i * PAID_BOX_PITCH, -18, 11, 11) for i in range(len(PAID_KEYS))],
        "paid_field_x": paid_x + 5 + len(PAID_KEYS) * PAID_BOX_PITCH,
        "balance_x": paid_x + PAID_COL_W if include_balances else None,
    }


def _code_cmds(x, y, bits, per_row):
    cmds = ["0 g"]
    for index, bit in enumerate(bits):
        if bit:
            cx = x + (index % per_row) * CODE_PITCH
            cy = y - (index // per_row) * CODE_PITCH
            cmds.append(f"{cx:.2f} {cy:.2f} {CODE_SQUARE} {CODE_SQUARE} re f")
    return cmds


def _text(x, y, text, size=8, font="F1", gray=0.0):
    return [f"{gray} g", _pdf_text_cmd(round(x, 2), round(y, 2), text, size, font), "0 g"]


def _line(x1, y1, x2, y2, gray=0.0, width=0.6):
    return [f"{gray} G", f"{width} w", f"{x1:.2f} {y1:.2f} m {x2:.2f} {y2:.2f} l S"]


def _page_field_line(key, gray=0.0):
    x1, y, x2 = PAGE_FIELDS[key]
    return _line(x1, y - 2, x2, y - 2, gray)


def _box(x, y, w, h):
    return ["0.35 G", "0.6 w", f"{x:.2f} {y:.2f} {w:.2f} {h:.2f} re S"]


def _marker_cmds():
    """Vier Eckmarken, plus eine kleine unten links zur Erkennung der Ausrichtung."""
    cmds = ["0 g"]
    for x in (MARKER, PAGE_W - 2 * MARKER):
        for y in (MARKER, PAGE_H - 2 * MARKER):
            cmds.append(f"{x} {y} {MARKER} {MARKER} re f")
    cmds.append(f"{2 * MARKER + 6} {MARKER} 7 7 re f")
    return cmds


def _right_text(right_x, y, text, size=8):
    # Näherung für Helvetica-Ziffern, reicht für kurze Geldbeträge.
    return _text(right_x - len(text) * size * 0.52, y, text, size)


def _rule_lines(count_types, amount_types, rates, guest_penalties):
    prices = []
    for item in count_types:
        suffix = " (alle anderen zahlen)" if item["target_mode"] == "others" else ""
        prices.append(f"{item['name']} {cents_to_euro(item['amount_cents'])} €{suffix}")
    for item in amount_types:
        prices.append(f"{item['name']}: je Kästchen {cents_to_euro(AMOUNT_STEP_CENTS)} €")

    guest = f"Gäste: {cents_to_euro(rates['guest_fee'])} € Gastbeitrag"
    guest += " plus Strafen wie Anwesende" if guest_penalties else ", keine Strafen"
    return [
        "Je Strafe das nächste Kästchen ankreuzen. Falsch angekreuzt? Das Kästchen ganz ausmalen, dann zählt es nicht. Nicht benötigte Felder leer lassen, ohne Striche.",
        "Preise: " + " · ".join(prices),
        "Bar bezahlt: \"Abend\" = genau der Betrag dieses Abends, \"alles\" = Abend plus bisher offen. Ein Betrag im Schreibfeld (auch beim Geld Spiel) geht den Kästchen vor.",
        "Anwesende zahlen ihre eigenen Strafen und jede Strafe \"alle anderen zahlen\", die jemand anderes geworfen hat.",
        "Fehlende zahlen den Durchschnitt der Strafen aller Anwesenden und Gäste (ohne Gastbeitrag, auf 0,10 € gerundet)",
        f"plus {cents_to_euro(rates['absence_excused'])} € (entschuldigt) bzw. {cents_to_euro(rates['absence_unexcused'])} € (unentschuldigt).",
        guest + ". Gäste zahlen am Abend vollständig bar.",
    ]


def build_emergency_sheet_pdf(club_name, members, penalty_types, rates, guest_penalties,
                              include_balances, printed_on, logo_image=None):
    """Baut den Notfallbogen als PDF (A4 quer).

    members: Liste aus {"id", "name", "balance_cents"}, bereits sortiert.
    penalty_types: Liste aus {"id", "name", "kind", "amount_cents", "target_mode"}.
    rates: {"guest_fee", "absence_excused", "absence_unexcused", "lane_cost_default"} in Cent.
    """
    count_types = [p for p in penalty_types if p["kind"] != "amount"]
    amount_types = [p for p in penalty_types if p["kind"] == "amount"]
    if len(count_types) > 15 or len(amount_types) > 3:
        raise ValueError("Zu viele Strafarten für den Notfallbogen.")
    layout = build_layout(len(count_types), len(amount_types), include_balances)
    printed_text = printed_on.strftime("%d.%m.%Y")

    rows = list(members) + [None] * guest_row_count(len(members))
    chunks = [rows[i:i + ROWS_PER_PAGE] for i in range(0, len(rows), ROWS_PER_PAGE)]
    if len(chunks) > 4:
        raise ValueError("Zu viele Mitglieder für den Notfallbogen.")

    pages = []
    for page_no, chunk in enumerate(chunks, start=1):
        cmds = _marker_cmds()

        cmds += _text(40, PAGE_H - 28, club_name[:30], 15, "F2")
        cmds += _text(40, PAGE_H - 42, "NOTFALLBOGEN KEGELABEND", 9, "F2", 0.35)
        cmds += _text(290, PAGE_H - 34, "Datum:", 11, "F2")
        cmds += _page_field_line("date")
        cmds += _text(455, PAGE_H - 34, "Erfasst von:", 9)
        cmds += _line(510, PAGE_H - 36, 645, PAGE_H - 36)
        page_hint = f" · Seite {page_no} von {len(chunks)}" if len(chunks) > 1 else ""
        cmds += _text(290, PAGE_H - 50, f"Gedruckt am {printed_text}, Mitglieder und Preise von diesem Tag{page_hint}", 7, "F1", 0.35)
        sheet_code = sheet_code_value(len(count_types), len(amount_types), include_balances, page_no)
        cmds += _code_cmds(*SHEET_CODE_ORIGIN, code_bits(sheet_code, SHEET_CODE_BITS), SHEET_CODE_BITS + 2)
        if logo_image:
            height = 28
            width = min(70, height * (logo_image["width"] / logo_image["height"]))
            cmds += ["q", f"{width:.2f} 0 0 {height:.2f} {PAGE_W - 36 - width:.2f} {PAGE_H - 62:.2f} cm", "/Logo Do", "Q"]

        # Spaltenköpfe
        cmds += _text(layout["name_x"] + 2, 506, "NAME", 7, "F2")
        for (x, _, _, _), label in zip(layout["attend_boxes"], ATTEND_LABELS):
            cmds += _text(x - 2, 496, label, 5.5)
        for x, item in zip(layout["count_x"], count_types):
            max_chars = max(6, int((layout["count_w"] - 6) / 4.9))
            cmds += _text(x + 4, 519, item["name"].upper()[:max_chars], 7, "F2")
            price = f"{cents_to_euro(item['amount_cents'])} €"
            if item["target_mode"] == "others":
                price += ", alle anderen zahlen"
            cmds += _text(x + 4, 509, price[:int(layout["count_w"] / 3.2)], 6, "F1", 0.35)
            cmds += _code_cmds(x + 4, TYPE_CODE_Y, code_bits(item["id"], TYPE_ID_BITS), TYPE_ID_BITS + 2)
        for x, item in zip(layout["amount_x"], amount_types):
            cmds += _text(x + 3, 519, item["name"].upper()[:max(8, int(layout["amount_w"] / 4.9))], 6.5, "F2")
            cmds += _text(x + 3, 509, f"je {cents_to_euro(AMOUNT_STEP_CENTS)} € oder Betrag", 5.5, "F1", 0.35)
            cmds += _code_cmds(x + 4, TYPE_CODE_Y, code_bits(item["id"], TYPE_ID_BITS), TYPE_ID_BITS + 2)
        cmds += _text(layout["paid_x"] + 3, 519, "BAR BEZAHLT", 6.5, "F2")
        for (x, _, _, _), label in zip(layout["paid_boxes"], PAID_LABELS):
            cmds += _text(x - 2, 496, label, 5.5)
        cmds += _text(layout["paid_field_x"] + 2, 496, "Betrag €", 5.5)
        if include_balances:
            cmds += _text(layout["balance_x"] + 3, 519, "NOCH OFFEN", 6.5, "F2")
            cmds += _text(layout["balance_x"] + 3, 509, printed_text, 6, "F1", 0.35)
        cmds += _line(MARGIN, ROWS_TOP + 2, PAGE_W - MARGIN, ROWS_TOP + 2, 0.1, 1)

        top = ROWS_TOP
        for row in chunk:
            member_id = row["id"] if row else 0
            cmds += _code_cmds(MARGIN + 1, top - 9, code_bits(member_id, MEMBER_ID_BITS), MEMBER_CODE_PER_ROW)
            if row:
                name = row["name"][:22]
                cmds += _text(layout["name_x"] + 2, top - 15, name, 9 if len(name) <= 20 else 8, "F2")
                for x, dy, w, h in layout["attend_boxes"]:
                    cmds += _box(x, top + dy, w, h)
            else:
                cmds += _text(layout["name_x"] + 2, top - 15, "Gast:", 8, "F1", 0.35)
                cmds += _line(layout["name_x"] + 25, top - 17, layout["attend_x"] - 4, top - 17, 0.5)
            for column_x in layout["count_x"]:
                for dx, dy, w, h in layout["count_boxes"]:
                    cmds += _box(column_x + dx, top + dy, w, h)
            for column_x in layout["amount_x"]:
                for dx, dy, w, h in layout["amount_boxes"]:
                    cmds += _box(column_x + dx, top + dy, w, h)
                cmds += _line(column_x + layout["amount_field_dx"], top - 19, column_x + layout["amount_w"] - 3, top - 19, 0.5)
            for x, dy, w, h in layout["paid_boxes"]:
                cmds += _box(x, top + dy, w, h)
            cmds += _line(layout["paid_field_x"], top - 19, layout["paid_x"] + PAID_COL_W - 4, top - 19, 0.5)
            if include_balances and row:
                cmds += _right_text(layout["balance_x"] + BALANCE_COL_W - 4, top - 15, f"{cents_to_euro(row['balance_cents'])} €")
            cmds += _line(MARGIN, top - ROW_H, PAGE_W - MARGIN, top - ROW_H, 0.75, 0.5)
            top -= ROW_H

        for x in [layout["attend_x"], *layout["count_x"], *layout["amount_x"], layout["paid_x"], layout["balance_x"]]:
            if x is not None:
                cmds += _line(x, top, x, 524, 0.75, 0.5)

        # Abschlusszeile
        cmds += _text(40, 158, "Bahnkosten:", 9, "F2")
        cmds += _page_field_line("lane_cost")
        cmds += _text(173, 158, f"€  (leer = üblich {cents_to_euro(rates['lane_cost_default'])} €)", 8)
        cmds += _text(310, 158, "Bar eingenommen:", 9, "F2")
        cmds += _page_field_line("cash_taken")
        cmds += _text(473, 158, "€", 8)
        cmds += _text(520, 158, "Kasse gezählt:", 9, "F2")
        cmds += _page_field_line("cash_counted")
        cmds += _text(683, 158, "€", 8)
        cmds += _text(40, 132, "Bemerkungen:", 8)
        cmds += _page_field_line("remarks", 0.5)
        cmds += _text(520, 132, "Unterschrift:", 8)
        cmds += _line(575, 130, PAGE_W - 40, 130, 0.5)

        y = 110
        for rule in _rule_lines(count_types, amount_types, rates, guest_penalties):
            cmds += _text(40, y, rule, 7, "F1", 0.2)
            y -= 10
        hint = "Nachtragen: Bogen scannen oder fotografieren, in der Kegelkasse unter \"Kegelabende\" mit \"Notfallbogen einlesen\" hochladen."
        if include_balances:
            hint += " Minus bei \"Noch offen\" = Guthaben."
        cmds += _text(40, 35, hint, 7, "F2")

        pages.append(cmds)

    return _pdf_assemble(pages, page_width=PAGE_W, page_height=PAGE_H, logo_image=logo_image)
