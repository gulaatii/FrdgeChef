"""
app.py — FridgeChef Streamlit UI.
"""
import streamlit as st

from fetcher import fetch_all_meals, load_cache, save_cache
from matcher import filter_and_match
import db_fetcher

# ── Page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="FridgeChef",
    page_icon="🍳",
    layout="wide",
)

# ── Session-state defaults ────────────────────────────────────────────────────
_DEFAULTS = {
    "ingredients": [],
    "equipment":   [],
    "meals":       None,
    "updated_at":  None,
    "db_conn":     None,
    "db_stats":    None,
}
for key, val in _DEFAULTS.items():
    if key not in st.session_state:
        st.session_state[key] = val

# Load MealDB cache once on first run
if st.session_state.meals is None:
    meals, updated_at = load_cache()
    st.session_state.meals      = meals
    st.session_state.updated_at = updated_at

# Open SQLite connection once per session if DB is ready
if st.session_state.db_conn is None and db_fetcher.is_ready():
    st.session_state.db_conn  = db_fetcher.open_db()
    st.session_state.db_stats = db_fetcher.get_stats()

# ── Sidebar ───────────────────────────────────────────────────────────────────
with st.sidebar:
    st.title("🍳 FridgeChef")
    st.caption("Find meals from what you have.")
    st.divider()

    # Dietary filters
    st.subheader("Dietary Filters")
    active_filters: list[str] = st.multiselect(
        "filters",
        ["Vegetarian", "Vegan", "High protein", "Gluten-free"],
        label_visibility="collapsed",
    )
    st.divider()

    # Equipment input
    st.subheader("Kitchen Equipment")

    def _add_equipment() -> None:
        val = st.session_state.get("_eq_input", "").strip()
        if val and val.lower() not in {e.lower() for e in st.session_state.equipment}:
            st.session_state.equipment.append(val)
        st.session_state["_eq_input"] = ""

    st.text_input(
        "equipment input",
        key="_eq_input",
        placeholder="e.g. oven, stovetop, blender",
        on_change=_add_equipment,
        label_visibility="collapsed",
    )
    st.button("Add equipment", on_click=_add_equipment, use_container_width=True)

    for eq_item in list(st.session_state.equipment):
        c1, c2 = st.columns([5, 1])
        c1.markdown(f"• **{eq_item}**")
        if c2.button("×", key=f"rm_eq_{eq_item}", help=f"Remove {eq_item}"):
            st.session_state.equipment.remove(eq_item)
            st.rerun()

    st.divider()

    # ── MealDB section ────────────────────────────────────────────────────────
    st.subheader("MealDB (curated)")
    if st.session_state.updated_at:
        ts = st.session_state.updated_at[:19].replace("T", " ")
        st.caption(f"**{len(st.session_state.meals):,}** recipes  |  updated {ts}")
    else:
        st.caption("No MealDB data yet.")

    if st.button("🔄 Refresh MealDB", use_container_width=True):
        _ph = st.empty()
        _bar = _ph.progress(0.0, text="Starting…")

        def _on_mdb_progress(pct: float, msg: str) -> None:
            _bar.progress(min(pct, 1.0), text=msg)

        with st.spinner("Fetching from MealDB…"):
            try:
                meals = fetch_all_meals(_on_mdb_progress)
                updated_at = save_cache(meals)
                st.session_state.meals      = meals
                st.session_state.updated_at = updated_at
                _ph.empty()
                st.success(f"Fetched {len(meals):,} recipes!")
            except Exception as exc:
                _ph.empty()
                st.error(f"Fetch failed: {exc}")

    st.divider()

    # ── Extended DB section ───────────────────────────────────────────────────
    st.subheader("Extended DB (AllRecipes + RecipeNLG)")

    stats = st.session_state.db_stats
    if stats and stats["total"] > 0:
        st.caption(f"**{stats['total']:,}** recipes indexed")
        by_src = stats.get("by_source", {})
        for src, cnt in sorted(by_src.items(), key=lambda x: -x[1]):
            src_label = {"allrecipes": "AllRecipes", "recipenlg": "RecipeNLG", "mealdb": "MealDB"}.get(src, src)
            st.caption(f"  • {src_label}: {cnt:,}")
        if stats.get("updated_at"):
            st.caption(f"Last indexed: {stats['updated_at'][:19].replace('T', ' ')}")
    else:
        st.caption("Not downloaded yet.")
        st.info(
            "Download from HuggingFace to unlock more recipes:\n\n"
            "• **AllRecipes (32K)** — 61 MB, full nutrition data, ~1 min\n"
            "• **RecipeNLG (2.2M+)** — 2.2 GB, ingredients + instructions, 20–60 min"
        )

    src_choice = st.multiselect(
        "Sources to download",
        ["AllRecipes (32K, full nutrition)", "RecipeNLG (2.2M+, no nutrition)"],
        default=["AllRecipes (32K, full nutrition)"],
        label_visibility="visible",
    )
    sources_map = {
        "AllRecipes (32K, full nutrition)": "allrecipes",
        "RecipeNLG (2.2M+, no nutrition)":  "recipenlg",
    }
    selected_sources = [sources_map[s] for s in src_choice if s in sources_map]

    if st.button("⬇️ Download & index recipes", use_container_width=True,
                 disabled=not selected_sources):
        _ph2 = st.empty()
        _bar2 = _ph2.progress(0.0, text="Initialising…")

        def _on_db_progress(pct: float, msg: str) -> None:
            _bar2.progress(min(pct, 1.0), text=msg)

        with st.spinner("Downloading and indexing (this may take a while)…"):
            try:
                total = db_fetcher.download_and_index(
                    sources=selected_sources,
                    progress_cb=_on_db_progress,
                )
                _ph2.empty()
                # Refresh connection + stats
                if st.session_state.db_conn:
                    st.session_state.db_conn.close()
                st.session_state.db_conn  = db_fetcher.open_db()
                st.session_state.db_stats = db_fetcher.get_stats()
                st.success(f"Indexed {total:,} recipes!")
            except Exception as exc:
                _ph2.empty()
                st.error(f"Download failed: {exc}")

