# FridgeChef

[![CI](https://github.com/gulaatii/FrdgeChef/actions/workflows/ci.yml/badge.svg)](https://github.com/gulaatii/FrdgeChef/actions/workflows/ci.yml)

A Streamlit app that answers "what can I cook with what I have?". Enter the ingredients in
your fridge, optionally list your kitchen equipment and dietary needs, and FridgeChef shows
only the recipes you can make right now.

## Features

- **Full matches only.** A recipe is shown only when every required ingredient is covered by
  something you entered.
- **Fuzzy ingredient matching.** Handles measures and modifiers ("2 chopped onions"),
  plurals ("tomatoes" / "tomato") and generic terms ("pasta" covers spaghetti, penne, ...).
- **Equipment check.** If you list equipment, a recipe is shown only when you have all of what
  it needs. Pans, skillets and woks all count as a stovetop. If you list none, equipment is
  ignored.
- **Dietary filters.** Vegetarian, vegan, high protein and gluten-free, inferred from the
  ingredients.
- **Two recipe sources.**
  - *MealDB:* a curated set of ~600 recipes, committed as `meals.json` so the app works
    straight after cloning.
  - *Extended DB (optional):* AllRecipes (~32K, with nutrition) and RecipeNLG (2.2M+) from
    HuggingFace, indexed into a local SQLite database (`recipes.db`).

## Quick start

Requires Python 3.10 or newer.

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
streamlit run app.py
```

Add some ingredients in the main panel. The sidebar controls equipment, dietary filters and
data sources.

### Data sources

| Source | Size | How to get it |
|---|---|---|
| MealDB | ~1 MB, ~600 recipes | Bundled in `meals.json`. **Refresh MealDB** in the sidebar re-fetches it. |
| AllRecipes | ~61 MB download, ~1 min to index | **Download & index recipes** in the sidebar. |
| RecipeNLG | ~2.2 GB download, 20 to 60 min to index | Same button. Pick it in the source selector. |

The extended database is stored in `recipes.db` next to the code. It is gitignored, since it is
generated.

## How matching works

1. Each recipe ingredient (for example `"200g spaghetti"`) is reduced to its significant words.
   Measures, stop words and preparation words are dropped, and plurals are stemmed.
2. A recipe ingredient is covered by a user ingredient if one is a substring of the other,
   they share a significant word, or a synonym group links them.
3. A recipe is returned only if all its ingredients are covered, it passes the dietary
   filters, and the equipment check succeeds. Results are sorted by name.

For the SQLite source, an inverted index (`ingredient_words`) first narrows the search to the
~3,000 recipes that share the most words with your query, including synonym expansion. The
same matcher then checks those candidates.

## Project layout

```
app.py          Streamlit UI and result merging
matcher.py      Ingredient/equipment matching and filtering (pure functions)
fetcher.py      MealDB API client, nutrition/equipment/dietary inference, JSON cache
db_fetcher.py   HuggingFace download, SQLite indexing and querying
meals.json      Bundled MealDB cache
tests/          pytest suite
```

## Development

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

CI runs both on Python 3.10 and 3.12 for every push and pull request.

## Known limitations

- Nutrition for MealDB recipes is an estimate per category, not per recipe.
- Equipment and dietary tags are inferred from keywords in the ingredients and instructions,
  so they can be wrong.
- The extended database search returns at most 60 recipes per query.

## Data attribution

Recipes come from [TheMealDB](https://www.themealdb.com/) and the HuggingFace datasets
`Shengtao/recipe` (AllRecipes) and `Mahimas/recipenlg` (RecipeNLG). Check each dataset's
licence before redistributing the data.
