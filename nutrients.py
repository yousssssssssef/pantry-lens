"""Nutrient definitions, plausibility checks and front-of-pack traffic lights."""

import re

NUTRIENTS = {
    "kcal": ("Energy", "kcal", 950),
    "fat": ("Fat", "g", 100),
    "satfat": ("Saturated fat", "g", 100),
    "carbs": ("Carbohydrate", "g", 100),
    "sugar": ("Total sugars", "g", 100),
    "fiber": ("Fiber", "g", 100),
    "protein": ("Protein", "g", 100),
    "salt": ("Salt", "g", 100),
}

# UK front-of-pack guidance (Department of Health, 2013): low up to, high above.
LIMITS = {
    "100g": {"fat": (3, 17.5), "satfat": (1.5, 5), "sugar": (5, 22.5), "salt": (0.3, 1.5)},
    "100ml": {
        "fat": (1.5, 8.75),
        "satfat": (0.75, 2.5),
        "sugar": (2.5, 11.25),
        "salt": (0.3, 0.75),
    },
}


def estimate(values):
    """Atwater energy from macronutrients (EU 1169/2011 factors), or None if incomplete."""
    fat, carbs, protein = (values.get(k) for k in ("fat", "carbs", "protein"))
    if None in (fat, carbs, protein):
        return None
    return 9 * fat + 4 * (carbs + protein) + 2 * (values.get("fiber") or 0)


def audit(values, kj=None):
    """Drop impossible values and name every inconsistency. Never invent a value."""
    out, flags = {}, []
    for key, (_, _, ceiling) in NUTRIENTS.items():
        value = values.get(key)
        if value is not None and not 0 <= value <= ceiling:
            flags.append("impossible-" + key)
            value = None
        out[key] = None if value is None else round(value, 3)
    if out["kcal"] is None and kj is not None and 0 <= kj <= 950 * 4.184:
        out["kcal"] = round(kj / 4.184, 1)
    for part, whole in (("satfat", "fat"), ("sugar", "carbs")):
        if None not in (out[part], out[whole]) and out[part] > out[whole] + 0.5:
            flags.append(f"{part}-above-{whole}")
    if sum(out[k] or 0 for k in ("fat", "carbs", "protein", "salt")) > 105:
        flags.append("mass-above-100")
    guess = estimate(out)
    if guess is not None and out["kcal"] is not None:
        # Polyols, alcohol and organic acids explain small gaps. Wide gaps are entry errors.
        if abs(guess - out["kcal"]) > max(25, 0.2 * max(guess, out["kcal"])):
            flags.append("energy-mismatch")
    elif out["kcal"] is not None:
        known = 9 * (out["fat"] or 0) + 4 * (
            (out["protein"] or 0) + (out["carbs"] or out["sugar"] or 0)
        )
        if known > out["kcal"] * 1.2 + 25:
            flags.append("energy-mismatch")
    return out, flags


def levels(row):
    """Low, medium or high per nutrient. Unknown values stay absent."""
    limits = LIMITS[row["basis"]]
    return {
        key: "low" if row[key] <= low else "high" if row[key] > high else "medium"
        for key, (low, high) in limits.items()
        if row.get(key) is not None
    }


# The 14 allergens of EU regulation 1169/2011, Annex II, in the most common label languages.
ALLERGENS = {
    "gluten": r"wheat|gluten|barley|rye|oats?|spelt|blé|froment|orge|seigle|avoine|weizen\w*"
    r"|gerste\w*|roggen\w*|hafer\w*|dinkel\w*|trigo|cebada|avena|frumento|grano|orzo|قمح|شعير|جلوتين",
    "milk": r"milk|whey|lactose|butter|cream|cheese|casein\w*|lait|lactosérum|beurre|crème|fromage"
    r"|\w*milch\w*|molke\w*|laktose|sahne|leche|suero de leche|nata|latte|siero di latte|burro"
    r"|حليب|لبن|لاكتوز",
    "eggs": r"eggs?|egg\w+|œufs?|oeufs?|\w*eigelb|"
    r"(?!\w*(?:milch|molke|soja|weizen|erbsen|lupinen|pflanzen|reis|hafer|fisch)\w*eiwei)\w*eiwei(?:ß|ss)\w*|vollei\w*|eier|huevos?|uov[oa]|بيض",
    "nuts": r"nuts?|hazelnuts?|almonds?|walnuts?|cashews?|pistachios?|pecans?|macadamias?|noisettes?"
    r"|amandes?|noix(?! de coco)|haselnüsse|haselnuss\w*|mandeln?|walnüsse|avellanas?|almendras?"
    r"|nueces|nocciol[ae]|mandorl[ae]|بندق|لوز|كاجو|فستق|جوز(?! الهند)",
    "peanuts": r"peanuts?|groundnuts?|arachides?|cacahu[eè]tes?|cacahuetes?|erdn[uü]ss\w*|فول سوداني",
    "soybeans": r"soya?|soybeans?|soja\w*|soia|صويا",
    "fish": r"fish|salmon|tuna|cod|anchov(?:y|ies)|poissons?|saumon|thon|fisch\w*|pescado|pesce|سمك|تونة",
    "crustaceans": r"crustaceans?|shrimps?|prawns?|crab|lobster|crevettes?|garnelen|gambas|جمبري|روبيان",
    "molluscs": r"molluscs?|mussels?|oysters?|squid|clams?|moules|calamars?|muscheln",
    "sesame": r"sesame|tahini|sésame|sesam\w*|sésamo|sesamo|سمسم|طحينة",
    "mustard": r"mustard|moutarde|senf\w*|mostaza|senape|خردل",
    "celery": r"celery|celeriac|céleri|sellerie\w*|apio|sedano|كرفس",
    "lupin": r"lupins?|lupine\w*|ترمس",
    "sulphites": r"sul(?:ph|f)ites?|metabisul(?:ph|f)ites?|sulfiti|sulfitos?|e22[0-8]",
}
# Words that contain an allergen name but not the allergen.
INNOCENT = re.compile(
    r"\b(?:cocoa|shea|peanut|cacao|almond|cashew|nut|body) butter\b|\b(?:coconut|almond|oat|soya?|rice)"
    r" (?:milk|cream)\b|\bcream of tartar\b|\bbeurre de cacao\b|\blait de coco\b|\bburro di cacao\b"
    r"|\bbutternut\b|\bnutmeg\b|\bwater chestnuts?\b|\bbuckwheat\b"
    r"|\b(?:gluten|milk|lactose|dairy|nut|egg|soya?)[- ]free\b",
    re.I,
)
_named = {k: re.compile(rf"(?<!\w)(?:[وبل]?ال)?(?:{v})(?!\w)", re.I) for k, v in ALLERGENS.items()}


def named_allergens(text):
    """Allergens that the ingredient text names. A miss never means the food is free of it."""
    if not text:
        return []
    # A footnote mark counts as part of a word, so "œuf¹" would hide the egg.
    text = re.sub(r"[¹²³⁰⁴-⁹]", " ", text)
    kept = INNOCENT.sub(lambda m: _keep(m[0]), text)
    return [k for k, pattern in _named.items() if pattern.search(kept)]


def mentions(term, text):
    """Whether text names the term or, for an allergen such as milk, any of its forms."""
    return bool(set(named_allergens(term)) & set(named_allergens(text)))


def _keep(phrase):
    """Keep the plant part of "almond milk", which is itself an allergen."""
    first = phrase.lower().split()[0]
    return first if first in ("almond", "cashew", "peanut", "oat", "soy", "soya", "nut") else " "
