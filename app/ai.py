"""Calls to Claude: recognise food in photos, then write advice for tomorrow."""
import base64
import json
import os

import anthropic

from .nutrition import NUTRIENT_KEYS, NUTRIENTS

OPENROUTER_KEY = os.environ.get("OPENROUTER_API_KEY")
# Through OpenRouter, Claude models have OpenRouter's own names (e.g. anthropic/claude-sonnet-5).
MODEL = os.environ.get("ANTHROPIC_MODEL") or (
    "anthropic/claude-sonnet-5" if OPENROUTER_KEY else "claude-sonnet-5-5")

_nutrient_props = {
    k: {"type": "number", "description": f"{NUTRIENTS[k][0]} in {NUTRIENTS[k][1]} for the portion eaten"}
    for k in NUTRIENT_KEYS
}

FOOD_TOOL = {
    "name": "report_foods",
    "description": "Report every food and drink visible in the photos with portion and nutrient estimates.",
    "input_schema": {
        "type": "object",
        "properties": {
            "foods": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "name": {"type": "string", "description": "Plain name, e.g. 'mashed sweet potato'"},
                        "portion_g": {"type": "number", "description": "Estimated grams (or ml) actually eaten"},
                        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
                        "nutrients": {"type": "object", "properties": _nutrient_props,
                                      "required": NUTRIENT_KEYS},
                    },
                    "required": ["name", "portion_g", "confidence", "nutrients"],
                },
            },
            "safety_flags": {
                "type": "array",
                "description": "Foods or textures that are unsafe or not recommended for this age "
                               "(e.g. honey under 12 months, whole nuts or whole grapes as choking "
                               "risks, added salt, raw or undercooked egg/meat, unpasteurised "
                               "cheese, rice drinks, sugary drinks). Empty if none.",
                "items": {"type": "string"},
            },
            "photo_notes": {
                "type": "string",
                "description": "Short note on anything that made estimating hard (blurry photo, "
                               "unclear portion, food partly hidden). Empty if none.",
            },
        },
        "required": ["foods", "safety_flags", "photo_notes"],
    },
}

ADVICE_TOOL = {
    "name": "report_advice",
    "description": "Give the parent a short summary and practical suggestions for tomorrow.",
    "input_schema": {
        "type": "object",
        "properties": {
            "summary": {"type": "string", "description": "2-3 warm, plain sentences on how the day looks."},
            "suggestions": {
                "type": "array",
                "maxItems": 4,
                "items": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Short, e.g. 'Add an iron-rich food'"},
                        "why": {"type": "string", "description": "One sentence on why."},
                        "ideas": {"type": "array", "items": {"type": "string"},
                                  "description": "2-4 concrete, age-appropriate food ideas with texture/serving tips."},
                    },
                    "required": ["title", "why", "ideas"],
                },
            },
        },
        "required": ["summary", "suggestions"],
    },
}

SYSTEM = (
    "You are a careful paediatric nutrition assistant helping parents in Europe understand "
    "what their baby or young child ate. You estimate from photos, so be realistic about "
    "portion sizes for small children (child portions are small: a toddler plate is often "
    "100-250 g in total). Use standard food composition data (e.g. NEVO, CIQUAL, USDA). "
    "Estimate only what was likely eaten; if the parent notes leftovers, subtract them. "
    "Never diagnose, never recommend supplement doses or medicines; for supplements or any "
    "health concern, refer to the child's doctor or child health clinic. Respect allergies "
    "and diets the parent mentions."
)


def _client() -> anthropic.Anthropic:
    if OPENROUTER_KEY:
        # OpenRouter speaks the Anthropic Messages API at this address.
        return anthropic.Anthropic(base_url="https://openrouter.ai/api", auth_token=OPENROUTER_KEY,
                                   api_key=None, timeout=120)
    key = os.environ.get("ANTHROPIC_API_KEY")
    if not key:
        raise RuntimeError("No AI key is set (OPENROUTER_API_KEY or ANTHROPIC_API_KEY), "
                           "so photos can't be analysed yet.")
    return anthropic.Anthropic(api_key=key, timeout=120)


