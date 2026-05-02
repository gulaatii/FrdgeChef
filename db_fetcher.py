"""
db_fetcher.py — Downloads large recipe datasets and indexes them into a local
SQLite database (recipes.db) for fast ingredient matching.

Sources (downloaded directly as CSV — no HuggingFace library required):
  • AllRecipes via HuggingFace  — 32 K recipes, full nutrition + instructions (61 MB)
  • RecipeNLG via HuggingFace   — ~1.65 M "Gathered" recipes, ingredients + instructions (2.2 GB)
"""
import ast
import io
import json
import os
import re
import sqlite3
import tempfile
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import pandas as pd
import requests

# ── Paths & URLs ──────────────────────────────────────────────────────────────
DB_PATH = Path(__file__).parent / "recipes.db"

_ALLRECIPES_URL = (
    "https://huggingface.co/datasets/Shengtao/recipe"
    "/resolve/main/recipe.csv"
)
_RECIPENLG_URL = (
    "https://huggingface.co/datasets/Mahimas/recipenlg"
    "/resolve/main/RecipeNLG.csv"
)

# ── Cuisine keywords for inference ────────────────────────────────────────────
_CUISINE_KEYWORDS = {
    "indian", "italian", "chinese", "mexican", "french", "thai", "japanese",
    "greek", "spanish", "american", "british", "middle eastern", "korean",
    "vietnamese", "turkish", "moroccan", "lebanese", "caribbean", "german",
    "brazilian", "irish", "portuguese", "swedish", "russian", "african",
    "cajun", "creole", "hawaiian", "filipino", "malaysian", "indonesian",
    "peruvian", "bangladeshi", "pakistani",
}

# ── Schema ────────────────────────────────────────────────────────────────────
_SCHEMA = """
CREATE TABLE IF NOT EXISTS recipes (
    id           TEXT PRIMARY KEY,
    name         TEXT NOT NULL,
    category     TEXT,
    cuisine      TEXT,
    ingredients  TEXT,   -- JSON array
    equipment    TEXT,   -- JSON array
    diet_tags    TEXT,   -- JSON array
    calories     REAL,
    protein_g    REAL,
    fat_g        REAL,
    carbs_g      REAL,
    instructions TEXT,
    thumbnail    TEXT,
    source       TEXT
);

CREATE TABLE IF NOT EXISTS ingredient_words (
    word       TEXT,
    recipe_id  TEXT,
    PRIMARY KEY (word, recipe_id)
);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT
);

CREATE INDEX IF NOT EXISTS idx_word       ON ingredient_words(word);
CREATE INDEX IF NOT EXISTS idx_recipe_cat ON recipes(category);
CREATE INDEX IF NOT EXISTS idx_recipe_src ON recipes(source);
"""

# ── Parsing helpers ───────────────────────────────────────────────────────────

def _parse_list(val) -> list[str]:
    """Parse a field that may be a list, JSON string, or R c() vector."""
    if isinstance(val, (list, tuple)):
        return [str(v).strip() for v in val if str(v).strip()]
    if not isinstance(val, str) or not val.strip():
        return []
    val = val.strip()
    if val.startswith("c(") and val.endswith(")"):
        try:
            return [str(s).strip() for s in ast.literal_eval("[" + val[2:-1] + "]") if str(s).strip()]
        except Exception:
            pass
    if val.startswith("["):
        try:
            return [str(s).strip() for s in json.loads(val) if str(s).strip()]
        except Exception:
            pass
    try:
        parsed = ast.literal_eval(val)
        if isinstance(parsed, (list, tuple)):
            return [str(s).strip() for s in parsed if str(s).strip()]
    except Exception:
        pass
    return [val] if val else []


def _parse_iso_duration(s) -> int:
    if not s:
        return 0
    m = re.search(r"P(?:T(?:(\d+)H)?(?:(\d+)M)?|(?:(\d+)D))", str(s))
    if m:
        return int(m.group(3) or 0) * 1440 + int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
    return 0


