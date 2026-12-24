"""Turn recognized words with positions into nutrition values.

The parser works on geometry, not on line text, so it accepts both the Apple Vision and
the Tesseract word lists. Steps: remove skew, link words into rows, read numbers, assign
them to a printed column, then test the result against physical constraints.
"""

import itertools
import math
import re
import statistics
import unicodedata
from dataclasses import dataclass

from nutrients import NUTRIENTS, estimate

LEXICON = {
    "satfat": r"насите|насыщ|насич|saturat|satures|gesattigt|\bsaturi\b|\bsaturadas?\b|\bsaturados?\b|verzadigd|mattat|mattede|mettet|nasycon|nasycen|tyydyt|telitett|مشبع",
    "fat": r"мазнин|\bжир|\bfats?\b|matieres? grasses|lipides?|\bfett\b|\bgrassi\b|\bgrasas?\b|\bvet(?:ten)?\b|\blipidos\b|\bgorduras?\b|tłuszcz|tluszcz|\brasva|\bfedt\b|\btuky?\b|\bzsir|\bgrasimi\b|دهون|دهن|دسم",
    "carbs": r"въглехидр|углевод|вуглевод|carbohydr|\bcarbs?\b|glucides|kohle[nm]?hydrat|carboidrati|\bcarbohidratos\b|hidratos de|\bhidratos\b|koolhydra|kolhydrat|kulhydrat|karbohydrat|weglowodan|węglowodan|hiilihydra|sacharid|szenhidrat|glucide\b|كربوهيدرات|كاربوهيدرات|نشويات",
    "sugar": r"захар|сахар|цукр|\bsugars?\b|\bsucres?\b|\bzucker\b|zuccheri|azucares|\bsuikers?\b|acucares|socker|sukker|cukry|cukrow|sokere|cukrok|zaharuri|سكريات|السكر\b|\bسكر\b",
    "fiber": r"фибри|влакнин|клетчат|пищевые волокна|\bfib(?:re|er)s?\b|ballaststoff|\bfibr[ae]s?\b|\bvezels?\b|błonnik|blonnik|kuitu|\bfiber\b|vlaknina|\bfibre\b|الياف|اليف",
    "protein": r"белтъ|белтьц|\bбелк|\bбілк|protei|eiwei|\beiwit|białko|bialko|bilkoviny|feherje|بروتين",
    "salt": r"\bсол\b|\bсоль\b|\bсіль\b|\bsalt\b|\bsel\b|\bsalz\b|\bsale\b|\bsal\b|\bzout\b|\bsol\b|\bsuola|\bsare\b|\bملح\b|الملح",
    "sodium": r"\bsodium\b|\bnatrium\b|\bsodio\b|صوديوم",
    "energy": r"енерг|энерг|ккал|energ|calorie|calorias|\bbrennwert|\bkcal\b|\bkj\b|طاقه|سعر",
}
LEXICON = {key: re.compile(pattern) for key, pattern in LEXICON.items()}
# These contain a nutrient word but report a different quantity.
OTHER = re.compile(
    r"\btrans\b|mono|poly|added|includes?|ajoutes|polyol|alcohol|omega|starch|amidon|starke"
    r"|calories from|\bfrom fat|ingredient|contains|sweetener|مضاف|متحول"
)
HUNDRED = re.compile(r"(?<![\d.,])100\s*(grams?|gramm|grammes?|g|gr|gm|mll?|г|мл|جم|جرام|غ|غم|غرام|مل|مليلتر)(?![a-z])")
PORTION = re.compile(
    r"serving|portion|porzione|porcion|\bportie\b|porcja|\bper\s+(?:pack|bar|cup|bottle|can)\b|حصه"
)
SIZE = re.compile(
    r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s*(grams?|gramm|grammes?|g|gr|gm|ml|جم|جرام|غ|غم|غرام|مل)(?![a-z])"
)
NUMBER = re.compile(
    r"(?P<less><|less than|\btraces?\b)?\s*"
    r"(?P<value>(?<![\d.,])\d{1,4}(?:\s?[.,]\s?\d{1,3})?)"
    r"\s*(?P<unit>kj|kcal|cal|кдж|ккал|мг|г|mg|mcg|g|gr|gm|ml|%|جم|جرام|غ|غم|غرام|ملجم|مجم|مل|كيلو|سعره?|kg)?(?![a-zа-я])"
)
GRAMS = {"г", "g", "gr", "gm", "جم", "جرام", "غ", "غم", "غرام"}
MILLIGRAMS = {"мг", "mg", "ملجم", "مجم"}
ENERGY = {"кдж": "kj", "ккал": "kcal"}
LIQUID = {"ml", "mll", "мл", "مل", "مليلتر"}
DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹٫٪", "01234567890123456789.%")


