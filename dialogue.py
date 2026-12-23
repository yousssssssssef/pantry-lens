"""Bounded dialogue acts. Product IDs are the only state carried between turns."""

import re
from decimal import ROUND_HALF_UP, Decimal
from time import perf_counter

from catalog import valid
from retrieval import normalize


def amount(row, key, scale=1):
    if row[key] is None:
        return "unknown"
    value = (Decimal(str(row[key])) * Decimal(str(scale))).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )
    return str(value).rstrip("0").rstrip(".") + (" kcal" if key == "kcal" else " g")


def profile(row, portion=None):
    unit = row["basis"][3:]
    scale = 1
    if portion:
        size, requested = portion
        if requested != unit or not 0 < size <= 10000:
            return f"Use a positive portion in {unit} up to 10000. The source reports per {row['basis']}."
        scale = Decimal(str(size)) / 100
    hint = " (unit inferred)" if row.get("basis_inferred") else ""
    return f"{row['name']} · {scale * 100:g} {unit}{hint} — {amount(row, 'kcal', scale)}, {amount(row, 'sugar', scale)} total sugars, {amount(row, 'protein', scale)} protein, {amount(row, 'fat', scale)} fat."


def respond(index, q, mode="hybrid", context=(), filters=None):
    start = perf_counter()
    q = q.strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    focus = [index.by_id[i] for i in context if i in index.by_id]

    def reply(answer, rows=(), method="context", keep=False):
        return {
            "answer": answer,
            "results": [{"score": 0.0, **r} for r in rows],
            "context": [r["id"] for r in (focus if keep else rows)][:10],
            "ms": round((perf_counter() - start) * 1000, 2),
            "method": method,
        }

    def compare(rows):
        if len(rows) != 2 or rows[0]["id"] == rows[1]["id"]:
            return reply("Choose two distinct products.", keep=True)
        if rows[0]["basis"] != rows[1]["basis"]:
            return reply(
                "Different units. A direct comparison requires the same basis.",
                rows,
                "comparison",
            )
        return reply(" ".join(map(profile, rows)), rows, "comparison")

    if q.startswith("compare:"):
        return compare([index.by_id[i] for i in q[8:].split(",") if i in index.by_id])
    if q.startswith("id:"):
        r = index.by_id.get(q[3:])
        return reply(profile(r), [r], "record") if r else reply("Unknown product ID.")
    code = re.sub(r"[ -]", "", q)
    if code.isdigit():
        if not valid(code):
            return reply(
                "Invalid barcode length or check digit. Check the printed digits.",
                method="barcode",
            )
        r = index.codes.get(code.zfill(14))
        if not r:
            return dict(
                reply(
                    "This barcode is new. Add the product from its nutrition label or check Open Food Facts.",
                    method="barcode",
                ),
                missing_code=code,
            )
        return reply(profile(r), [r], "barcode")
    if re.fullmatch(r"[0-9\s.]+", q) and q:
        return reply("Invalid barcode. Use only the printed digits.", method="barcode")
    s = normalize(q)
    # An exact package name can itself contain a quantity or a word like protein.
    if (
        mode == "smart"
        and s in index.labels
        and s not in ("ingredients", "protein", "sugar", "fat", "calories", "nutrition")
    ):
        hits = index.rank(q, mode, filters)
        if hits and hits[0]["score"] >= 1:
            return reply("Top candidate · " + profile(hits[0]), hits, mode)

    match = re.search(r"(?<![\w.,])(-?\d+(?:[.,]\d+)?)\s*(ml|g|grams?)\b", q.lower())
    goal = next(
        (
            key
            for key, words in [
                ("sugar", "less sugar|lower sugar"),
                ("protein", "more protein|higher protein"),
                ("kcal", "fewer calories|less calories|lower calorie"),
            ]
            if re.search(words, s)
        ),
        None,
    )
    if (
        s
        in (
            "healthier",
            "healthier alternative",
            "find me a healthier alternative",
            "alternatives",
            "alternative",
        )
        or "weight loss" in s
    ):
        return reply(
            "Choose a measurable goal for comparison. Try less sugar, more protein or fewer calories. I cannot assess personal diet suitability.",
            keep=True,
        )
    if re.search(
        r"\b(safe|allergic|allergy|diabetes|diabetic|suitable|gluten free|sugar free|nut free|dairy free)\b",
        s,
    ):
        return reply(
            "I cannot verify suitability or free-from claims. Check the current package. Ingredient filters only match recorded text.",
            keep=True,
        )
    if (
        match
        and not re.search(
            r"how|sugar|protein|fat|kcal|calorie|portion|serving|nutrition|\bin\b", s
        )
        and re.search(r"[a-zA-Z]{2,}", q[: match.start()] + q[match.end() :])
    ):
        match = None
    if (
        match
        or goal
        or s.startswith("compare")
        or re.search(
            r"\b(ingredients?|allergens?|contains|how much|calories|nutrition)\b", s
        )
        or s in ("protein", "sugar", "fat")
    ):
        if not focus:
            return reply("Select a product first, then ask about it.")
        r = focus[0]
        if s.startswith("compare"):
            other = re.sub("^compare (with |to )?", "", s)
            return (
                compare([r] + index.rank(other, mode, filters, k=1))
                if other not in ("compare", "them", "both")
                else compare(focus[:2])
            )
        # Avoid answering about a prior selection when a new name is present.
        residual = normalize(
            q if match is None else q[: match.start()] + " " + q[match.end() :]
        )
        generic = set(
            "how much many is are there in of per for this that the it product serving portion contains does have contain ingredients ingredient allergens allergen calories calorie kcal nutrition nutritional facts sugar sugars total fat protein g grams gram ml less lower fewer more higher with please show me alternative alternatives".split()
        )
        extra = (
            set(residual.split())
            - generic
            - set(
                normalize(
                    r["name"] + " " + r["brand"] + " " + " ".join(r["aliases"])
                ).split()
            )
        )
        if extra:
            return reply(
                "Please search for the product by name or barcode, then select it before asking about nutrition.",
                keep=True,
            )
        if goal:
            if r[goal] is None:
                return reply("The starting value is unknown.", [r], keep=True)
            sign = -1 if goal == "protein" else 1
            options = [
                a
                for a in index.rows
                if normalize(a["category"]) == normalize(r["category"])
                and a["basis"] == r["basis"]
                and a[goal] is not None
                and sign * (a[goal] - r[goal]) < 0
            ]
            if not r["category"] or r["category"].lower() in {
                "unknown",
                "other",
                "uncategorized",
            }:
                options = []
            if filters and any(v is not None and v != "" for v in filters.values()):
                allowed = {
                    a["id"] for a in index.rank("", mode, filters, k=len(index.rows))
                }
                options = [a for a in options if a["id"] in allowed]
            options.sort(key=lambda a: (sign * a[goal], a["id"]))
            msg = f"{r['name']} has {amount(r, goal)} {goal} per {r['basis']}. "
            if not options:
                return reply(msg + "No comparable match found.", [r], keep=True)
            return reply(
                msg
                + f"Best by this measure in {r['category']}: {options[0]['name']} at {amount(options[0], goal)}.",
                options[:10],
                "alternatives",
                keep=True,
            )
        if "ingredient" in s or "allergen" in s or "contains" in s:
            return reply(
                f"{r['name']} · Ingredients: {r['ingredients'] or 'unknown'}. Allergen tags: {', '.join(r['allergens']) or 'unknown'}. Check the package. Missing tags do not establish absence.",
                [r],
                keep=True,
            )
        portion = (
            (float(match[1].replace(",", ".")), "ml" if match[2] == "ml" else "g")
            if match
            else None
        )
        return reply(profile(r, portion), [r], keep=True)
    q = re.sub(r"^(?:show me|find me|find|search for)\s+", "", q, flags=re.IGNORECASE)
    rows = index.rank(q, mode, filters)
    return reply(
        ("Top candidate · " + profile(rows[0]))
        if rows
        else "No match. Try a brand, product name or barcode.",
        rows,
        mode,
    )