def _infer_cuisine(category: str, keywords: list[str]) -> str:
    text = (category + " " + " ".join(keywords)).lower()
    for kw in _CUISINE_KEYWORDS:
        if kw in text:
            return kw.title()
    return "Unknown"


def _dietary_tags(keywords: list[str], ingredients: list[str], category: str) -> list[str]:
    kw = " ".join(keywords).lower()
    tags: list[str] = []
    if "vegetarian" in kw:
        tags.append("vegetarian")
    if "vegan" in kw:
        tags.append("vegan")
    if "gluten-free" in kw or "gluten free" in kw:
        tags.append("gluten-free")
    if "high protein" in kw or "high-protein" in kw:
        tags.append("high protein")
    if not tags:
        from fetcher import _infer_dietary_tags
        tags = _infer_dietary_tags(ingredients, category)
    return tags


def _words_for_indexing(ingredients: list[str]) -> set[str]:
    """Extract raw significant words only — synonym expansion happens at query time."""
    from matcher import _significant_words
    words: set[str] = set()
    for ing in ingredients:
        words.update(_significant_words(ing.lower()))
    return words


# ── Normalisation ─────────────────────────────────────────────────────────────

def _normalise_allrecipes(row: dict, idx: int) -> Optional[dict]:
    """Normalise a row from Shengtao/recipe (AllRecipes scrape, 32K rows)."""
    from fetcher import _infer_equipment
    name = str(row.get("title") or "").strip()
    if not name:
        return None

    # Ingredients are semicolon-separated plain text
    raw_ing = str(row.get("ingredients") or "")
    ingredients = [ing.strip() for ing in raw_ing.split(";") if ing.strip()]
    if not ingredients:
        return None

    # Instructions: prefer the list form, fall back to text
    inst_list = row.get("instructions_list")
    if isinstance(inst_list, str) and inst_list.startswith("["):
        try:
            steps = ast.literal_eval(inst_list)
            instructions = "\n".join(f"{i+1}. {s}" for i, s in enumerate(steps) if str(s).strip())
        except Exception:
            instructions = str(row.get("directions") or "").strip()
    else:
        instructions = str(row.get("directions") or "").strip()

    def _f(v) -> float:
        try:
            return round(float(v), 1) if v is not None and str(v).strip() not in ("", "nan") else 0.0
        except (ValueError, TypeError):
            return 0.0

    cal  = _f(row.get("calories"))
    prot = _f(row.get("protein_g"))
    fat  = _f(row.get("fat_g"))
    carb = _f(row.get("carbohydrates_g"))

    category = str(row.get("category") or "").strip().replace("-", " ").title()
    # Infer cuisine from title + category + ingredients
    cuisine = _infer_cuisine(category, [name] + ingredients[:3])

    thumbnail = str(row.get("image") or "").strip()

    return {
        "id":           f"ar_{idx}",
        "name":         name,
        "category":     category,
        "cuisine":      cuisine,
        "ingredients":  json.dumps(ingredients),
        "equipment":    json.dumps(_infer_equipment(instructions)),
        "diet_tags":    json.dumps(_dietary_tags([], ingredients, category)),
        "calories":     cal,
        "protein_g":    prot,
        "fat_g":        fat,
        "carbs_g":      carb,
        "instructions": instructions,
        "thumbnail":    thumbnail,
        "source":       "allrecipes",
        "_ing_list":    ingredients,
    }


