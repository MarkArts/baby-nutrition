"""Reference values (EFSA), milk estimates and comparison logic.

Reference values are EFSA Dietary Reference Values (PRI where set, otherwise AI),
taken from the EFSA NDA Panel opinions (2013-2017) and the EFSA DRV summary report.
They are population reference values for healthy children, not personal targets.
"""
from datetime import date

# Nutrient metadata: key -> (label, unit, kind)
# kind: "target" = aim to reach; "limit" = keep below; "range" = energy-percentage range
NUTRIENTS = {
    "energy_kcal": ("Energy", "kcal", "target"),
    "protein_g": ("Protein", "g", "target"),
    "fat_g": ("Fat", "g", "range"),
    "carbs_g": ("Carbohydrates", "g", "range"),
    "fibre_g": ("Fibre", "g", "target"),
    "iron_mg": ("Iron", "mg", "target"),
    "calcium_mg": ("Calcium", "mg", "target"),
    "zinc_mg": ("Zinc", "mg", "target"),
    "vit_a_ug": ("Vitamin A", "µg", "target"),
    "vit_c_mg": ("Vitamin C", "mg", "target"),
    "vit_d_ug": ("Vitamin D", "µg", "target"),
    "iodine_ug": ("Iodine", "µg", "target"),
    "folate_ug": ("Folate", "µg", "target"),
    "vit_b12_ug": ("Vitamin B12", "µg", "target"),
    "magnesium_mg": ("Magnesium", "mg", "target"),
    "potassium_mg": ("Potassium", "mg", "target"),
    "dha_mg": ("Omega-3 (DHA)", "mg", "target"),
    "sodium_mg": ("Salt (sodium)", "mg", "limit"),
}
NUTRIENT_KEYS = list(NUTRIENTS)
MACROS = ["energy_kcal", "protein_g", "fat_g", "carbs_g", "fibre_g"]

MIN_AGE_MONTHS = 4
MAX_AGE_MONTHS = 71  # up to (and including) 5 years


def age_in_months(birth: date, on: date) -> int:
    months = (on.year - birth.year) * 12 + (on.month - birth.month)
    if on.day < birth.day:
        months -= 1
    return months


def age_label(months: int) -> str:
    if months < 24:
        return f"{months} months"
    years, rest = divmod(months, 12)
    return f"{years} years" + (f" {rest} months" if rest else "")


def band(months: int) -> str:
    if months < 6:
        return "first_tastes"   # 4-5 months: milk covers needs, solids are for learning
    if months < 12:
        return "infant"         # EFSA 7-11 months
    if months < 48:
        return "toddler"        # EFSA 1-3 years
    return "child"              # EFSA 4-6 years


BAND_LABELS = {
    "first_tastes": "First tastes (4–5 months)",
    "infant": "Infant (6–11 months)",
    "toddler": "Toddler (1–3 years)",
    "child": "Young child (4–5 years)",
}


def energy_kcal(months: int) -> int:
    """EFSA average requirement for energy, mean of boys and girls, moderate activity."""
    table = [(6, 590), (9, 650), (12, 720), (24, 950), (36, 1100), (48, 1200), (60, 1270)]
    value = table[0][1]
    for m, kcal in table:
        if months >= m:
            value = kcal
    return value


_BAND_VALUES = {
    # key: (infant 7-11 mo, toddler 1-3 y, child 4-6 y)
    "protein_g": (11, 11.5, 16),
    "fibre_g": (None, 10, 14),
    "iron_mg": (11, 7, 7),
    "calcium_mg": (280, 450, 800),
    "zinc_mg": (2.9, 4.3, 5.5),
    "vit_a_ug": (250, 250, 300),
    "vit_c_mg": (20, 20, 30),
    "vit_d_ug": (10, 15, 15),
    "iodine_ug": (70, 90, 90),
    "folate_ug": (80, 120, 140),
    "vit_b12_ug": (1.5, 1.5, 1.5),
    "magnesium_mg": (80, 170, 230),
    "potassium_mg": (750, 800, 1100),
    "sodium_mg": (200, 1100, 1300),  # EFSA safe & adequate intake; used as "keep below"
}
_BAND_INDEX = {"infant": 0, "toddler": 1, "child": 2}

# Fat and carbohydrate as % of energy (EFSA reference intake ranges)
_ENERGY_SHARES = {
    "infant": {"fat_g": (40, 40), "carbs_g": (None, None)},
    "toddler": {"fat_g": (35, 40), "carbs_g": (45, 60)},
    "child": {"fat_g": (20, 35), "carbs_g": (45, 60)},
}


def references(months: int) -> dict | None:
    """Daily reference values for this age, or None for the first-tastes band."""
    b = band(months)
    if b == "first_tastes":
        return None
    idx = _BAND_INDEX[b]
    kcal = energy_kcal(months)
    refs = {"energy_kcal": {"target": kcal}}
    for key, values in _BAND_VALUES.items():
        v = values[idx]
        if v is None:
            continue
        refs[key] = {"limit": v} if key == "sodium_mg" else {"target": v}
    refs["dha_mg"] = {"target": 100 if months < 24 else 250}  # 2y+: EPA+DHA
    for key, (lo, hi) in _ENERGY_SHARES[b].items():
        if lo is None:
            continue
        per_g = 9 if key == "fat_g" else 4
        refs[key] = {
            "low": round(kcal * lo / 100 / per_g, 1),
            "high": round(kcal * hi / 100 / per_g, 1),
            "pct": (lo, hi),
        }
    return refs


