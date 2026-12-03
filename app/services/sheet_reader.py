"""Liest einen ausgefüllten Notfallbogen (Scan als PDF oder Foto als JPG/PNG).

Ablauf je Seite: vier Eckmarken suchen, Seite geraderücken, Punktcodes lesen (Aufbau,
Mitglied, Strafart), je Kästchen den Tintenanteil messen. Handschrift wird nicht gelesen,
sondern als Bildausschnitt für die Prüfansicht zurückgegeben.

Nur Pillow und pypdfium2 (kommen mit pdfplumber), kein externer Dienst. Die Positionen
stammen aus services.emergency_sheet.
"""
import base64
import io

from PIL import Image, ImageChops, ImageFilter, ImageOps, ImageStat

from services import emergency_sheet as sheet

SCALE = 4  # Pixel je PDF-Punkt im geradegerückten Bild
SEARCH_WIDTH = 1400  # Bildbreite für die Suche nach den Eckmarken
MAX_PAGES = 4
MAX_PIXELS = 60_000_000

INK_DELTA = 40  # so viel dunkler als das umgebende Papier gilt als Tinte
INNER_INSET = 0.2  # Kästchenrand, der beim Messen ausgespart wird
EMPTY_BELOW = 0.045
CROSSED_FROM = 0.085
# Am ersten echten Scan gemessen: leer 0,00; Kreuz 0,14 bis 0,47; ausgemalt 0,70 bis 0,81.
CROSSED_UPTO = 0.56
FILLED_FROM = 0.64
CENTER_INK = 0.08
FIELD_INK = 0.012
# Scanner ziehen das Blatt nicht ganz gleichmäßig ein: so weit (Pixel) wird je Zelle nachgerichtet.
# Muss kleiner als der halbe Kästchenabstand bleiben.
SHIFT_X, SHIFT_Y = 14, 9

EMPTY, CROSSED, FILLED, UNSURE = "empty", "crossed", "filled", "unsure"

# Markenmitten in Seitenkoordinaten (Ursprung oben links), Reihenfolge im Uhrzeigersinn
_HALF = sheet.MARKER / 2
_LEFT, _RIGHT = sheet.MARKER + _HALF, sheet.PAGE_W - sheet.MARKER - _HALF
_TOP, _BOTTOM = sheet.MARKER + _HALF, sheet.PAGE_H - sheet.MARKER - _HALF
PAGE_CORNERS = [(_LEFT, _TOP), (_RIGHT, _TOP), (_RIGHT, _BOTTOM), (_LEFT, _BOTTOM)]
ORIENTATION_MARK = (2 * sheet.MARKER + 6 + 3.5, sheet.PAGE_H - sheet.MARKER - 3.5)


class SheetReadError(ValueError):
    """Der Bogen lässt sich nicht lesen; die Meldung ist für den Benutzer bestimmt."""


def load_pages(data):
    """PDF oder Bilddatei in eine Liste von Graustufenbildern umwandeln."""
    if data[:5] == b"%PDF-":
        import pypdfium2 as pdfium

        try:
            document = pdfium.PdfDocument(data)
        except Exception as exc:
            raise SheetReadError("Die PDF-Datei konnte nicht geöffnet werden.") from exc
        try:
            if len(document) > MAX_PAGES:
                raise SheetReadError(f"Höchstens {MAX_PAGES} Seiten je Upload.")
            pages = []
            for page in document:
                scale = 3000 / max(page.get_size())
                pages.append(page.render(scale=scale).to_pil().convert("L"))
            return pages
        finally:
            document.close()

    try:
        image = Image.open(io.BytesIO(data))
        too_big = image.width * image.height > MAX_PIXELS
        if not too_big:
            image = ImageOps.exif_transpose(image).convert("L")
    except Exception as exc:
        raise SheetReadError("Die Datei ist weder ein PDF noch ein lesbares Foto (JPG/PNG).") from exc
    if too_big:
        raise SheetReadError("Das Foto ist zu groß.")
    if max(image.size) > 3200:
        image.thumbnail((3200, 3200))
    return [image]