def _normalise_nlg(row: dict, idx: int) -> Optional[dict]:
    from fetcher import _infer_equipment, _infer_dietary_tags
    title = str(row.get("title") or "").strip()
    if not title:
        return None
    ingredients = _parse_list(row.get("ingredients"))
    if not ingredients:
        return None
    directions   = _parse_list(row.get("directions"))
    instructions = "\n".join(f"{i+1}. {s}" for i, s in enumerate(directions) if s.strip())
    return {
        "id":           f"nlg_{idx}",
        "name":         title,
        "category":     "Miscellaneous",
        "cuisine":      "Unknown",
        "ingredients":  json.dumps(ingredients),
        "equipment":    json.dumps(_infer_equipment(instructions)),
        "diet_tags":    json.dumps(_infer_dietary_tags(ingredients, "")),
        "calories":     0.0,
        "protein_g":    0.0,
        "fat_g":        0.0,
        "carbs_g":      0.0,
        "instructions": instructions,
        "thumbnail":    "",
        "source":       "recipenlg",
        "_ing_list":    ingredients,
    }


# ── Database operations ───────────────────────────────────────────────────────

def open_db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-64000")
    return conn


def _create_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(_SCHEMA)
    conn.commit()


def _insert_batch(conn: sqlite3.Connection, batch: list[dict]) -> None:
    recipe_rows = [
        (r["id"], r["name"], r["category"], r["cuisine"],
         r["ingredients"], r["equipment"], r["diet_tags"],
         r["calories"], r["protein_g"], r["fat_g"], r["carbs_g"],
         r["instructions"], r["thumbnail"], r["source"])
        for r in batch
    ]
    word_rows = [
        (word, r["id"])
        for r in batch
        for word in _words_for_indexing(r["_ing_list"])
        if word
    ]
    conn.executemany("INSERT OR IGNORE INTO recipes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", recipe_rows)
    conn.executemany("INSERT OR IGNORE INTO ingredient_words VALUES (?,?)", word_rows)
    conn.commit()


def _download_csv_pandas(url: str) -> pd.DataFrame:
    """Download a small CSV (<100 MB) fully into memory and return a DataFrame."""
    resp = requests.get(url, timeout=120)
    resp.raise_for_status()
    return pd.read_csv(io.BytesIO(resp.content), low_memory=False)


def _stream_large_csv(
    url: str,
    chunksize: int = 5_000,
    progress_cb: Optional[Callable[[int, str], None]] = None,
) -> "Generator[pd.DataFrame, None, None]":
    """
    Stream a large CSV (multiple GB) to a temp file, then yield DataFrames
    in chunks via pandas — correctly handles quoted multi-line fields.
    """
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".csv") as tmp:
            tmp_path = tmp.name
            resp = requests.get(url, stream=True, timeout=60)
            resp.raise_for_status()
            downloaded = 0
            for chunk in resp.iter_content(chunk_size=65_536):
                tmp.write(chunk)
                downloaded += len(chunk)
                if progress_cb and downloaded % (50 * 1024 * 1024) < 65_536:
                    progress_cb(downloaded, f"Downloaded {downloaded / 1024 / 1024:.0f} MB…")

        yield from pd.read_csv(tmp_path, chunksize=chunksize, low_memory=False)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)


# ── Public API ────────────────────────────────────────────────────────────────

def is_ready() -> bool:
    if not DB_PATH.exists():
        return False
    try:
        conn = open_db()
        has_table = conn.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='recipes'"
        ).fetchone()[0]
        count = conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0] if has_table else 0
        conn.close()
        return count > 0
    except Exception:
        return False


def get_stats() -> dict:
    if not is_ready():
        return {"total": 0, "by_source": {}, "updated_at": None}
    conn = open_db()
    total = conn.execute("SELECT COUNT(*) FROM recipes").fetchone()[0]
    rows  = conn.execute("SELECT source, COUNT(*) FROM recipes GROUP BY source").fetchall()
    ts    = conn.execute("SELECT value FROM meta WHERE key='updated_at'").fetchone()
    conn.close()
    return {"total": total, "by_source": {r[0]: r[1] for r in rows},
            "updated_at": ts[0] if ts else None}