@dataclass
class Word:
    text: str
    x0: float
    x1: float
    y: float
    h: float
    quad: tuple

    @property
    def x(self):
        return (self.x0 + self.x1) / 2


@dataclass
class Number:
    value: float
    unit: str
    x: float
    less: bool
    raw: str


def simplify(text):
    text = unicodedata.normalize("NFKD", text.translate(DIGITS).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return text.translate(str.maketrans("ةى|", "هي "))


def straighten(raw, width, height):
    """Rotate word boxes by the median baseline angle, in pixel space."""
    points = []
    for w in raw:
        q = w["q"]
        points.append([(q[i] * width, q[i + 1] * height) for i in range(0, 8, 2)])
    angles = [
        math.atan2(p[1][1] - p[0][1], p[1][0] - p[0][0])
        for p, w in zip(points, raw)
        if len(w["t"]) >= 3
    ]
    angle = statistics.median(angles) if angles else 0
    c, s = math.cos(-angle), math.sin(-angle)
    words = []
    for w, p in zip(raw, points):
        r = [(x * c - y * s, x * s + y * c) for x, y in p]
        xs, ys = [a for a, _ in r], [b for _, b in r]
        tall = (math.dist(r[0], r[3]) + math.dist(r[1], r[2])) / 2
        words.append(
            Word(simplify(w["t"]), min(xs), max(xs), sum(ys) / 4, max(tall, 1), tuple(w["q"]))
        )
    return words


def link(words):
    """Chain each word to its nearest right neighbour on the same local baseline.

    Local links follow a curved wrapper, where one global row height would drift.
    """
    parent = list(range(len(words)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    order = sorted(range(len(words)), key=lambda i: words[i].x0)
    taken = set()
    for a in order:
        w, best = words[a], None
        for b in order:
            o = words[b]
            if a == b or b in taken or o.x0 < w.x0 + 0.3 * (w.x1 - w.x0):
                continue
            size = min(w.h, o.h)
            if max(w.h, o.h) > 2.2 * size:
                continue
            gap, drift = max(0, o.x0 - w.x1), abs(o.y - w.y)
            if drift > (0.45 if gap < 4 * size else 0.6) * size:
                continue
            cost = gap + 3 * drift
            if best is None or cost < best[0]:
                best = (cost, b)
        if best:
            taken.add(best[1])
            parent[root(best[1])] = root(a)
    rows = {}
    for i in range(len(words)):
        rows.setdefault(root(i), []).append(words[i])
    return sorted(
        (sorted(r, key=lambda w: w.x0) for r in rows.values()),
        key=lambda r: statistics.mean(w.y for w in r),
    )


def compose(row):
    """Row text plus a character-to-word map used to recover number positions."""
    text, owner = "", []
    arabic = sum("\u0600" <= c <= "\u06ff" for w in row for c in w.text)
    latin = sum("a" <= c <= "z" for w in row for c in w.text)
    # Right-to-left rows read from the right, which puts the unit after its number.
    for word in reversed(row) if arabic > latin else row:
        if text:
            text += " "
            owner.append(word)
        text += word.text
        owner += [word] * len(word.text)
    # Letter O next to a gram unit or decimal point is a zero.
    text = re.sub(r"(?<![a-z\d])o(?=\s?(?:g|mg)\b)", "0", text)
    text = re.sub(r"(?<=\d)o(?=\s?(?:g|mg|\d)\b)", "0", text)
    text = re.sub(r"(?<![a-z\d])o(?=[.,]\d)", "0", text)
    text = re.sub(r"(?<=[.,])o(?=\s?g\b|\d)", "0", text)
    return text, owner


def numbers(text, owner):
    found = []
    for m in NUMBER.finditer(text):
        span = owner[m.start("value") : m.end("value")]
        found.append(
            Number(
                float(re.sub(r"\s", "", m["value"]).replace(",", ".")),
                ENERGY.get(m["unit"], m["unit"] or ""),
                (span[0].x0 + span[-1].x1) / 2,
                bool(m["less"]),
                re.sub(r"\s", "", m["value"]),
            )
        )
    return found


def columns(rows):
    """Find the printed per-100 column and, if present, a serving column."""
    hundred, serving, size = [], [], None
    for row in rows:
        text, owner = compose(row)
        nutrient_row = any(
            p.search(text) for k, p in LEXICON.items() if k not in ("energy", "salt")
        )
        for m in HUNDRED.finditer(text):
            span = owner[m.start() : m.end()]
            kind = "100ml" if m[1] in LIQUID else "100g"
            hundred.append(((span[0].x0 + span[-1].x1) / 2, span[0].y, kind))
        if nutrient_row:
            continue
        for m in SIZE.finditer(text):
            value = float(m[1].replace(",", "."))
            if value == 100 or not 1 <= value <= 999:
                continue
            context = PORTION.search(text) or HUNDRED.search(text) or re.search(
                r"\b(?:per|pro|par|por|pour|je)\b[^:]{0,30}$", text[: m.start()]
            )
            if context:
                span = owner[m.start() : m.end()]
                serving.append(((span[0].x0 + span[-1].x1) / 2, span[0].y))
                size = size or (value, "ml" if m[2] in LIQUID else "g")
        if not SIZE.search(text) and (m := PORTION.search(text)):
            span = owner[m.start() : m.end()]
            serving.append(((span[0].x0 + span[-1].x1) / 2, span[0].y))
    return hundred, serving, size


def running(lines, queued=False):
    """Read values printed as a sentence or as two nutrient blocks side by side.

    By default the latest name claims the next value. With queued names, values go to
    the oldest unclaimed name, which suits "Fat, saturates: 28 g, 11 g" layouts.
    """
    pieces, owner = [], []
    for text, words in lines:
        pieces.append(text)
        owner += [*words, None]
    text = " ".join(pieces)
    marks = []
    for key, pattern in LEXICON.items():
        if key != "energy":
            marks += [(m.start(), 1, key) for m in pattern.finditer(text)]
    marks += [(m.start(), 0, None) for m in OTHER.finditer(text)]
    starts = [m.start() for m in re.finditer(r"energ|calorie|brennwert|\d\s*kj|\d\s*kcal", text)]
    if not starts:
        return {}, []
    # A per-portion sentence may come first. Start at the energy value after "per 100 g".
    header = HUNDRED.search(text)
    begin = next((p for p in starts if header and p > header.start()), starts[0])
    items = [n for n in marks if n[0] >= begin]
    for m in NUMBER.finditer(text):
        if m.start("value") >= begin:
            items.append((m.start("value"), 2, m))
    items.sort(key=lambda i: (i[0], i[1]))
    table, energy, waiting, since = {}, [], [], 0
    for place, kind, item in items:
        if kind < 2:
            if not queued:
                waiting = [item]
            elif item not in waiting and item not in table:
                waiting.append(item)
            since = place
            continue
        unit = ENERGY.get(item["unit"], item["unit"] or "")
        words = [w for w in owner[item.start("value") : item.end("value")] if w]
        if not words:
            continue
        number = Number(
            float(re.sub(r"\s", "", item["value"]).replace(",", ".")),
            unit, (words[0].x0 + words[-1].x1) / 2, bool(item["less"]),
            re.sub(r"\s", "", item["value"]),
        )
        if unit in ("kj", "kcal"):
            if len(energy) < 2:
                energy.append((words, [number]))
        elif waiting and unit in GRAMS | MILLIGRAMS and place - since < 60:
            current = waiting.pop(0)
            if current and current not in table:
                table[current] = (words, [number])
    return table, energy


def classify(text):
    if OTHER.search(text):
        # "Fat ... of which saturates" is fine. "Trans fat" and "added sugars" are not.
        return None
    for key in ("satfat", "sugar", "fiber", "protein", "carbs", "fat", "sodium", "salt"):
        if LEXICON[key].search(text):
            return key
    return "energy" if LEXICON["energy"].search(text) else None


def parse(raw, width, height):
    """Return fields, basis, per-field confidence and the photo regions that support them."""
    empty = dict(
        fields={}, confidence={}, regions=[], checks=[], text="", portion=None, balanced=False
    )
    if not raw:
        return empty
    rows = link(straighten(raw, width, height))
    lines = [compose(r) for r in rows]
    empty["text"] = "\n".join(t for t, _ in lines)[:5000]
    hundred, serving, size = columns(rows)
    table, extra = {}, []
    for row, (text, owner) in zip(rows, lines):
        key = classify(text)
        if not key:
            continue
        found = [n for n in numbers(text, owner) if n.unit != "%"]
        if key == "energy":
            energy = [n for n in found if n.unit in ("kcal", "cal", "kj") or n.unit.startswith("سعر")]
            if not energy and re.search(r"calorie|calorias", text):
                energy = [n for n in found if n.value >= 1 and not n.unit][:2]
            for n in energy:
                n.unit = "kj" if n.unit == "kj" else "kcal"
            if not energy and (m := re.search(r"(\d{2,4})\s?/\s?(\d{1,3})(?!\d)", text)):
                # "Energy (kJ/kcal) 1084/258": the ratio itself identifies the units.
                high, low = int(m[1]), int(m[2])
                if low and 4 <= high / low <= 4.4:
                    x = owner[m.start()].x if owner[m.start()] else 0
                    energy = [
                        Number(high, "kj", x, False, m[1]), Number(low, "kcal", x, False, m[2])
                    ]
            if energy:
                extra.append((row, energy))
            continue
        found = [
            n
            for n in found
            if n.unit in GRAMS | MILLIGRAMS or (not n.unit and n.value <= 100 * 10)
        ]
        # The first complete panel wins. Later repeats are usually a second language.
        if found and key not in table:
            table[key] = (row, found)
    readings = ((table, extra), running(lines), running(lines, queued=True))
    results = [
        solve(rows, *found, hundred, serving, size) for found in readings if len(found[0]) >= 2
    ]
    results = [f for f in results if f]
    if not results:
        return empty
    # Prefer the reading that satisfies the energy balance, then the fuller one.
    best = max(results, key=lambda f: (quality(f), f is results[0]))
    return dict(best, text=empty["text"])


def quality(result):
    """Rank rival readings: energy balance first, then coverage, minus contradictions."""
    f = result["fields"]
    broken = (f.get("satfat", 0) > f.get("fat", 100) + 0.1) + (
        f.get("sugar", 0) > f.get("carbs", 100) + 0.1
    )
    return result["balanced"] + len(f) / 6 - 0.7 * broken


def solve(rows, table, extra, hundred, serving, size):
    """Pick a column, repair digits under physical constraints and grade each value."""
    # Choose the column. Geometry first, then the ratio between columns.
    spread = max(w.x1 for r in rows for w in r) - min(w.x0 for r in rows for w in r)
    kinds = [k for _, _, k in hundred]
    basis = max(set(kinds), key=kinds.count) if kinds else None
    checks, scale, portion = [], 1.0, None
    first = min(statistics.mean(w.y for w in r) for r, _ in table.values())
    above = [h for h in hundred if h[1] < first + 2 * rows[0][0].h] or hundred
    anchor = above[-1][0] if above else None
    if len({k for _, _, k in above}) > 1:
        # Powders print "as sold" per 100 g before "prepared" per 100 ml.
        anchor, _, basis = min(above)
    pairs = [
        [n for n in found if n.unit in GRAMS or not n.unit]
        for _, found in table.values()
    ]
    multi = sum(len(p) >= 2 for p in pairs) >= max(1, len(pairs) / 2)
    rank = ratio = None
    if basis and multi:
        ratios = [p[1].value / p[0].value for p in pairs if len(p) >= 2 and p[0].value >= 1]
        ratio = statistics.median(ratios) if ratios else None
        if size and ratio:
            forward = abs(math.log(max(ratio, 1e-3) / (size[0] / 100)))
            backward = abs(math.log(max(ratio, 1e-3) / (100 / size[0])))
            if min(forward, backward) < 0.15:
                rank = 0 if forward < backward else 1
                checks.append("Serving column agrees with the per-100 column.")
        if rank is None and anchor is not None:
            xs = [
                statistics.median(p[i].x for p in pairs if len(p) >= 2) for i in (0, 1)
            ]
            rank = int(abs(xs[1] - anchor) < abs(xs[0] - anchor))
            if min(abs(x - anchor) for x in xs) > 0.25 * spread:
                rank = 0
                checks.append("Column chosen by position. Check it against the package.")
        rank = rank or 0
    elif not basis and not size and {"kj", "kcal"} <= {n.unit for _, g in extra for n in g}:
        # EU rules require kJ with kcal per 100 g or ml, so a cut-off heading is recoverable.
        # A volume elsewhere on the panel means a drink.
        drink = any(re.search(r"\d\s?(?:ml|cl)", w.text) or w.text in ("ml", "cl") for r in rows for w in r)
        basis = "100ml" if drink else "100g"
        checks.append(
            f"The heading is not visible. Per 100 {basis[3:]} is assumed. Check the unit."
        )
    elif not basis:
        # A panel with only a serving column, such as a US Nutrition Facts label.
        if not size or not 5 <= size[0] <= 500:
            return None
        portion, scale = size, 100 / size[0]
        basis = "100ml" if size[1] == "ml" else "100g"
        rank = 0
        checks.append(f"Converted from a {size[0]:g} {size[1]} serving.")

    typical = None
    if rank is not None:
        xs = [p[rank].x for p in pairs if len(p) > rank]
        typical = statistics.median(xs) if xs else None

    def pick(found):
        if len(found) == 1 or rank is None:
            if multi and typical is not None and abs(found[0].x - typical) > 0.12 * spread:
                return None
            return found[0]
        if typical is not None:
            return min(found, key=lambda n: abs(n.x - typical))
        return found[min(rank, len(found) - 1)]

    printed = [n.raw for _, found in table.values() for n in found if n.unit in GRAMS]
    fine = sum(bool(re.search(r"[.,]\d\d", raw)) for raw in printed)
    tenths = len(printed) >= 2 and fine <= len(printed) / 4
    options, regions = {}, {}
    for key, (row, found) in table.items():
        number = pick(found)
        if number is None:
            continue
        value = number.value / 1000 if number.unit in MILLIGRAMS else number.value
        if key == "sodium":
            if "salt" in table:
                continue
            key, value = "salt", value * 2.5
        choices = [(value, 0.0)]
        peers = [n for n in found if n.unit in GRAMS or not n.unit]
        if not number.unit and len(number.raw) >= 2 and number.raw[-1] in "96":
            # An OCR engine often reads the gram suffix as 9.
            cut = number.raw[:-1].rstrip(".,")
            if cut:
                choices.append((float(cut.replace(",", ".")), 0.15))
                if re.search(r"[.,]\d[96]$", number.raw) and tenths:
                    # The other rows print one decimal, so the second one is the suffix.
                    choices = [(choices[1][0], 0.0), (value, 0.15)]
        if "." not in number.raw and "," not in number.raw and number.value >= 10:
            choices.append((value / 10, 0.4))
        if ratio and rank is not None and len(peers) >= 2 and number in peers[:2]:
            # The serving column repeats each value at a known ratio.
            other = peers[1 - rank].value
            twin = other / ratio if rank == 0 else other * ratio
            choices = [
                (v, p + 0.6 * (abs(v - twin) > max(0.3, 0.15 * max(v, twin)))) for v, p in choices
            ]
        possible = [(v * scale, p) for v, p in choices if v * scale <= 100.5]
        if possible:
            options[key], regions[key] = possible, row
    if not options:
        return None

    # Energy: prefer a kcal and kJ pair that agree.
    kcal = None
    readings = [(row, n) for row, group in extra for n in group]
    kcals = [(r, n) for r, n in readings if n.unit == "kcal"]
    kjs = [(r, n) for r, n in readings if n.unit == "kj"]
    limit = 950 / scale
    target = None
    if typical is not None and multi and len(kcals) >= 2:
        target = min(kcals, key=lambda t: abs(t[1].x - typical))
    matched = [
        (r, n)
        for r, n in kcals
        if any(abs(k.value - 4.184 * n.value) <= max(6, 0.04 * k.value) for _, k in kjs)
    ]
    energies = [(r, n.value * scale, 0.0) for r, n in kcals if n.value <= limit]
    energies += [(r, n.value / 4.184 * scale, 0.05) for r, n in kjs if n.value / 4.184 <= limit]
    preferred = target or (matched[0] if matched else None)

    # Constraint decoding: choose the reading with the smallest energy residual.
    macros = [k for k in ("fat", "carbs", "protein") if k in options]
    best = None
    names = list(options)
    pool = [e for e in energies] or [(None, None, 0.0)]
    combos = itertools.islice(itertools.product(*(options[k] for k in names)), 512)
    for combo in combos:
        values = {k: v for k, (v, _) in zip(names, combo)}
        cost = sum(p for _, p in combo)
        if values.get("satfat", 0) > values.get("fat", 100) + 0.1:
            cost += 1
        if values.get("sugar", 0) > values.get("carbs", 100) + 0.1:
            cost += 1
        if sum(values.get(k, 0) for k in ("fat", "carbs", "protein", "salt")) > 103:
            cost += 2
        guess = estimate(values)
        for row, energy, penalty in pool:
            total = cost + penalty
            if energy is not None and guess is not None:
                total += min(2, 4 * abs(guess - energy) / max(energy, 40))
            if preferred and energy is not None and abs(energy - preferred[1].value * scale) > 0.5:
                total += 0.6 if target else 0.3
            if best is None or total < best[0]:
                best = (total, values, row, energy, combo)
    _, values, row, kcal, combo = best
    if sum(values.get(k, 0) for k in ("fat", "carbs", "protein", "salt")) > 103:
        return None
    if kcal is not None:
        values["kcal"] = kcal
        regions["kcal"] = row
    # Known nutrients alone may not exceed the printed energy. Such a reading is wrong
    # somewhere, and no single row shows where, so keep only the energy.
    least = 9 * max(values.get("fat", 0), values.get("satfat", 0)) + 4 * (
        max(values.get("carbs", 0), values.get("sugar", 0)) + values.get("protein", 0)
    )
    if kcal is not None and least > 1.25 * kcal + 25:
        values = {"kcal": kcal}
        checks.append("The other values contradict the printed energy, so they are left out.")
    guess = estimate(values)
    balanced = (
        guess is not None
        and kcal is not None
        and abs(guess - kcal) <= max(15, 0.12 * max(kcal, guess))
    )
    if balanced:
        checks.insert(0, "Fat, carbohydrate and protein add up to the printed energy.")
    elif guess is not None and kcal is not None:
        checks.insert(0, "Energy does not match the macronutrients. Check each value.")
    consistent = kcal is not None and any(
        abs(k.value * scale - 4.184 * kcal) <= max(6 * scale, 0.04 * k.value * scale)
        for _, k in kjs
    )
    changed = {k for k, (_, p) in zip(names, combo) if p}
    confidence = {}
    for key in values:
        score = 0.6
        if balanced and key in (*macros, "kcal"):
            score = 0.95
        elif key == "kcal" and consistent:
            score = 0.9
        elif balanced:
            score = 0.8
        elif guess is not None and kcal is not None and key in (*macros, "kcal"):
            score = 0.35
        if key == "salt" and values[key] > 8 and not balanced:
            score = 0.35
        for part, whole in (("satfat", "fat"), ("sugar", "carbs")):
            if key in (part, whole) and values.get(part, 0) > values.get(whole, 100) + 0.1:
                score = 0.35
        if balanced and key in macros and values[key] * (9 if key == "fat" else 4) < 0.12 * kcal:
            # Too small to be confirmed by the energy sum.
            score = 0.8
        if key in changed:
            score = min(score, 0.7)
        confidence[key] = score
    fields = {
        k: round(values[k], 2 if portion or k == "salt" else 3)
        for k in NUTRIENTS
        if k in values and values[k] <= NUTRIENTS[k][2]
    }
    if not fields:
        return None
    fields["basis"] = basis
    boxes = []
    for key in fields:
        if key in regions and regions[key]:
            q = [w.quad for w in regions[key]]
            boxes.append(
                dict(
                    key=key,
                    box=[
                        round(min(min(p[0::2]) for p in q), 4),
                        round(min(min(p[1::2]) for p in q), 4),
                        round(max(max(p[0::2]) for p in q), 4),
                        round(max(max(p[1::2]) for p in q), 4),
                    ],
                )
            )
    return dict(
        fields=fields,
        confidence=confidence,
        regions=boxes,
        checks=checks,
        balanced=balanced,
        portion=portion and f"{portion[0]:g} {portion[1]}",
    )
