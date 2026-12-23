"""
pages/9_Categoriebeheer.py — Koppeling tussen Boekwinkeltjes-categorieën en
ISBNdb-subjects beheren. Deze koppeling wordt gebruikt op 'Nieuw boek' om,
op basis van de subjects die ISBNdb bij een ISBN teruggeeft, automatisch een
passende Categorie 1 (en eventueel Categorie 2) voor te stellen.
"""

from pathlib import Path

import json

import pandas as pd
import psycopg2
import streamlit as st

from common import (
    render_logo,
    require_login,
    search_isbndb_subjects,
    get_category_subject_mappings,
    save_category_subject_mapping,
    get_setting,
    set_setting,
    get_db_url,
)
from categories import CATEGORY1_OPTIONS, CATEGORY2_OPTIONS, english_translation

st.set_page_config(page_title="Categoriebeheer", page_icon="🏷️", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
require_login()
st.title("🏷️ Categoriebeheer")

st.caption(
    "Dit overzicht koppelt elke Boekwinkeltjes-categorie aan een lijst ISBNdb-subjects "
    "die daarbij passen. Op 'Nieuw boek' gebruikt de app deze koppeling om, op basis van "
    "de subjects die ISBNdb bij een ingevuld ISBN teruggeeft, automatisch een passende "
    "Categorie 1 en Categorie 2 voor te stellen (een subcategorie kan ook zelf de hoofdcategorie bepalen). "
    "Alleen de kolom 'ISBNdb subjects' is hier aan te passen — de Boekwinkeltjes-kant "
    "ligt vast (de indeling van Boekwinkeltjes: 21 hoofdcategorieën met subcategorieën, zie categories.py)."
)


# ---------- Voortgang van de nieuwe indeling bij Boekwinkeltjes ----------
st.subheader("📈 Indeling door Boekwinkeltjes")
st.caption(
    "Boekwinkeltjes deelt bestaande boeken 's nachts zelf in de nieuwe categorieën in. Hier zie je hoeveel van jouw boeken al een nieuwe "
    "categorie hebben (de sync haalt dat op). De stand per dag wordt bij elke boekensync bijgewerkt."
)
try:
    _conn = psycopg2.connect(get_db_url())
    try:
        with _conn.cursor() as _cur:
            _cur.execute("SELECT COUNT(*), COUNT(*) FILTER (WHERE category1 ~ '^[0-9]+$') FROM books WHERE id > 0")
            _totaal, _nieuw = _cur.fetchone()
    finally:
        _conn.close()
    _m1, _m2, _m3 = st.columns(3)
    _m1.metric("Nieuwe indeling", f"{_nieuw:,}".replace(",", "."))
    _m2.metric("Nog oude indeling", f"{_totaal - _nieuw:,}".replace(",", "."))
    _m3.metric("Voortgang", f"{(100 * _nieuw / _totaal) if _totaal else 0:.1f}%")
    try:
        _hist = json.loads(get_setting("bw_indeling_historie", "{}") or "{}")
    except Exception:
        _hist = {}
    if len(_hist) >= 2:
        _df = pd.DataFrame({"Nieuwe indeling": {k: v["nieuw"] for k, v in sorted(_hist.items())}})
        st.line_chart(_df)
    else:
        st.caption("De grafiek verschijnt zodra er minstens twee dagen zijn bijgehouden.")
except Exception as _e:
    st.caption(f"De stand kon niet worden opgehaald: {_e}")

st.divider()


def _build_category_rows():
    rows = []
    for value, label in CATEGORY1_OPTIONS:
        rows.append({"category1": value, "category2": "", "label": label})
    for cat1_value, cat1_label in CATEGORY1_OPTIONS:
        if cat1_value not in CATEGORY2_OPTIONS:
            continue
        for value, label in CATEGORY2_OPTIONS[cat1_value]:
            if value == "":
                continue  # 'Maak uw keuze'-placeholder, niet zinvol om subjects aan te koppelen
            rows.append({"category1": cat1_value, "category2": value, "label": f"{cat1_label} > {label}"})
    return rows


# ---------- Opschonen van de subjects ----------
# Algemene woorden die in bijna elke categorie voorkomen en dus niets zeggen over één categorie.
_ALGEMEEN = {
    "fiction", "novels", "novel", "love", "crime", "mystery", "mysteries", "murder", "suspense", "general", "history", "literature",
    "science", "art", "arts", "books", "book", "non-fiction", "nonfiction", "juvenile fiction", "juvenile nonfiction", "adult", "women",
    "men", "life", "family", "stories", "story", "short stories", "children", "education", "religion", "culture", "society", "world",
    "fictie", "romans", "roman", "liefde", "misdaad", "geschiedenis", "literatuur", "wetenschap", "kunst", "boeken", "algemeen", "verhalen",
}
_MAX_LENGTE = 40


def _norm(term):
    return " ".join(str(term).strip().split())


def _opschonen(rows, subjects_by_key):
    """
    Bepaalt welke subjects blijven. Geeft (nieuw, verwijderd): nieuw = {(cat1, cat2): [termen]},
    verwijderd = lijst (label, term, reden). Regels:
      1. weg: te lang (> 40 tekens), met een puntkomma (trefwoordenlijst), korter dan 3 tekens of alleen cijfers;
      2. een term die gelijk is aan de naam van een categorie (Nederlands of Engels) blijft alleen bij die categorie;
      3. weg: algemene woorden (fiction, novels, love, crime, history ...);
      4. staat een term in één categorie of alleen binnen één hoofdcategorie: blijft bij de subcategorie (niet bij de hoofdcategorie);
         staat hij in meerdere hoofdcategorieën of in meerdere subcategorieën: weg (te onduidelijk).
    """
    info = {}
    for r in rows:
        dutch = r["label"].split(" > ")[-1].strip().lower()
        info[(r["category1"], r["category2"])] = {"label": r["label"], "names": {dutch, english_translation(dutch.capitalize()).lower(), english_translation(r["label"].split(" > ")[-1]).lower()}}
    removed = []
    cleaned = {}
    owners = {}   # term (kleine letters) -> [keys]
    for key, terms in subjects_by_key.items():
        keep = []
        for t in terms:
            t = _norm(t)
            low = t.lower()
            if not t:
                continue
            if len(t) > _MAX_LENGTE or ";" in t:
                removed.append((info.get(key, {}).get("label", str(key)), t[:60], "te lang of trefwoordenlijst"))
            elif len(t) < 3 or low.isdigit():
                removed.append((info.get(key, {}).get("label", str(key)), t, "te kort"))
            else:
                keep.append(t)
        cleaned[key] = list(dict.fromkeys(keep))   # dubbelen (ook hoofdletters) komen er niet dubbel in
        seen = set()
        uniq = []
        for t in cleaned[key]:
            if t.lower() not in seen:
                seen.add(t.lower())
                uniq.append(t)
        cleaned[key] = uniq
        for t in uniq:
            owners.setdefault(t.lower(), []).append(key)

    result = {key: [] for key in subjects_by_key}
    for key, terms in cleaned.items():
        label = info.get(key, {}).get("label", str(key))
        for t in terms:
            low = t.lower()
            keys = owners[low]
            named = [k for k in keys if low in info.get(k, {}).get("names", set())]
            if named:                                  # regel 2
                if key in named and len(named) == 1:
                    result[key].append(t)
                else:
                    removed.append((label, t, "hoort bij een categorie met deze naam"))
                continue
            if low in _ALGEMEEN:                       # regel 3
                removed.append((label, t, "te algemeen"))
                continue
            if len(keys) == 1:                         # regel 4
                result[key].append(t)
                continue
            families = {k[0] for k in keys}
            subs = [k for k in keys if k[1]]
            if len(families) == 1 and len(subs) == 1:
                if key == subs[0]:
                    result[key].append(t)
                else:
                    removed.append((label, t, "staat al bij de subcategorie"))
            else:
                removed.append((label, t, "komt in meerdere categorieën voor"))
    return result, removed


rows = _build_category_rows()
existing = {(m["boekwinkeltjes_category1"], m["boekwinkeltjes_category2"]): m["subjects"] or "" for m in get_category_subject_mappings()}

for row in rows:
    stored = existing.get((row["category1"], row["category2"]), "")
    row["subjects_display"] = " | ".join(s.strip() for s in stored.split("|") if s.strip())

st.divider()

with st.expander("⚙️ Automatisch aanvullen via ISBNdb"):
    st.warning(
        f"Dit zoekt zowel op de Nederlandse als de Engelse naam van elke rij hierboven "
        f"(ISBNdb-subjects zijn doorgaans Engelstalig) — dat zijn 2 opzoekingen per rij, "
        f"dus {len(rows) * 2} in totaal, wat een flink deel van je dagquotum kan opeisen. "
        "Bestaande, handmatig aangepaste subjects voor een rij worden overschreven."
    )
    if st.button("Start automatisch aanvullen"):
        progress = st.progress(0, text="Bezig...")
        for i, row in enumerate(rows):
            dutch_label = row["label"].split(" > ")[-1]
            english_label = english_translation(dutch_label)
            found = search_isbndb_subjects(dutch_label)
            if english_label.lower() != dutch_label.lower():
                found_en = search_isbndb_subjects(english_label)
                found = list(dict.fromkeys(found + found_en))  # samenvoegen, dubbelen eruit
            save_category_subject_mapping(row["category1"], row["category2"], "|".join(found))
            progress.progress((i + 1) / len(rows), text=f"{i + 1}/{len(rows)}: {row['label']}")
        progress.empty()
        # Direct opschonen: ISBNdb geeft ook trefwoordenlijsten en algemene woorden terug
        _raw = {(m["boekwinkeltjes_category1"], m["boekwinkeltjes_category2"]): [x for x in (m["subjects"] or "").split("|") if x.strip()]
                for m in get_category_subject_mappings()}
        _clean, _removed = _opschonen(rows, _raw)
        for key, terms in _clean.items():
            save_category_subject_mapping(key[0], key[1], "|".join(terms))
        st.success(f"Klaar, en opgeschoond ({len(_removed)} termen verwijderd). De tabel hieronder toont de nieuwe resultaten.")
        st.rerun()

with st.expander("🧹 Opschonen"):
    st.caption(
        "Haalt rommel uit de subjects: trefwoordenlijsten, te algemene woorden (fiction, love, history ...) en termen die in meer "
        "dan één categorie staan. Een term die precies de naam van een categorie is, blijft bij die categorie. "
        "Eerst zie je wat er verdwijnt; pas bij 'Opschonen toepassen' wordt het opgeslagen."
    )
    _stored = {(r["category1"], r["category2"]): [x.strip() for x in existing.get((r["category1"], r["category2"]), "").split("|") if x.strip()]
               for r in rows}
    _clean, _removed = _opschonen(rows, _stored)
    _before = sum(len(v) for v in _stored.values())
    st.write(f"Nu: **{_before}** termen. Na opschonen: **{_before - len(_removed)}**. Verwijderd: **{len(_removed)}**.")
    if _removed:
        _rdf = pd.DataFrame(_removed, columns=["Categorie", "Term", "Reden"])
        st.dataframe(_rdf, width="stretch", height=300)
        st.caption("Per reden: " + "; ".join(f"{k}: {v}" for k, v in _rdf["Reden"].value_counts().items()))
        if st.button("Opschonen toepassen"):
            for key, terms in _clean.items():
                save_category_subject_mapping(key[0], key[1], "|".join(terms))
            st.success(f"Klaar: {len(_removed)} termen verwijderd.")
            st.rerun()
    else:
        st.info("Niets op te schonen.")

st.divider()

df = pd.DataFrame(rows)[["label", "subjects_display"]].rename(
    columns={"label": "Boekwinkeltjes categorie", "subjects_display": "ISBNdb subjects"}
)

edited_df = st.data_editor(
    df,
    width="stretch",
    num_rows="fixed",
    key="category_mapping_editor",
    column_config={
        "Boekwinkeltjes categorie": st.column_config.TextColumn("Boekwinkeltjes categorie", disabled=True),
        "ISBNdb subjects": st.column_config.TextColumn(
            "ISBNdb subjects", help="Lijst van ISBNdb-subjectnamen, gescheiden door | (een term mag zelf komma's bevatten)"
        ),
    },
)

if st.button("Opslaan", type="primary"):
    for row, (_, edited_row) in zip(rows, edited_df.iterrows()):
        subjects_list = [s.strip() for s in str(edited_row["ISBNdb subjects"]).split("|") if s.strip()]
        save_category_subject_mapping(row["category1"], row["category2"], "|".join(subjects_list))
    st.success("Opgeslagen.")
    st.rerun()

st.divider()

st.subheader("Automatisch herkennen van categorieën")
st.caption(
    "Als bij het invoeren van een nieuw boek via ISBN een categorie wordt gevonden bij "
    "Bol, vergelijkt de app die met de categorieën van Boekwinkeltjes. Komt die "
    "voldoende overeen, dan wordt die categorie gebruikt."
)
current_cat_threshold = int(get_setting("category_match_threshold", "90"))
new_cat_threshold = st.slider(
    "Gevoeligheid van automatisch opzoeken van categorie",
    min_value=0,
    max_value=100,
    value=current_cat_threshold,
    help="0 = maakt niet uit (bijna alles wordt gezien als een match), 100 = moet perfect hetzelfde zijn",
)
if new_cat_threshold != current_cat_threshold:
    set_setting("category_match_threshold", new_cat_threshold)
    st.success(f"Gevoeligheid ingesteld op {new_cat_threshold}.")