def download_and_index(
    sources: list[str] = ("allrecipes", "recipenlg"),
    progress_cb: Optional[Callable[[float, str], None]] = None,
) -> int:
    """Download and index recipe datasets. Returns total recipes inserted."""
    conn = open_db()
    _create_schema(conn)
    total_inserted = 0
    BATCH = 5_000

    # ── AllRecipes (61 MB CSV — download fully, parse with pandas) ────────
    if "allrecipes" in sources:
        if progress_cb:
            progress_cb(0.01, "Downloading AllRecipes recipes (61 MB)…")
        try:
            df = _download_csv_pandas(_ALLRECIPES_URL)
            if progress_cb:
                progress_cb(0.05, f"Indexing {len(df):,} AllRecipes recipes…")
            batch: list[dict] = []
            inserted = 0
            for idx, row in df.iterrows():
                norm = _normalise_allrecipes(row.to_dict(), idx)
                if norm:
                    batch.append(norm)
                if len(batch) >= BATCH:
                    _insert_batch(conn, batch)
                    inserted += len(batch)
                    total_inserted += len(batch)
                    batch = []
                    if progress_cb:
                        pct = 0.05 + min(0.50, inserted / len(df) * 0.50)
                        progress_cb(pct, f"AllRecipes: {inserted:,} / {len(df):,}…")
            if batch:
                _insert_batch(conn, batch)
                inserted += len(batch)
                total_inserted += len(batch)
            if progress_cb:
                progress_cb(0.55, f"AllRecipes done — {inserted:,} recipes.")
        except Exception as e:
            if progress_cb:
                progress_cb(0.55, f"AllRecipes failed: {e}")

    # ── RecipeNLG (2.2 GB CSV — stream to temp file, process in chunks) ───
    if "recipenlg" in sources:
        if progress_cb:
            progress_cb(0.56, "Downloading RecipeNLG (2.2 GB) to temp file…")
        try:
            def _nlg_dl_progress(downloaded: int, msg: str) -> None:
                if progress_cb:
                    pct = 0.56 + min(0.20, downloaded / (2.2 * 1024**3) * 0.20)
                    progress_cb(pct, msg)

            batch = []
            inserted = 0
            for chunk_df in _stream_large_csv(_RECIPENLG_URL, BATCH, _nlg_dl_progress):
                for idx, row in chunk_df.iterrows():
                    if str(row.get("source") or "").strip() != "Gathered":
                        continue
                    norm = _normalise_nlg(row.to_dict(), idx)
                    if norm:
                        batch.append(norm)
                if len(batch) >= BATCH:
                    _insert_batch(conn, batch)
                    inserted += len(batch)
                    total_inserted += len(batch)
                    batch = []
                    if progress_cb:
                        pct = 0.76 + min(0.22, inserted / 1_600_000 * 0.22)
                        progress_cb(pct, f"RecipeNLG: {inserted:,} recipes…")
            if batch:
                _insert_batch(conn, batch)
                inserted += len(batch)
                total_inserted += len(batch)
            if progress_cb:
                progress_cb(0.99, f"RecipeNLG done — {inserted:,} recipes.")
        except Exception as e:
            if progress_cb:
                progress_cb(0.99, f"RecipeNLG failed: {e}")

    # ── Also import MealDB cache ───────────────────────────────────────────
    from fetcher import load_cache
    mealdb_meals, _ = load_cache()
    if mealdb_meals:
        mdb_batch = [
            {
                "id": f"mdb_{m['id']}", "name": m["name"],
                "category": m["category"], "cuisine": m["cuisine"],
                "ingredients": json.dumps(m["required_ingredients"]),
                "equipment":   json.dumps(m["required_equipment"]),
                "diet_tags":   json.dumps(m["dietary_tags"]),
                "calories": m["calories"], "protein_g": m["protein_g"],
                "fat_g": m["fat_g"], "carbs_g": m["carbs_g"],
                "instructions": m["instructions"],
                "thumbnail": m["thumbnail_url"], "source": "mealdb",
                "_ing_list": m["required_ingredients"],
            }
            for m in mealdb_meals
        ]
        _insert_batch(conn, mdb_batch)

    conn.execute("INSERT OR REPLACE INTO meta VALUES ('updated_at', ?)",
                 (datetime.now().isoformat(),))
    conn.commit()
    conn.close()

    if progress_cb:
        progress_cb(1.0, f"Done! {total_inserted:,} recipes indexed.")
    return total_inserted


