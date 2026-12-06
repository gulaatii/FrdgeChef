"""
fetcher.py — MealDB API fetching and local cache management.
"""
import json
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

import requests

CACHE_FILE = Path(__file__).parent / "meals.json"
MEALDB = "https://www.themealdb.com/api/json/v1/1"

# ── Nutrition estimates by category (per serving) ─────────────────────────────
_NUTRITION: dict[str, dict] = {
    "Beef":          {"calories": 520, "protein_g": 38, "fat_g": 28, "carbs_g": 22},
    "Chicken":       {"calories": 420, "protein_g": 42, "fat_g": 16, "carbs_g": 18},
    "Lamb":          {"calories": 480, "protein_g": 35, "fat_g": 26, "carbs_g": 20},
    "Pork":          {"calories": 460, "protein_g": 36, "fat_g": 24, "carbs_g": 18},
    "Seafood":       {"calories": 320, "protein_g": 38, "fat_g": 10, "carbs_g": 16},
    "Pasta":         {"calories": 480, "protein_g": 18, "fat_g": 14, "carbs_g": 68},
    "Vegetarian":    {"calories": 350, "protein_g": 14, "fat_g": 12, "carbs_g": 48},
    "Vegan":         {"calories": 310, "protein_g": 12, "fat_g": 10, "carbs_g": 44},
    "Dessert":       {"calories": 420, "protein_g":  6, "fat_g": 18, "carbs_g": 60},
    "Breakfast":     {"calories": 380, "protein_g": 16, "fat_g": 18, "carbs_g": 36},
    "Side":          {"calories": 220, "protein_g":  6, "fat_g":  8, "carbs_g": 32},
    "Starter":       {"calories": 180, "protein_g":  8, "fat_g":  7, "carbs_g": 20},
    "Goat":          {"calories": 440, "protein_g": 34, "fat_g": 20, "carbs_g": 18},
    "Miscellaneous": {"calories": 400, "protein_g": 18, "fat_g": 16, "carbs_g": 40},
}
_DEFAULT_NUTRITION = {"calories": 400, "protein_g": 20, "fat_g": 15, "carbs_g": 35}

# ── Equipment keyword detection ───────────────────────────────────────────────
_EQUIPMENT_KEYWORDS = [
    "oven", "microwave", "stovetop", "stove", "air fryer", "blender",
    "food processor", "grill", "slow cooker", "instant pot",
    "pressure cooker", "steamer", "toaster", "wok",
    # generic hob-top items → map to stovetop in matcher
    "frying pan", "skillet", "saucepan", "pan", "pot",
]

# ── Dietary-tag detection ─────────────────────────────────────────────────────
_MEATS = {
    "chicken", "beef", "pork", "lamb", "fish", "salmon", "tuna", "shrimp",
    "prawn", "turkey", "duck", "veal", "bacon", "ham", "sausage", "mince",
    "steak", "ribs", "meatball", "anchov", "cod", "tilapia",
    # additional fish / seafood varieties
    "mackerel", "haddock", "halibut", "trout", "sea bass", "sea bream",
    "sardine", "herring", "snapper", "catfish", "crab", "lobster",
    "scallop", "mussel", "clam", "oyster", "squid", "octopus",
    # other meats
    "venison", "bison", "rabbit", "quail", "pheasant", "chorizo",
    "pepperoni", "salami", "prosciutto", "pancetta",
}
_ANIMAL = _MEATS | {
    "egg", "milk", "cream", "butter", "cheese", "yogurt", "honey",
    "gelatin", "lard", "ghee", "whey", "casein",
}
_GLUTEN = {
    "flour", "bread", "pasta", "wheat", "barley", "rye", "semolina",
    "breadcrumb", "soy sauce", "noodle", "couscous",
}


def _parse_ingredients(meal: dict) -> list[str]:
    items = []
    for i in range(1, 21):
        ing = (meal.get(f"strIngredient{i}") or "").strip()
        msr = (meal.get(f"strMeasure{i}") or "").strip()
        if ing:
            items.append(f"{msr} {ing}".strip() if msr else ing)
    return items


def _infer_equipment(instructions: str) -> list[str]:
    text = instructions.lower()
    found: set[str] = set()
    for kw in _EQUIPMENT_KEYWORDS:
        if kw in text:
            found.add(kw)
    # Collapse hob-top aliases → "stovetop"
    hob_aliases = {"stove", "frying pan", "skillet", "pan", "saucepan", "pot", "wok"}
    if found & hob_aliases:
        found -= hob_aliases
        found.add("stovetop")
    return sorted(found)