# --- Milk -------------------------------------------------------------------
# Approximate composition per 100 ml. Breast milk varies a lot between mothers
# and over the day; formula values are typical for EU follow-on formula.
MILK_PER_100ML = {
    "breast": {
        "energy_kcal": 67, "protein_g": 1.0, "fat_g": 3.9, "carbs_g": 7.0, "fibre_g": 0,
        "iron_mg": 0.04, "calcium_mg": 30, "zinc_mg": 0.15, "vit_a_ug": 50, "vit_c_mg": 4,
        "vit_d_ug": 0.05, "iodine_ug": 10, "folate_ug": 8, "vit_b12_ug": 0.05,
        "magnesium_mg": 3, "potassium_mg": 50, "dha_mg": 9, "sodium_mg": 15,
    },
    "formula": {
        "energy_kcal": 66, "protein_g": 1.5, "fat_g": 3.3, "carbs_g": 8.0, "fibre_g": 0,
        "iron_mg": 1.0, "calcium_mg": 70, "zinc_mg": 0.6, "vit_a_ug": 60, "vit_c_mg": 10,
        "vit_d_ug": 1.7, "iodine_ug": 15, "folate_ug": 12, "vit_b12_ug": 0.15,
        "magnesium_mg": 6, "potassium_mg": 70, "dha_mg": 14, "sodium_mg": 25,
    },
    "cow": {
        "energy_kcal": 63, "protein_g": 3.3, "fat_g": 3.5, "carbs_g": 4.6, "fibre_g": 0,
        "iron_mg": 0.03, "calcium_mg": 120, "zinc_mg": 0.4, "vit_a_ug": 35, "vit_c_mg": 1,
        "vit_d_ug": 0.05, "iodine_ug": 15, "folate_ug": 5, "vit_b12_ug": 0.4,
        "magnesium_mg": 11, "potassium_mg": 150, "dha_mg": 0, "sodium_mg": 40,
    },
}
MILK_LABELS = {"breast": "Breast milk", "formula": "Formula / growing-up milk", "cow": "Cow's milk"}


def breastmilk_ml(level: str, months: int) -> int:
    """Rough daily breast-milk volume from how much the child breastfeeds."""
    if level not in ("some", "mostly"):
        return 0
    if months < 9:
        full = 700
    elif months < 12:
        full = 600
    elif months < 24:
        full = 400
    else:
        full = 300
    return full if level == "mostly" else full // 2


def milk_volumes(milk: dict, months: int) -> dict:
    return {
        "breast": breastmilk_ml(milk.get("breast", "none"), months),
        "formula": max(0, int(milk.get("formula_ml") or 0)),
        "cow": max(0, int(milk.get("cow_ml") or 0)),
    }


def milk_nutrients(volumes: dict) -> dict:
    total = {k: 0.0 for k in NUTRIENT_KEYS}
    for kind, ml in volumes.items():
        for k, per100 in MILK_PER_100ML[kind].items():
            total[k] += per100 * ml / 100
    return total


# --- Comparison ---------------------------------------------------------------

def sum_foods(foods: list[dict]) -> dict:
    total = {k: 0.0 for k in NUTRIENT_KEYS}
    for food in foods:
        for k in NUTRIENT_KEYS:
            try:
                total[k] += float((food.get("nutrients") or {}).get(k) or 0)
            except (TypeError, ValueError):
                pass
    return total


def compare(totals: dict, refs: dict) -> list[dict]:
    """One row per nutrient with status: low | almost | good | high."""
    rows = []
    for key in NUTRIENT_KEYS:
        if key not in refs:
            continue
        label, unit, kind = NUTRIENTS[key]
        ref = refs[key]
        value = totals.get(key, 0.0)
        row = {"key": key, "label": label, "unit": unit, "value": round(value, 1)}
        if "limit" in ref:
            row.update(ref=ref["limit"], ref_text=f"below {fmt(ref['limit'])} {unit}",
                       pct=pct(value, ref["limit"]))
            row["status"] = "high" if value > ref["limit"] else "good"
        elif "low" in ref:
            span = fmt(ref['low']) if ref['low'] == ref['high'] else f"{fmt(ref['low'])}–{fmt(ref['high'])}"
            row.update(ref=ref["high"], ref_text=f"{span} {unit}",
                       pct=pct(value, ref["low"]))
            if value < ref["low"] * 0.67:
                row["status"] = "low"
            elif value < ref["low"]:
                row["status"] = "almost"
            elif value > ref["high"] * 1.25:
                row["status"] = "high"
            else:
                row["status"] = "good"
        else:
            target = ref["target"]
            row.update(ref=target, ref_text=f"{fmt(target)} {unit}", pct=pct(value, target))
            if key == "energy_kcal" and value > target * 1.3:
                row["status"] = "high"
            elif value >= target:
                row["status"] = "good"
            elif value >= target * 0.67:
                row["status"] = "almost"
            else:
                row["status"] = "low"
        rows.append(row)
    return rows


def pct(value: float, ref: float) -> int:
    return int(round(100 * value / ref)) if ref else 0


def fmt(v: float) -> str:
    if v >= 100:
        return f"{v:.0f}"
    if v >= 10:
        return f"{v:.0f}" if float(v).is_integer() else f"{v:.1f}"
    return f"{v:.1f}".rstrip("0").rstrip(".") if v else "0"
