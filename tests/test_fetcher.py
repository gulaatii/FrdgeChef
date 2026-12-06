from fetcher import _infer_dietary_tags, _infer_equipment, _parse_ingredients


def test_parse_ingredients_joins_measure_and_name():
    meal = {"strIngredient1": "Egg", "strMeasure1": "2", "strIngredient2": "Salt",
            "strMeasure2": " ", "strIngredient3": ""}
    assert _parse_ingredients(meal) == ["2 Egg", "Salt"]


def test_infer_equipment_collapses_hob_aliases():
    assert _infer_equipment("Heat oil in a skillet, then bake in the oven.") == [
        "oven", "stovetop",
    ]


def test_infer_dietary_tags():
    assert "vegetarian" in _infer_dietary_tags(["egg", "rice"], "Misc")
    assert "high protein" in _infer_dietary_tags(["chicken breast"], "Chicken")
    assert "gluten-free" not in _infer_dietary_tags(["flour"], "Dessert")