# ── Main area ─────────────────────────────────────────────────────────────────
st.title("What's in your fridge?")

# Ingredient input
def _add_ingredient() -> None:
    val = st.session_state.get("_ing_input", "").strip()
    if val and val.lower() not in {i.lower() for i in st.session_state.ingredients}:
        st.session_state.ingredients.append(val)
    st.session_state["_ing_input"] = ""

col_in, col_btn = st.columns([5, 1])
with col_in:
    st.text_input(
        "ingredient input",
        key="_ing_input",
        placeholder="Type an ingredient and press Enter or click Add…",
        on_change=_add_ingredient,
        label_visibility="collapsed",
    )
with col_btn:
    st.button("Add", key="_btn_ing", on_click=_add_ingredient, use_container_width=True)

# Ingredient tags — rows of 6
def _render_ingredient_tags() -> None:
    items = list(st.session_state.ingredients)
    if not items:
        return
    for row_start in range(0, len(items), 6):
        row_items = items[row_start: row_start + 6]
        cols = st.columns(len(row_items))
        for col, ing in zip(cols, row_items):
            with col:
                if st.button(f"{ing}  ×", key=f"rm_ing_{ing}", use_container_width=True):
                    st.session_state.ingredients.remove(ing)
                    st.rerun()

_render_ingredient_tags()
st.divider()

# ── Results ───────────────────────────────────────────────────────────────────
no_mealdb = not st.session_state.meals
no_db     = st.session_state.db_conn is None

if no_mealdb and no_db:
    st.warning(
        "No recipe data loaded.  \n"
        "Click **🔄 Refresh MealDB** in the sidebar to fetch the curated set, "
        "or **⬇️ Download & index recipes** for the full million+ dataset."
    )
elif not st.session_state.ingredients:
    st.info("Add at least one ingredient above to see meal suggestions.")
