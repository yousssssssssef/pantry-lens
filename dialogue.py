"""Bounded dialogue acts. Product IDs are the only state carried between turns."""

import re
from decimal import ROUND_HALF_UP, Decimal
from time import perf_counter

from catalog import valid
from nutrients import NUTRIENTS, levels, mentions
from retrieval import normalize

UNITS = {
    "g": (1, "g"), "gram": (1, "g"), "grams": (1, "g"), "kg": (1000, "g"),
    "oz": (28.3495, "g"), "lb": (453.592, "g"),
    "ml": (1, "ml"), "cl": (10, "ml"), "l": (1000, "ml"), "liter": (1000, "ml"),
    "litre": (1000, "ml"), "fl oz": (29.5735, "ml"),
}
ASKED = {
    "kcal": r"calories?|kcal|energy",
    "satfat": r"saturate[sd]?(?: fat)?",
    "fat": r"fats?",
    "carbs": r"carb(?:ohydrate)?s?",
    "sugar": r"sugars?",
    "fiber": r"fib(?:er|re)",
    "protein": r"proteins?",
    "salt": r"salt|sodium",
}
GOALS = [
    ("sugar", r"(?:less|lower|low|reduced) sugar"),
    ("satfat", r"(?:less|lower|low) saturated(?: fat)?"),
    ("fat", r"(?:less|lower|low|reduced) fat"),
    ("salt", r"(?:less|lower|low|reduced) (?:salt|sodium)"),
    ("carbs", r"(?:less|fewer|lower|low) carb(?:ohydrate)?s?"),
    ("protein", r"(?:more|higher|high) protein"),
    ("kcal", r"(?:fewer|less|lower|low) (?:calories?|energy)"),
]
SERVING = re.compile(r"(\d+(?:[.,]\d+)?)\s*(g|ml)\b", re.I)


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
    text = f"{row['name']} · {float(scale * 100):g} {unit}{hint} — {amount(row, 'kcal', scale)}, {amount(row, 'sugar', scale)} total sugars, {amount(row, 'protein', scale)} protein, {amount(row, 'fat', scale)} fat"
    if row.get("salt") is not None:
        text += f", {amount(row, 'salt', scale)} salt"
    return text + "."


def judge(row):
    """Explain the measurable facts. Do not collapse them into one health verdict."""
    names = {k: NUTRIENTS[k][0].lower() for k in NUTRIENTS}
    parts = [f"{level} {names[k]}" for k, level in levels(row).items()]
    text = f"{row['name']} per {row['basis']}: " + (", ".join(parts) or "too few values recorded")
    if row.get("nutriscore"):
        text += f". Nutri-Score {row['nutriscore'].upper()}"
    if row.get("nova"):
        text += f". NOVA group {row['nova']}"
    return text + ". This describes the product, not your diet."


