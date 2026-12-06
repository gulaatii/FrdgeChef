"""
matcher.py — Fuzzy ingredient matching, equipment matching, scoring, and filtering.
"""
import re

# ── Normalisation helpers ─────────────────────────────────────────────────────

# Equipment aliases that should all resolve to "stovetop"
_HOB_ALIASES = {"stove", "frying pan", "skillet", "pan", "saucepan", "pot", "wok"}

# Words that carry no meaning for ingredient matching
_STOP_WORDS = {
    "the", "a", "an", "of", "and", "with", "or",
    "fresh", "dried", "ground", "chopped", "sliced", "diced", "minced",
    "large", "small", "medium", "whole", "boneless", "skinless",
    "cup", "cups", "tbsp", "tsp", "oz", "g", "kg", "ml", "litre",
    "pound", "lb", "cloves", "clove", "piece", "pieces", "handful",
    "pinch", "bunch", "can", "tin", "jar",
}

# Map from UI filter label → dietary_tag stored in recipe
_FILTER_TAG_MAP = {
    "Vegetarian":  "vegetarian",
    "Vegan":       "vegan",
    "High protein": "high protein",
    "Gluten-free": "gluten-free",
}

# Generic-term → set of specific ingredient names it should match
_SYNONYMS: dict[str, set[str]] = {
    "pasta":     {"fettuccine", "spaghetti", "penne", "linguine", "rigatoni", "farfalle",
                  "tagliatelle", "macaroni", "lasagna", "noodle", "vermicelli", "orzo",
                  "rotini", "fusilli", "tortellini"},
    "cheese":    {"parmesan", "mozzarella", "cheddar", "gouda", "ricotta", "feta",
                  "gruyere", "pecorino", "brie", "camembert", "emmental", "halloumi",
                  "cream cheese", "cottage cheese"},
    "cream":     {"heavy cream", "sour cream", "single cream", "double cream",
                  "whipping cream", "crème fraîche"},
    "oil":       {"olive oil", "vegetable oil", "sunflower oil", "coconut oil",
                  "canola oil", "sesame oil", "corn oil"},
    "chicken":   {"chicken breast", "chicken thigh", "chicken leg", "chicken wing",
                  "whole chicken", "rotisserie chicken", "chicken drumstick"},
    "beef":      {"ground beef", "minced beef", "steak", "sirloin", "ribeye",
                  "brisket", "chuck", "mince"},
    "pork":      {"pork chop", "pork belly", "pork shoulder", "pork loin",
                  "pork mince", "pulled pork"},
    "fish":      {"salmon", "cod", "tilapia", "tuna", "halibut", "sea bass",
                  "trout", "haddock", "sea bream"},
    "shrimp":    {"prawns", "prawn", "tiger prawn", "king prawn"},
    "prawns":    {"shrimp", "tiger shrimp", "king shrimp"},
    "tomato":    {"cherry tomatoes", "roma tomatoes", "plum tomatoes", "beefsteak tomato",
                  "sun-dried tomatoes", "tinned tomatoes", "canned tomatoes",
                  "passata", "tomato puree", "tomato sauce"},
    "onion":     {"white onion", "red onion", "yellow onion", "spring onion",
                  "shallot", "scallion", "green onion"},
    "pepper":    {"bell pepper", "red pepper", "green pepper", "yellow pepper",
                  "chilli", "chili", "jalapeño", "capsicum"},
    "mushroom":  {"button mushroom", "portobello", "shiitake", "cremini",
                  "oyster mushroom", "chestnut mushroom"},
    "stock":     {"chicken stock", "beef stock", "vegetable stock",
                  "chicken broth", "beef broth", "fish stock"},
    "broth":     {"chicken stock", "beef stock", "vegetable stock",
                  "chicken broth", "beef broth"},
    "beans":     {"black beans", "kidney beans", "chickpeas", "lentils",
                  "cannellini beans", "white beans", "butter beans", "haricot beans"},
    "lentils":   {"red lentils", "green lentils", "brown lentils", "puy lentils",
                  "toor dal", "chana dal", "masoor dal", "moong dal", "urad dal",
                  "split lentils", "yellow lentils"},
    "dal":       {"toor dal", "chana dal", "masoor dal", "moong dal", "urad dal",
                  "red lentils", "green lentils", "yellow lentils", "lentils"},
    "chickpeas": {"chana", "chole", "garbanzo", "kabuli chana"},
    "bread":     {"sourdough", "white bread", "wholemeal bread", "baguette",
                  "ciabatta", "brioche", "pitta", "naan"},
    "flour":     {"plain flour", "all-purpose flour", "bread flour",
                  "self-raising flour", "wholemeal flour"},
    "sugar":     {"white sugar", "brown sugar", "caster sugar",
                  "granulated sugar", "icing sugar", "demerara sugar"},
    "wine":      {"white wine", "red wine", "dry sherry", "cooking wine", "rosé"},
    "vinegar":   {"red wine vinegar", "white wine vinegar",
                  "apple cider vinegar", "balsamic vinegar", "rice vinegar"},
    "herbs":     {"parsley", "cilantro", "basil", "thyme", "rosemary",
                  "oregano", "mint", "coriander", "tarragon", "chives"},
    "spices":    {"cumin", "paprika", "turmeric", "coriander", "cayenne",
                  "cinnamon", "cardamom", "garam masala", "curry powder"},
    "nuts":      {"almonds", "walnuts", "cashews", "peanuts", "pine nuts",
                  "pecans", "hazelnuts", "pistachios"},
    "rice":      {"basmati rice", "jasmine rice", "white rice", "brown rice",
                  "arborio rice", "long grain rice"},
    "potatoes":  {"sweet potato", "yukon gold", "russet potato", "new potato",
                  "red potato", "mashed potato"},
    "milk":      {"whole milk", "skim milk", "semi-skimmed milk", "oat milk",
                  "almond milk", "soy milk"},
    "butter":    {"unsalted butter", "salted butter", "clarified butter"},
    "eggs":      {"egg", "egg yolk", "egg white", "large egg", "free-range egg"},
    "egg":       {"eggs", "egg yolk", "egg white", "large egg"},
    "garlic":    {"garlic cloves", "garlic clove", "crushed garlic",
                  "minced garlic", "garlic powder"},
    "ginger":    {"fresh ginger", "ground ginger", "ginger root", "ginger paste",
                  "ginger garlic paste"},
    "coriander": {"cilantro", "fresh coriander", "ground coriander", "coriander seeds",
                  "coriander powder", "coriander leaves", "dhania"},
    "cilantro":  {"coriander", "fresh coriander", "coriander leaves", "dhania"},
    "chili":     {"chilli", "green chilli", "red chilli", "chili pepper", "chilli powder",
                  "red chili", "green chili", "dried chilli", "bird eye chilli",
                  "kashmiri chilli", "cayenne"},
    "chilli":    {"chili", "green chilli", "red chilli", "chili pepper", "chilli powder",
                  "dried chilli", "cayenne"},
    "cumin":     {"cumin seeds", "ground cumin", "jeera", "cumin powder"},
    "turmeric":  {"ground turmeric", "turmeric powder", "haldi"},
    "garam masala": {"mixed spice", "curry powder", "spice mix"},
    "curry powder": {"garam masala", "madras paste", "curry paste"},
    "yogurt":    {"greek yogurt", "plain yogurt", "natural yogurt", "curd", "dahi",
                  "sour cream"},
    "ghee":      {"clarified butter", "butter"},
    "paneer":    {"cottage cheese", "fresh cheese"},
    "mustard seeds": {"black mustard seeds", "yellow mustard seeds", "rai"},
    "cardamom":  {"green cardamom", "black cardamom", "cardamom pods", "cardamom powder",
                  "elaichi"},
    "cinnamon":  {"cinnamon stick", "cinnamon powder", "ground cinnamon", "dalchini"},
    "cloves":    {"whole cloves", "ground cloves", "laung"},
    "bay leaf":  {"bay leaves", "tej patta", "dried bay leaf"},
    "fenugreek": {"methi", "fenugreek leaves", "fenugreek seeds", "kasuri methi"},
    "lemon":     {"lemon juice", "lemon zest", "lemon wedge"},
    "lime":      {"lime juice", "lime zest", "lime wedge"},
    "soy sauce": {"dark soy sauce", "light soy sauce", "tamari"},
}