def _infer_dietary_tags(ingredients: list[str], category: str) -> list[str]:
    text = " ".join(ingredients).lower()
    tags: list[str] = []

    has_meat   = any(m in text for m in _MEATS)
    has_animal = any(a in text for a in _ANIMAL)
    has_gluten = any(g in text for g in _GLUTEN)

    cat = category.lower()
    if cat == "vegetarian" or not has_meat:
        tags.append("vegetarian")
    if cat == "vegan" or not has_animal:
        tags.append("vegan")
    if not has_gluten:
        tags.append("gluten-free")
    if has_meat:
        tags.append("high protein")

    return tags


def _normalize(meal_detail: dict, category: str) -> dict:
    ingredients = _parse_ingredients(meal_detail)
    instructions = meal_detail.get("strInstructions", "") or ""
    nutrition = _NUTRITION.get(category, _DEFAULT_NUTRITION)
    return {
        "id":                   meal_detail.get("idMeal", ""),
        "name":                 meal_detail.get("strMeal", ""),
        "category":             category,
        "cuisine":              meal_detail.get("strArea", "Unknown"),
        "required_ingredients": ingredients,
        "required_equipment":   _infer_equipment(instructions),
        "dietary_tags":         _infer_dietary_tags(ingredients, category),
        "calories":             nutrition["calories"],
        "protein_g":            nutrition["protein_g"],
        "fat_g":                nutrition["fat_g"],
        "carbs_g":              nutrition["carbs_g"],
        "instructions":         instructions,
        "thumbnail_url":        meal_detail.get("strMealThumb", ""),
    }


# ── Public API ────────────────────────────────────────────────────────────────

def _get(
    session: requests.Session, url: str, retries: int = 5, timeout: int = 10
) -> requests.Response:
    """GET with exponential back-off on 429 / 5xx."""
    delay = 2.0
    for _attempt in range(retries):
        resp = session.get(url, timeout=timeout)
        if resp.status_code == 429 or resp.status_code >= 500:
            time.sleep(delay)
            delay *= 2
            continue
        resp.raise_for_status()
        return resp
    resp.raise_for_status()
    return resp


def fetch_all_meals(
    progress_cb: Callable[[float, str], None] | None = None
) -> list[dict]:
    """Fetch every recipe from MealDB and return normalized list."""
    session = requests.Session()

    # 1. Categories
    cats_resp = _get(session, f"{MEALDB}/categories.php")
    categories = [c["strCategory"] for c in cats_resp.json()["categories"]]

    meals: list[dict] = []
    total = len(categories)

    for idx, category in enumerate(categories):
        if progress_cb:
            progress_cb(idx / total, f"Fetching {category}…")

        list_resp = _get(session, f"{MEALDB}/filter.php?c={category}")
        stubs = list_resp.json().get("meals") or []
        time.sleep(0.5)  # pause between category list calls

        for stub in stubs:
            try:
                detail_resp = _get(session, f"{MEALDB}/lookup.php?i={stub['idMeal']}")
                details = detail_resp.json().get("meals") or []
                if details:
                    meals.append(_normalize(details[0], category))
                time.sleep(0.3)  # pause between detail calls
            except requests.RequestException:
                continue  # skip individual failures

    if progress_cb:
        progress_cb(1.0, "Done!")

    return meals


def load_cache() -> tuple[list[dict], str | None]:
    """Load meals from local cache. Returns (meals, updated_at_iso_str | None)."""
    if CACHE_FILE.exists():
        try:
            data = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
            return data.get("meals", []), data.get("updated_at")
        except (json.JSONDecodeError, KeyError):
            return [], None
    return [], None


def save_cache(meals: list[dict]) -> str:
    """Write meals to local cache, return updated_at timestamp."""
    updated_at = datetime.now().isoformat()
    CACHE_FILE.write_text(
        json.dumps({"updated_at": updated_at, "meals": meals}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return updated_at


def recompute_tags() -> tuple[list[dict], str]:
    """Re-derive dietary_tags for all cached meals using current _MEATS/_ANIMAL sets.

    Use this when the detection sets change without needing a full API re-fetch.
    Returns (updated_meals, updated_at).
    """
    meals, _ = load_cache()
    for meal in meals:
        meal["dietary_tags"] = _infer_dietary_tags(
            meal.get("required_ingredients", []), meal.get("category", "")
        )
    updated_at = save_cache(meals)
    return meals, updated_at