def _tool_input(message, name: str) -> dict:
    for block in message.content:
        if block.type == "tool_use" and block.name == name:
            return block.input
    raise RuntimeError("The AI did not return a result. Please try again.")


def recognise_foods(photos: list[tuple[bytes, str]], age_text: str, child_notes: str,
                    parent_note: str) -> dict:
    content = []
    for i, (data, ctype) in enumerate(photos, 1):
        content.append({"type": "text", "text": f"Photo {i}:"})
        content.append({"type": "image", "source": {
            "type": "base64", "media_type": ctype, "data": base64.b64encode(data).decode()}})
    content.append({"type": "text", "text": (
        f"These photos show what a child aged {age_text} ate during one day. "
        f"About the child: {child_notes or 'nothing noted'}. "
        f"Parent's note for today: {parent_note or 'none'}.\n"
        "Do not include breast milk, formula or plain cow's milk drinks: the parent enters those "
        "separately. Do include milk used in food (porridge, yoghurt, cheese). "
        "If the same food appears in several photos, count it once unless it is clearly a "
        "separate serving. Report with the report_foods tool."
    )})
    msg = _client().messages.create(
        model=MODEL, max_tokens=4000, system=SYSTEM,
        tools=[FOOD_TOOL], tool_choice={"type": "tool", "name": "report_foods"},
        messages=[{"role": "user", "content": content}],
    )
    return _tool_input(msg, "report_foods")


def write_advice(age_text: str, band_label: str, child_notes: str, foods: list[dict],
                 rows: list[dict], milk_text: str, safety_flags: list[str]) -> dict:
    table = [
        {"nutrient": r["label"], "estimated": f"{r['value']} {r['unit']}",
         "reference": r["ref_text"], "status": r["status"]}
        for r in rows
    ]
    prompt = (
        f"Child: {age_text} ({band_label}). About the child: {child_notes or 'nothing noted'}.\n"
        f"Milk today: {milk_text}.\n"
        f"Foods eaten (estimated from photos): {json.dumps([f['name'] for f in foods])}.\n"
        f"Estimated intake vs EFSA reference values (status low/almost/good/high):\n"
        f"{json.dumps(table, ensure_ascii=False)}\n"
        f"Safety flags: {json.dumps(safety_flags)}\n\n"
        "Write a summary and up to 4 suggestions for TOMORROW, focusing on the most important "
        "gaps first (iron, vitamin D, iodine, DHA and energy matter most at this age). Remember "
        "these are estimates from photos for a single day: intake naturally varies day to day, "
        "so keep the tone calm and never alarming. Suggest real foods with age-appropriate "
        "textures and portions. Vitamin D is very hard to get from food alone: if it is low, "
        "mention that many European health services advise a daily vitamin D supplement for "
        "young children and that the parent can check with their child health clinic. "
        "If salt is high, suggest how to cut it. Use the report_advice tool."
    )
    msg = _client().messages.create(
        model=MODEL, max_tokens=2000, system=SYSTEM,
        tools=[ADVICE_TOOL], tool_choice={"type": "tool", "name": "report_advice"},
        messages=[{"role": "user", "content": prompt}],
    )
    return _tool_input(msg, "report_advice")


def first_tastes_advice(age_text: str, child_notes: str, foods: list[dict],
                        safety_flags: list[str]) -> dict:
    prompt = (
        f"Child: {age_text}, just starting solid foods. About the child: {child_notes or 'nothing noted'}.\n"
        f"Foods offered today: {json.dumps([f['name'] for f in foods])}.\n"
        f"Safety flags: {json.dumps(safety_flags)}\n\n"
        "At this age breast milk or formula still provides practically all nutrition, so do not "
        "judge nutrient amounts. Instead give a warm summary and up to 3 suggestions about "
        "introducing foods: variety of vegetables (bitter greens too), iron-rich first foods, "
        "smooth textures, introducing common allergens one at a time as advised by their "
        "child health clinic, and responsive feeding. Use the report_advice tool."
    )
    msg = _client().messages.create(
        model=MODEL, max_tokens=1500, system=SYSTEM,
        tools=[ADVICE_TOOL], tool_choice={"type": "tool", "name": "report_advice"},
        messages=[{"role": "user", "content": prompt}],
    )
    return _tool_input(msg, "report_advice")