def ink_mask(image, radius, delta=INK_DELTA):
    """Binärbild: 255 = deutlich dunkler als die Umgebung (verträgt ungleiche Beleuchtung)."""
    paper = image.filter(ImageFilter.BoxBlur(radius))
    return ImageChops.subtract(paper, image).point(lambda v: 255 if v > delta else 0)


def _blobs(mask, min_side, max_side):
    """Zusammenhängende, annähernd quadratische und gefüllte dunkle Flecken."""
    width, height = mask.size
    data = mask.tobytes()
    seen = bytearray(len(data))
    found = []
    start = data.find(b"\xff")
    while start != -1:
        if not seen[start]:
            seen[start] = 1
            stack = [start]
            xs = ys = count = 0
            min_x = max_x = start % width
            min_y = max_y = start // width
            while stack:
                index = stack.pop()
                x, y = index % width, index // width
                xs += x
                ys += y
                count += 1
                min_x, max_x = min(min_x, x), max(max_x, x)
                min_y, max_y = min(min_y, y), max(max_y, y)
                for neighbour, inside in (
                    (index - 1, x > 0), (index + 1, x < width - 1),
                    (index - width, y > 0), (index + width, y < height - 1),
                ):
                    if inside and not seen[neighbour] and data[neighbour]:
                        seen[neighbour] = 1
                        stack.append(neighbour)
            box_w, box_h = max_x - min_x + 1, max_y - min_y + 1
            if (min_side <= box_w <= max_side and min_side <= box_h <= max_side
                    and 0.65 <= box_w / box_h <= 1.55 and count / (box_w * box_h) >= 0.62):
                found.append((xs / count, ys / count, count))
        start = data.find(b"\xff", start + 1)
    return found


def _solve(matrix, values):
    """Kleines lineares Gleichungssystem (Gauß mit Spaltenpivot)."""
    size = len(values)
    rows = [list(row) + [value] for row, value in zip(matrix, values)]
    for column in range(size):
        pivot = max(range(column, size), key=lambda r: abs(rows[r][column]))
        if abs(rows[pivot][column]) < 1e-9:
            raise SheetReadError("Die Eckmarken liegen ungünstig; bitte den Bogen gerader fotografieren.")
        rows[column], rows[pivot] = rows[pivot], rows[column]
        for r in range(size):
            if r != column:
                factor = rows[r][column] / rows[column][column]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[column])]
    return [rows[i][size] / rows[i][i] for i in range(size)]


def _homography(source, target):
    """Koeffizienten für Image.PERSPECTIVE: bildet Zielpunkte (source) auf Fotopunkte (target) ab."""
    matrix, values = [], []
    for (u, v), (x, y) in zip(source, target):
        matrix.append([u, v, 1, 0, 0, 0, -u * x, -v * x])
        values.append(x)
        matrix.append([0, 0, 0, u, v, 1, -u * y, -v * y])
        values.append(y)
    return _solve(matrix, values)


def _apply(coeffs, u, v):
    a, b, c, d, e, f, g, h = coeffs
    divisor = g * u + h * v + 1
    return (a * u + b * v + c) / divisor, (d * u + e * v + f) / divisor


def _find_corners(mask):
    """Die vier äußersten Eckmarken, im Uhrzeigersinn ab oben links im Foto."""
    long_side = max(mask.size)
    blobs = _blobs(mask, long_side * 0.006, long_side * 0.03)
    if len(blobs) < 4:
        raise SheetReadError("Eckmarken nicht gefunden. Bitte den ganzen Bogen mit allen vier schwarzen Ecken aufnehmen.")
    extremes = [
        min(blobs, key=lambda b: b[0] + b[1]),
        max(blobs, key=lambda b: b[0] - b[1]),
        max(blobs, key=lambda b: b[0] + b[1]),
        min(blobs, key=lambda b: b[0] - b[1]),
    ]
    areas = [b[2] for b in extremes]
    if len({(b[0], b[1]) for b in extremes}) != 4 or max(areas) > 2.6 * min(areas):
        raise SheetReadError("Nicht alle vier Eckmarken erkannt. Bitte flach hinlegen und den ganzen Bogen aufnehmen.")
    return [(b[0], b[1]) for b in extremes]