def _normalise_equipment(raw: str) -> str:
    low = raw.lower().strip()
    return "stovetop" if low in _HOB_ALIASES else low


def _significant_words(text: str) -> set[str]:
    """Return meaningful words from an ingredient string."""
    tokens = re.split(r"[\W_]+", text.lower())
    return {t for t in tokens if t and t not in _STOP_WORDS and len(t) > 2}


# ── Core matching logic ───────────────────────────────────────────────────────

def _stem(word: str) -> str:
    """Simple suffix stripping to normalise plurals/common suffixes."""
    for suffix in ("oes", "es", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) > 2:
            return word[: -len(suffix)]
    return word


def _fuzzy_match(user_ingredient: str, recipe_ingredient: str) -> bool:
    """True when user_ingredient plausibly covers recipe_ingredient."""
    u = user_ingredient.lower().strip()
    r = recipe_ingredient.lower().strip()

    # Fast substring check
    if u in r or r in u:
        return True

    # Word-overlap check (ignores measures / modifiers), with stem normalisation
    u_words = {_stem(w) for w in _significant_words(u)}
    r_words = {_stem(w) for w in _significant_words(r)}
    if u_words and r_words and u_words & r_words:
        return True

    # Synonym expansion: does the user's generic term cover this recipe ingredient?
    for syn_key, syn_values in _SYNONYMS.items():
        # e.g. user typed "pasta" → check if recipe ingredient contains a pasta type
        if u == syn_key or u in _significant_words(syn_key):
            if any(sv in r for sv in syn_values):
                return True
        # e.g. user typed "fettuccine" → check if "pasta" is the synonym key
        if u in syn_values and (syn_key in r or syn_key in r_words):
            return True

    return False