# ── SQLite-backed matching ────────────────────────────────────────────────────

def match_from_db(
    conn: sqlite3.Connection,
    user_ingredients: list[str],
    user_equipment: list[str],
    active_filters: list[str],
    limit: int = 60,
) -> list[dict]:
    from matcher import (
        _significant_words, _SYNONYMS, _has_equipment,
        _check_ingredients, _FILTER_TAG_MAP,
    )

    if not user_ingredients:
        return []

    # Expand user ingredients → all query words including synonyms
    query_words: set[str] = set()
    for ing in user_ingredients:
        ing_lower = ing.lower().strip()
        raw = _significant_words(ing_lower)
        query_words.update(raw)
        query_words.add(ing_lower)
        for syn_key, syn_vals in _SYNONYMS.items():
            key_words = _significant_words(syn_key)
            if ing_lower == syn_key or raw & key_words:
                query_words.add(syn_key)
                query_words.update(_significant_words(syn_key))
                for sv in syn_vals:
                    query_words.update(_significant_words(sv))
            if ing_lower in syn_vals:
                query_words.add(syn_key)
                for sv in syn_vals:
                    query_words.update(_significant_words(sv))
    query_words = {w for w in query_words if w and len(w) > 1}

    # Find top candidates via inverted word index
    ph = ",".join("?" for _ in query_words)
    rows = conn.execute(
        f"""
        SELECT iw.recipe_id, COUNT(DISTINCT iw.word) AS hits
        FROM ingredient_words iw
        WHERE iw.word IN ({ph})
        GROUP BY iw.recipe_id
        ORDER BY hits DESC
        LIMIT 3000
        """,
        list(query_words),
    ).fetchall()

    if not rows:
        return []

    candidate_ids = [r[0] for r in rows]

    required_tags = [_FILTER_TAG_MAP[f] for f in active_filters if f in _FILTER_TAG_MAP]
    tag_sql    = "".join(" AND diet_tags LIKE ?" for _ in required_tags)
    tag_params = [f"%{t}%" for t in required_tags]

    id_ph = ",".join("?" for _ in candidate_ids)
    recipe_rows = conn.execute(
        f"""
        SELECT id, name, category, cuisine, ingredients, equipment, diet_tags,
               calories, protein_g, fat_g, carbs_g, instructions, thumbnail, source
        FROM recipes
        WHERE id IN ({id_ph}) {tag_sql}
        LIMIT 2000
        """,
        candidate_ids + tag_params,
    ).fetchall()

    results: list[dict] = []
    for row in recipe_rows:
        req_ing  = json.loads(row[4] or "[]")
        req_eq   = json.loads(row[5] or "[]")
        dtags    = json.loads(row[6] or "[]")
        if not req_ing:
            continue
        if user_equipment and not _has_equipment(user_equipment, req_eq):
            continue
        matched, missing = _check_ingredients(user_ingredients, req_ing)
        ratio = len(matched) / len(req_ing)
        if ratio < 0.25:
            continue
        results.append({
            "id": row[0], "name": row[1], "category": row[2] or "",
            "cuisine": row[3] or "",
            "required_ingredients": req_ing, "required_equipment": req_eq,
            "dietary_tags": dtags,
            "calories": row[7] or 0, "protein_g": row[8] or 0,
            "fat_g": row[9] or 0, "carbs_g": row[10] or 0,
            "instructions": row[11] or "", "thumbnail_url": row[12] or "",
            "source": row[13] or "",
            "match_type": "full" if ratio == 1.0 else "partial",
            "missing_ingredients": missing, "match_ratio": ratio,
        })

    results.sort(key=lambda r: (0 if r["match_type"] == "full" else 1,
                                 len(r["missing_ingredients"])))
    return results[:limit]
