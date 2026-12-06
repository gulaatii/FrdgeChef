from matcher import _fuzzy_match, _has_equipment, _stem, filter_and_match


def meal(name, ingredients, equipment=(), tags=()):
    return {
        "name": name,
        "required_ingredients": list(ingredients),
        "required_equipment": list(equipment),
        "dietary_tags": list(tags),
    }


def test_stem_normalises_plurals():
    assert _stem("tomatoes") == "tomato"
    assert _stem("eggs") == "egg"
    assert _stem("gas") == "gas"  # too short to strip


def test_fuzzy_match_substring_and_plural():
    assert _fuzzy_match("chicken", "2 chicken breasts")
    assert _fuzzy_match("tomatoes", "1 tomato")
    assert not _fuzzy_match("chicken", "1 cup rice")


def test_fuzzy_match_synonyms():
    assert _fuzzy_match("pasta", "200g spaghetti")
    assert _fuzzy_match("cheese", "50g parmesan")


def test_equipment_unconstrained_when_user_lists_none():
    assert _has_equipment([], ["oven"])


def test_equipment_requires_every_item():
    assert _has_equipment(["oven", "stove"], ["oven", "stovetop"])
    assert not _has_equipment(["oven"], ["oven", "blender"])


def test_equipment_hob_aliases_resolve_to_stovetop():
    assert _has_equipment(["frying pan"], ["stovetop"])


def test_filter_returns_only_fully_covered_meals_sorted_by_name():
    meals = [
        meal("Zucchini Egg Bake", ["egg", "zucchini"]),
        meal("Fried Egg", ["egg"]),
        meal("Egg and Bacon", ["egg", "bacon"]),  # bacon missing
    ]
    result = filter_and_match(meals, ["egg", "zucchini"], [], [])
    assert [m["name"] for m in result] == ["Fried Egg", "Zucchini Egg Bake"]


def test_filter_empty_ingredients_returns_nothing():
    assert filter_and_match([meal("Fried Egg", ["egg"])], [], [], []) == []


def test_filter_skips_meals_without_ingredients():
    assert filter_and_match([meal("Air", [])], ["egg"], [], []) == []


def test_filter_dietary_tags():
    meals = [
        meal("Veg Omelette", ["egg"], tags=["vegetarian"]),
        meal("Plain Egg", ["egg"]),
    ]
    result = filter_and_match(meals, ["egg"], [], ["Vegetarian"])
    assert [m["name"] for m in result] == ["Veg Omelette"]


def test_filter_equipment_is_strict_when_user_lists_equipment():
    meals = [meal("Baked Egg", ["egg"], equipment=["oven"])]
    assert filter_and_match(meals, ["egg"], ["blender"], []) == []
    assert len(filter_and_match(meals, ["egg"], ["oven"], [])) == 1
    assert len(filter_and_match(meals, ["egg"], [], [])) == 1