def respond(index, q, mode="hybrid", context=(), filters=None):
    start = perf_counter()
    q = q.strip().translate(str.maketrans("٠١٢٣٤٥٦٧٨٩٫", "0123456789."))
    focus = [r for r in map(index.find, context) if r]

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
        return compare([r for r in map(index.find, q[8:].split(",")[:2]) if r])
    if q.startswith("id:"):
        r = index.find(q[3:])
        return reply(profile(r), [r], "record") if r else reply("Unknown product ID.")
    code = re.sub(r"[ -]", "", q)
    if code.isdigit():
        if not valid(code):
            return reply(
                "Invalid barcode length or check digit. Check the printed digits.",
                method="barcode",
            )
        r = index.lookup(code)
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
        hits = index.search(q, mode, filters)
        if hits and hits[0]["score"] >= 1:
            return reply("Top candidate · " + profile(hits[0]), hits, mode)

    match = re.search(
        r"(?<![\w.,])(-?\d+(?:[.,]\d+)?)\s*(fl oz|ml|cl|liter|litre|l|kg|grams?|g|oz|lb)\b",
        q.lower(),
    )
    goal = next((key for key, words in GOALS if re.search(rf"\b(?:{words})\b", s)), None)
    if focus and re.fullmatch(r"(?:is (?:it|this) )?(?:healthy|good for me|good|nutri ?score)", s):
        return reply(judge(focus[0]), focus[:1], keep=True)
    better = s in ("healthier", "healthier alternative", "better choice", "alternatives")
    if better and focus and index.store:
        options = index.store.alternatives(focus[0], "nutriscore", filters)
        if options:
            return reply(
                f"{focus[0]['name']} has Nutri-Score {focus[0]['nutriscore'].upper()}."
                f" These products in {focus[0]['category']} score better.",
                options,
                "alternatives",
                keep=True,
            )
    if (
        s
        in (
            "better choice",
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
    claim = re.search(
        r"\b(safe|allergic|allergy|diabetes|diabetic|suitable|gluten free|sugar free|nut free|dairy free)\b",
        s,
    )
    asks = re.search(r"^(?:is|are|can|does|do|will)\b|\b(?:safe|suitable|allergic|allergy)\b", s)
    if claim and (focus or asks or not index.store):
        return reply(
            "I cannot verify suitability or free-from claims. Check the current package. Ingredient filters only match recorded text.",
            keep=True,
        )
    if (
        match
        and not re.search(
            r"how|sugar|protein|fat|salt|carb|fib|kcal|calorie|portion|serving|nutrition|\bin\b", s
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
        or (focus and re.search(r"\bserving\b", s))
        or any(re.fullmatch(words, s) for words in ASKED.values())
    ):
        if goal and not focus:
            # "low sugar yogurt" without a selection browses the category by that measure.
            words = next(words for key, words in GOALS if key == goal)
            rest = re.sub(rf"\b(?:{words})\b|\b(?:with|and|in|show|me|find)\b", " ", s).strip()
            found = index.search(rest, mode, filters, k=40) if rest else []
            found = [a for a in found if a.get(goal) is not None and not a.get("flags")]
            if found:
                unit = max(("100g", "100ml"), key=[a["basis"] for a in found].count)
                found = [a for a in found if a["basis"] == unit]
                found.sort(key=lambda a: -a[goal] if goal == "protein" else a[goal])
                name = NUTRIENTS[goal][0].lower()
                return reply(
                    f"{rest.capitalize()} sorted by {name} per {unit}, among the closest matches.",
                    found[:10],
                    "sorted",
                )
        if not focus:
            return reply("Select a product first, then ask about it.")
        r = focus[0]
        if s.startswith("compare"):
            other = re.sub("^compare (with |to )?", "", s)
            return (
                compare([r] + index.search(other, mode, filters, k=1))
                if other not in ("compare", "them", "both")
                else compare(focus[:2])
            )
        # Avoid answering about a prior selection when a new name is present.
        residual = normalize(
            q if match is None else q[: match.start()] + " " + q[match.end() :]
        )
        generic = set(
            "how much many is are there in of per for this that the it product serving portion contains does have contain ingredients ingredient allergens allergen calories calorie kcal nutrition nutritional facts sugar sugars total fat protein g grams gram ml kg cl l oz lb fl liter litre cup less lower fewer more higher with please show me carb carbs carbohydrate carbohydrates fiber fibre salt sodium saturated saturates energy low reduced high one a any alternative alternatives".split()
        )
        contains = re.search(r"\bcontains?\s+(?:any\s+)?(\w[\w ]*)$", s)
        if contains and not goal and not match:
            term = contains[1].strip()
            recorded = normalize(r["ingredients"] + " " + " ".join(r["allergens"]))
            traces = normalize(" ".join(r.get("traces", ())))
            if not recorded:
                text = f"{r['name']}: no ingredients are recorded, so {term} is unknown."
            elif term in recorded or mentions(term, r["ingredients"]):
                text = f"{r['name']}: {term} appears in the recorded ingredients or allergens."
            elif term in traces:
                text = f"{r['name']}: {term} is listed as a possible trace."
            else:
                text = f"{r['name']}: {term} is not in the recorded text. That does not prove absence."
            return reply(text + " Check the package.", [r], keep=True)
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
                for a in ([] if index.store else index.rows)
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
            if index.store:
                options = index.store.alternatives(r, goal, filters)
            options.sort(key=lambda a: (sign * a[goal], a["id"]))
            msg = f"{r['name']} has {amount(r, goal)} {NUTRIENTS[goal][0].lower()} per {r['basis']}. "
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
        portion = None
        if match:
            factor, unit = UNITS[match[2]]
            portion = (float(match[1].replace(",", ".")) * factor, unit)
        elif re.search(r"\bserving\b", s):
            size = SERVING.search(r.get("serving") or "")
            if not size:
                return reply("No serving size is recorded. Ask with a weight, such as 30 g.", [r], keep=True)
            portion = (float(size[1].replace(",", ".")), size[2].lower())
        answer = profile(r, portion)
        asked = next((k for k, words in ASKED.items() if re.search(rf"\b(?:{words})\b", s)), None)
        if asked and not answer.startswith("Use a positive"):
            scale = Decimal(str(portion[0])) / 100 if portion else 1
            answer = f"{NUTRIENTS[asked][0]}: {amount(r, asked, scale)}. {answer}"
        return reply(answer, [r], keep=True)
    q = re.sub(r"^(?:show me|find me|find|search for)\s+", "", q, flags=re.IGNORECASE)
    rows = index.search(q, mode, filters)
    answer = reply(
        ("Top candidate · " + profile(rows[0]))
        if rows
        else "No match. Try a brand, product name or barcode.",
        rows,
        mode,
    )
    if claim and rows:
        answer["note"] = "These match by name only. Free-from claims are not verified. Check the package."
    return answer