def _check_ingredients(
    user_ingredients: list[str], recipe_ingredients: list[str]
) -> tuple[list[str], list[str]]:
    """Return (matched_recipe_items, missing_recipe_items)."""
    matched, missing = [], []
    for req in recipe_ingredients:
        if any(_fuzzy_match(u, req) for u in user_ingredients):
            matched.append(req)
        else:
            missing.append(req)
    return matched, missing


def _has_equipment(user_equipment: list[str], required_equipment: list[str]) -> bool:
    """Strict equipment check.

    If the user has listed equipment, every required item must be present.
    If the user listed nothing, equipment is unconstrained (no restriction).
    """
    if not required_equipment or not user_equipment:
        return True
    user_norm = {_normalise_equipment(e) for e in user_equipment}
    return all(_normalise_equipment(req) in user_norm for req in required_equipment)


# ── Public API ────────────────────────────────────────────────────────────────

def filter_and_match(
    meals: list[dict],
    user_ingredients: list[str],
    user_equipment: list[str],
    active_filters: list[str],
) -> list[dict]:
    """
    Score every meal against the user's inputs.

    Returns a sorted list of matching recipes (dicts with extra keys):
        match_type          "full" | "partial"
        missing_ingredients list[str]
        match_ratio         float 0–1
    Full matches come first; partials sorted by fewest missing ingredients.
    """
    if not user_ingredients:
        return []

    required_tags = [_FILTER_TAG_MAP[f] for f in active_filters if f in _FILTER_TAG_MAP]
    results: list[dict] = []

    for meal in meals:
        # ── Dietary filter ────────────────────────────────────────────────────
        if required_tags:
            meal_tags = {t.lower() for t in meal.get("dietary_tags", [])}
            if not all(tag in meal_tags for tag in required_tags):
                continue

        # ── Equipment check (strict) ──────────────────────────────────────────
        req_equip = meal.get("required_equipment", [])
        if req_equip and not _has_equipment(user_equipment, req_equip):
            continue

        # ── Ingredient scoring ────────────────────────────────────────────────
        req_ing = meal.get("required_ingredients", [])
        if not req_ing:
            continue

        matched, _ = _check_ingredients(user_ingredients, req_ing)
        ratio = len(matched) / len(req_ing)

        if ratio < 1.0:
            continue

        results.append({
            **meal,
            "match_type":          "full",
            "missing_ingredients": [],
            "match_ratio":         1.0,
        })

    results.sort(key=lambda r: r.get("name", ""))
    return results
