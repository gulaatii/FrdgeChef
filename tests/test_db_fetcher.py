import json
import sqlite3

import pytest

import db_fetcher


def _recipe(rid, name, ingredients, equipment=(), tags=()):
    return {
        "id": rid, "name": name, "category": "", "cuisine": "",
        "ingredients": json.dumps(ingredients), "equipment": json.dumps(list(equipment)),
        "diet_tags": json.dumps(list(tags)),
        "calories": 0, "protein_g": 0, "fat_g": 0, "carbs_g": 0,
        "instructions": "", "thumbnail": "", "source": "test",
        "_ing_list": ingredients,
    }


@pytest.fixture
def conn():
    c = sqlite3.connect(":memory:")
    db_fetcher._create_schema(c)
    db_fetcher._insert_batch(c, [
        _recipe("1", "Fried Egg", ["egg"]),
        _recipe("2", "Egg and Bacon", ["egg", "bacon"]),
        _recipe("3", "Baked Egg", ["egg"], equipment=["oven"], tags=["vegetarian"]),
    ])
    yield c
    c.close()


def test_match_from_db_returns_only_full_matches_sorted(conn):
    result = db_fetcher.match_from_db(conn, ["egg"], [], [])
    assert [r["name"] for r in result] == ["Baked Egg", "Fried Egg"]


def test_match_from_db_respects_filters_and_equipment(conn):
    veg = db_fetcher.match_from_db(conn, ["egg"], [], ["Vegetarian"])
    assert [r["name"] for r in veg] == ["Baked Egg"]
    no_oven = db_fetcher.match_from_db(conn, ["egg"], ["blender"], [])
    assert [r["name"] for r in no_oven] == ["Fried Egg"]


def test_match_from_db_no_ingredients(conn):
    assert db_fetcher.match_from_db(conn, [], [], []) == []


def test_parse_list_handles_r_vectors_and_json():
    assert db_fetcher._parse_list('c("a", "b")') == ["a", "b"]
    assert db_fetcher._parse_list('["a", "b"]') == ["a", "b"]