def straighten(image):
    """Seite anhand der Marken geraderücken; Ergebnis hat SCALE Pixel je PDF-Punkt."""
    factor = min(1.0, SEARCH_WIDTH / max(image.size))
    small = image if factor == 1.0 else image.resize((round(image.width * factor), round(image.height * factor)), Image.BOX)
    mask = ink_mask(small, radius=max(20, max(small.size) // 35), delta=60)
    corners = [(x / factor, y / factor) for x, y in _find_corners(mask)]

    canvas_corners = [(x * SCALE, y * SCALE) for x, y in PAGE_CORNERS]
    best = None
    for shift in range(4):
        photo = corners[shift:] + corners[:shift]
        coeffs = _homography(canvas_corners, photo)
        x, y = _apply(coeffs, ORIENTATION_MARK[0] * SCALE, ORIENTATION_MARK[1] * SCALE)
        sx, sy = int(x * factor), int(y * factor)
        if 3 <= sx < mask.width - 3 and 3 <= sy < mask.height - 3:
            score = ImageStat.Stat(mask.crop((sx - 2, sy - 2, sx + 3, sy + 3))).mean[0]
            # Bei gleichem Treffer gewinnt die Lage, deren Seitenverhältnis zum Querformat passt.
            top = (photo[1][0] - photo[0][0]) ** 2 + (photo[1][1] - photo[0][1]) ** 2
            side = (photo[3][0] - photo[0][0]) ** 2 + (photo[3][1] - photo[0][1]) ** 2
            if top > side and (best is None or score > best[0]):
                best = (score, coeffs)
    if best is None or best[0] < 150:
        raise SheetReadError("Die Ausrichtung des Bogens ist nicht erkennbar (kleine Marke unten links fehlt).")
    size = (sheet.PAGE_W * SCALE, sheet.PAGE_H * SCALE)
    return image.transform(size, Image.PERSPECTIVE, best[1], Image.BICUBIC, fillcolor=255)


def _pixel_rect(x, y, w, h):
    """PDF-Rechteck (Ursprung unten links) in Pixel des geradegerückten Bildes."""
    return (round(x * SCALE), round((sheet.PAGE_H - y - h) * SCALE),
            round((x + w) * SCALE), round((sheet.PAGE_H - y) * SCALE))


def _fraction(mask, rect):
    return ImageStat.Stat(mask.crop(rect)).mean[0] / 255


def _read_code(mask, x, y, width, per_row, near=(0, 0)):
    """Punktcode lesen; probiert kleine Versätze und nimmt den klarsten gültigen. Sonst None."""
    best = None
    cells = []
    for index in range(width + 2):
        cx = x + (index % per_row) * sheet.CODE_PITCH
        cy = y - (index // per_row) * sheet.CODE_PITCH
        cells.append(_pixel_rect(cx + 0.7, cy + 0.7, sheet.CODE_SQUARE - 1.4, sheet.CODE_SQUARE - 1.4))
    for dy in range(-6, 7, 2):
        for dx in range(-10, 11, 2):
            ox, oy = near[0] + dx, near[1] + dy
            start = cells[0]
            first = _fraction(mask, (start[0] + ox, start[1] + oy, start[2] + ox, start[3] + oy))
            if first <= 0.5:
                continue
            values = [first] + [_fraction(mask, (a + ox, b + oy, c + ox, d + oy)) for a, b, c, d in cells[1:]]
            bits = [1 if v > 0.5 else 0 for v in values]
            if sum(bits[1:-1]) % 2 != bits[-1]:
                continue
            # Klar = jedes Feld deutlich schwarz oder weiß; bei Gleichstand der kleinste Versatz
            score = (round(sum(v if v > 0.5 else 1 - v for v in values), 2), -(abs(dx) + abs(dy)))
            if best is None or score > best[0]:
                best = (score, bits)
    if best is None:
        return None
    return int("".join(map(str, best[1][1:-1])), 2)


def _best_shift(profile, edges, reach):
    """Versatz, bei dem die erwarteten Kantenpositionen auf die dunkelsten Stellen fallen."""
    def score(shift):
        return sum(profile[e + shift] for e in edges if 0 <= e + shift < len(profile))

    return max(range(-reach, reach + 1), key=lambda shift: (score(shift), -abs(shift)))


def _cell_shift(mask, rects):
    """Gemeinsamer Versatz (Pixel) einer Kästchengruppe, getrennt für waagerecht und senkrecht."""
    left, top = min(r[0] for r in rects), min(r[1] for r in rects)
    right, bottom = max(r[2] for r in rects), max(r[3] for r in rects)
    area = mask.crop((left - SHIFT_X, top, right + SHIFT_X, bottom))
    columns = list(area.resize((area.width, 1), Image.BOX).tobytes())
    dx = _best_shift(columns, sorted({e - left + SHIFT_X for r in rects for e in (r[0] + 1, r[2] - 1)}), SHIFT_X)
    area = mask.crop((left + dx, top - SHIFT_Y, right + dx, bottom + SHIFT_Y))
    lines = list(area.resize((1, area.height), Image.BOX).tobytes())
    dy = _best_shift(lines, sorted({e - top + SHIFT_Y for r in rects for e in (r[1] + 1, r[3] - 1)}), SHIFT_Y)
    return dx, dy


def _edge_offset(mask, rect, axis, reach):
    """Feinversatz eines einzelnen Kästchens entlang einer Achse anhand seiner beiden Kanten."""
    x0, y0, x1, y1 = rect
    size = (x1 - x0) if axis == 0 else (y1 - y0)
    trim = round(((y1 - y0) if axis == 0 else (x1 - x0)) * 0.2)
    if axis == 0:
        strip = mask.crop((x0 - reach, y0 + trim, x1 + reach, y1 - trim)).resize((size + 2 * reach, 1), Image.BOX)
    else:
        strip = mask.crop((x0 + trim, y0 - reach, x1 - trim, y1 + reach)).resize((1, size + 2 * reach), Image.BOX)
    values = list(strip.tobytes())
    span = 2 * reach + 1
    first = max(range(span), key=lambda i: values[i])
    last = max(range(len(values) - span, len(values)), key=lambda i: values[i])
    if values[first] < 110 or values[last] < 110:
        return 0
    low, high = first - (reach + 1), last - (reach + size - 2)
    return round((low + high) / 2) if abs(low - high) <= 3 else 0


def _box_state(mask, rect):
    """Zustand eines Kästchens (bereits grob ausgerichtetes Pixelrechteck) und Tintenanteil."""
    dx = _edge_offset(mask, rect, 0, 3)
    dy = _edge_offset(mask, rect, 1, 3)
    x0, y0, x1, y1 = rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy
    inset_x, inset_y = round((x1 - x0) * INNER_INSET), round((y1 - y0) * INNER_INSET)
    ink = _fraction(mask, (x0 + inset_x, y0 + inset_y, x1 - inset_x, y1 - inset_y))
    if ink < EMPTY_BELOW:
        return EMPTY, ink
    if ink >= FILLED_FROM:
        return FILLED, ink
    if CROSSED_FROM <= ink <= CROSSED_UPTO:
        # Ein Kreuz geht durch die Mitte; ein Überstand vom Nachbarkästchen streift nur den Rand.
        cx, cy = round((x1 - x0) * 0.32), round((y1 - y0) * 0.32)
        center = _fraction(mask, (x0 + cx, y0 + cy, x1 - cx, y1 - cy))
        return (CROSSED if center >= CENTER_INK else UNSURE), ink
    return UNSURE, ink


def _read_cell(mask, boxes):
    """Kästchengruppe lesen. boxes: (x, y, w, h) in PDF-Punkten. Liefert (Ergebnisse, Versatz)."""
    rects = [_pixel_rect(*box) for box in boxes]
    dx, dy = _cell_shift(mask, rects)
    results = [_box_state(mask, (r[0] + dx, r[1] + dy, r[2] + dx, r[3] + dy)) for r in rects]
    return results, (dx, dy)


def _crop_png(image, x, y, w, h, shift=(0, 0)):
    buffer = io.BytesIO()
    rect = _pixel_rect(x, y, w, h)
    part = image.crop((rect[0] + shift[0], rect[1] + shift[1], rect[2] + shift[0], rect[3] + shift[1]))
    part.thumbnail((360, 120))
    part.save(buffer, "PNG", optimize=True)
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode("ascii")


def _write_field(gray, mask, x1, line_y, x2, height, shift=(0, 0)):
    """Schreibfeld über einer Linie: Bildausschnitt, falls etwas drinsteht, sonst None."""
    rect = _pixel_rect(x1 + 1, line_y - 3, x2 - x1 - 2, 6)
    rect = (rect[0] + shift[0], rect[1] + shift[1], rect[2] + shift[0], rect[3] + shift[1])
    # Die gedruckte Linie selbst suchen, damit sie nie als Handschrift zählt.
    rows = list(mask.crop(rect).resize((1, rect[3] - rect[1]), Image.BOX).tobytes())
    line = rect[1] + max(range(len(rows)), key=lambda i: rows[i]) if max(rows) > 90 else (rect[1] + rect[3]) // 2
    area = (rect[0], line - round((height - 4) * SCALE), rect[2], line - round(1.4 * SCALE))
    if _fraction(mask, area) < FIELD_INK:
        return None
    return _crop_png(gray, x1 - 2, line_y - 2, x2 - x1 + 4, height + 3, shift)


def _summary(results):
    states = [state for state, _ in results]
    return {"count": states.count(CROSSED), "unsure": states.count(UNSURE), "filled": states.count(FILLED)}


def _at(boxes, column_x, top):
    return [(column_x + dx, top + dy, w, h) for dx, dy, w, h in boxes]


def read_page(image):
    """Eine Seite auswerten."""
    gray = straighten(image)
    mask = ink_mask(gray, radius=10 * SCALE)

    code = _read_code(mask, *sheet.SHEET_CODE_ORIGIN, sheet.SHEET_CODE_BITS, sheet.SHEET_CODE_BITS + 2)
    if code is None:
        raise SheetReadError("Der Punktcode oben rechts ist nicht lesbar. Bitte schärfer und heller aufnehmen.")
    version = code >> 9
    if version != sheet.SHEET_LAYOUT_VERSION:
        raise SheetReadError(f"Dieser Bogen hat den Aufbau {version}, gelesen werden kann nur Aufbau {sheet.SHEET_LAYOUT_VERSION}. Bitte neu drucken.")
    count_columns, amount_columns = (code >> 5) & 15, (code >> 3) & 3
    include_balances, page_no = bool((code >> 2) & 1), (code & 3) + 1
    layout = sheet.build_layout(count_columns, amount_columns, include_balances)

    type_ids = []
    for index, column_x in enumerate(layout["count_x"] + layout["amount_x"]):
        boxes = layout["count_boxes"] if index < count_columns else layout["amount_boxes"]
        _, shift = _read_cell(mask, _at(boxes, column_x, sheet.ROWS_TOP))
        type_id = _read_code(mask, column_x + 4, sheet.TYPE_CODE_Y, sheet.TYPE_ID_BITS, sheet.TYPE_ID_BITS + 2, shift)
        if type_id is None:
            raise SheetReadError("Eine Spaltenkennung ist nicht lesbar. Bitte schärfer und heller aufnehmen.")
        type_ids.append(type_id)
    count_ids, amount_ids = type_ids[:count_columns], type_ids[count_columns:]

    rows = []
    for index in range(sheet.ROWS_PER_PAGE):
        top = sheet.ROWS_TOP - index * sheet.ROW_H
        attend_results, attend_shift = _read_cell(mask, _at(layout["attend_boxes"], 0, top))
        paid_results, paid_shift = _read_cell(mask, _at(layout["paid_boxes"], 0, top))
        # Gastzeilen haben keine Anwesenheitskästchen: dort am ersten Zählfeld ausrichten.
        first_x = (layout["count_x"] + layout["amount_x"])[0]
        _, first_shift = _read_cell(mask, _at(layout["count_boxes"] if count_columns else layout["amount_boxes"], first_x, top))
        member_id = _read_code(mask, sheet.MARGIN + 1, top - 9, sheet.MEMBER_ID_BITS, sheet.MEMBER_CODE_PER_ROW,
                               (0, first_shift[1]))
        if member_id is None:
            break
        attendance = {}
        if member_id:
            attendance = {key: result[0] for key, result in zip(sheet.ATTEND_KEYS, attend_results)}
        counts = {type_id: _summary(_read_cell(mask, _at(layout["count_boxes"], column_x, top))[0])
                  for type_id, column_x in zip(count_ids, layout["count_x"])}
        amounts = {}
        for type_id, column_x in zip(amount_ids, layout["amount_x"]):
            results, shift = _read_cell(mask, _at(layout["amount_boxes"], column_x, top))
            group = _summary(results)
            group["field"] = _write_field(gray, mask, column_x + layout["amount_field_dx"], top - 19,
                                          column_x + layout["amount_w"] - 3, 17, shift)
            amounts[type_id] = group
        paid = {key: result[0] for key, result in zip(sheet.PAID_KEYS, paid_results)}
        paid["field"] = _write_field(gray, mask, layout["paid_field_x"], top - 19,
                                     layout["paid_x"] + sheet.PAID_COL_W - 4, 17, paid_shift)
        guest_name = None
        if not member_id:
            guest_name = _write_field(gray, mask, layout["name_x"] + 25, top - 17, layout["attend_x"] - 4, 17,
                                      (0, first_shift[1]))
        rows.append({
            "member_id": member_id,
            "attendance": attendance,
            "counts": counts,
            "amounts": amounts,
            "paid": paid,
            "guest_name": guest_name,
        })
    if not rows:
        raise SheetReadError("Keine Mitgliederzeile erkannt.")

    fields = {key: _write_field(gray, mask, x1, baseline - 2, x2, 19)
              for key, (x1, baseline, x2) in sheet.PAGE_FIELDS.items()}
    return {"page": page_no, "count_ids": count_ids, "amount_ids": amount_ids, "rows": rows, "fields": fields}


def read_sheet(data):
    """Ganzen Upload auswerten; mehrere Seiten desselben Bogens werden zusammengeführt."""
    pages = sorted((read_page(image) for image in load_pages(data)), key=lambda page: page["page"])
    if not pages:
        raise SheetReadError("Die Datei enthält keine Seite.")
    first = pages[0]
    if len({page["page"] for page in pages}) != len(pages):
        raise SheetReadError("Eine Bogenseite ist doppelt im Upload.")
    for page in pages[1:]:
        if page["count_ids"] != first["count_ids"] or page["amount_ids"] != first["amount_ids"]:
            raise SheetReadError("Die Seiten gehören nicht zum selben Bogen.")
    fields = dict(first["fields"])
    for page in pages[1:]:
        for key, value in page["fields"].items():
            fields[key] = fields.get(key) or value
    return {
        "count_ids": first["count_ids"],
        "amount_ids": first["amount_ids"],
        "rows": [row for page in pages for row in page["rows"]],
        "fields": fields,
    }