else:
    ings   = st.session_state.ingredients
    equip  = st.session_state.equipment
    fltrs  = active_filters

    # MealDB results (fast, in-memory)
    mdb_results: list[dict] = []
    if st.session_state.meals:
        mdb_results = filter_and_match(st.session_state.meals, ings, equip, fltrs)

    # Extended DB results (SQLite)
    db_results: list[dict] = []
    if st.session_state.db_conn:
        try:
            db_results = db_fetcher.match_from_db(
                st.session_state.db_conn, ings, equip, fltrs, limit=60
            )
        except Exception as e:
            st.warning(f"Extended DB query failed: {e}")

    # Merge: MealDB first (better quality / has images), then DB results
    # Deduplicate by lowercased name
    seen_names: set[str] = set()
    merged: list[dict] = []
    for r in mdb_results + db_results:
        key = r["name"].lower().strip()
        if key not in seen_names:
            seen_names.add(key)
            merged.append(r)

    # Re-sort after merge
    merged.sort(
        key=lambda r: (0 if r["match_type"] == "full" else 1, len(r["missing_ingredients"]))
    )

    if not merged:
        st.info(
            "No recipes matched.  \n"
            "Try adding more ingredients, relaxing filters, or checking the equipment list."
        )
    else:
        full_count    = sum(1 for r in merged if r["match_type"] == "full")
        partial_count = len(merged) - full_count

        # Source breakdown
        src_counts: dict[str, int] = {}
        for r in merged:
            s = r.get("source", "unknown")
            src_counts[s] = src_counts.get(s, 0) + 1
        _SRC_LABELS = {"mealdb": "MealDB", "allrecipes": "AllRecipes", "recipenlg": "RecipeNLG"}
        src_str = "  |  ".join(
            f"{_SRC_LABELS.get(s, s)}: {c}" for s, c in src_counts.items()
        )

        st.subheader(
            f"🍽️ {len(merged):,} match{'es' if len(merged) != 1 else ''}  "
            f"— {full_count} full, {partial_count} partial"
        )
        if src_str:
            st.caption(f"Sources: {src_str}")

        # ── Recipe cards ──────────────────────────────────────────────────────
        SOURCE_BADGE = {
            "mealdb":      "🟢 MealDB",
            "allrecipes":  "🔵 AllRecipes",
            "recipenlg":   "🟡 RecipeNLG",
        }

        for recipe in merged:
            is_full  = recipe["match_type"] == "full"
            badge    = "✅ Full match" if is_full else "⚠️ Partial match"
            src_tag  = SOURCE_BADGE.get(recipe.get("source", ""), "")
            expander_label = (
                f"{badge}  —  **{recipe['name']}**  "
                f"| {recipe.get('cuisine', '')}  | {recipe.get('category', '')}  {src_tag}"
            )

            with st.expander(expander_label, expanded=is_full and len(merged) <= 3):
                img_col, info_col = st.columns([1, 2], gap="large")

                with img_col:
                    thumb = recipe.get("thumbnail_url", "")
                    if thumb:
                        st.image(thumb, use_container_width=True)
                    else:
                        st.markdown("_(no image)_")

                with info_col:
                    st.markdown(
                        f"**Cuisine:** {recipe.get('cuisine', '—')}  "
                        f"&nbsp;|&nbsp; **Category:** {recipe.get('category', '—')}"
                    )

                    tags = recipe.get("dietary_tags", [])
                    if tags:
                        st.markdown(" ".join(f"`{t}`" for t in tags))

                    if recipe["missing_ingredients"]:
                        st.warning(
                            "**Missing ingredients:**  \n"
                            + ",  ".join(recipe["missing_ingredients"])
                        )

                    cal = recipe.get("calories") or 0
                    if cal > 0:
                        st.markdown("**Nutrition (per serving)**")
                        m1, m2, m3, m4 = st.columns(4)
                        m1.metric("Calories", f"{cal:.0f} kcal")
                        m2.metric("Protein",  f"{recipe.get('protein_g', 0):.1f} g")
                        m3.metric("Fat",      f"{recipe.get('fat_g', 0):.1f} g")
                        m4.metric("Carbs",    f"{recipe.get('carbs_g', 0):.1f} g")
                    else:
                        st.caption("_Nutrition data not available for this recipe._")

                st.divider()

                st.markdown("**Instructions**")
                instructions = recipe.get("instructions", "").strip()
                if instructions:
                    st.markdown(instructions)
                else:
                    st.caption("No instructions available.")
