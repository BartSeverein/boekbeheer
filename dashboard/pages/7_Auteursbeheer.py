"""
pages/7_Auteursbeheer.py — Korte tekst per auteur voor de auteurspagina's van de webshop.

Een auteur krijgt in de webshop een eigen pagina zodra er minstens 3 boeken van hem of haar te koop staan, en houdt die zolang er nog 2 staan (bij 1 boek verdwijnt de pagina). Hier kun je per
auteur een paar zinnen over de schrijver invullen; die komen op de pagina vóór een zin als "Er zijn 3 boeken van … in mijn webshop."
De tekst gaat mee met de eerstvolgende volledige webshop-run en wordt daar ook in het Engels, Duits en Frans gezet.
De teksten blijven bewaard, ook als een auteur door verkoop op 1 boek komt en zijn pagina tijdelijk verdwijnt; bij 2 boeken is de pagina er weer.
"""

from pathlib import Path

import pandas as pd
import streamlit as st

from common import render_logo, require_login, get_webshop_authors, get_author_texts, save_author_text, get_author_display_names

st.set_page_config(page_title="Auteursbeheer", page_icon="✍️", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
require_login()
st.title("✍️ Auteursbeheer")
st.caption(
    "Schrijf een paar zinnen over een auteur. Die komen op de auteurspagina in de webshop, vóór een zin als "
    "\"Er zijn 3 boeken van … in mijn webshop.\" Schrijf in het Nederlands; de webshop vertaalt de tekst zelf. "
    "Een auteur zonder tekst ziet er hetzelfde uit als nu. Wijzigingen staan na de eerstvolgende volledige webshop-run online."
)

texts = get_author_texts()
if texts is None:
    st.error("De tabel voor auteursteksten bestaat nog niet. Voer auteursteksten.sql uit in Supabase.")
    st.stop()

try:
    authors = get_webshop_authors()
except Exception as exc:
    st.error(f"De lijst met auteurs kon niet worden opgebouwd: {exc}")
    st.stop()

with_text = {a["slug"] for a in authors if (texts.get(a["slug"], {}).get("text") or "").strip()}
st.markdown(
    f"**{len(authors)}** auteurs hebben nu een pagina (3 of meer boeken, of 2 als er al een pagina was), waarvan **{len(with_text)}** met een tekst "
    f"en **{len(authors) - len(with_text)}** zonder."
)

import csv
import io

_buf = io.StringIO()
_w = csv.writer(_buf, delimiter=";")
_w.writerow(["slug", "naam", "aantal_boeken", "voorbeeldtitels"])
for a in authors:
    if a["slug"] not in with_text:
        _w.writerow([a["slug"], a["name"], a["count"], " | ".join(t for t in a.get("titles", []) if t)])
# Bewaarde teksten van auteurs die nu geen pagina hebben
current_slugs = {a["slug"] for a in authors}
parked = {s: v for s, v in texts.items() if s not in current_slugs and (v.get("text") or "").strip()}
# De bewaarde naam kan uit de tijd van de kale sleutel zijn ("walsch nd"): toon liever de nette naam uit de boeken.
_names = get_author_display_names() if parked else {}
for _s, _v in parked.items():
    _v["name"] = _names.get(_s) or _v.get("name") or _s

_buf2 = io.StringIO()
_w2 = csv.writer(_buf2, delimiter=";")
_w2.writerow(["slug", "naam", "tekst"])
for _s, _v in sorted(parked.items(), key=lambda kv: (kv[1]["name"] or kv[0]).lower()):
    _w2.writerow([_s, _v["name"] or _s, _v["text"]])

_l, _b1, _b2, _ = st.columns([0.7, 1.4, 1.4, 2], vertical_alignment="center")
_l.markdown("**Downloads:**")
_b1.download_button("⬇️ Lijst auteurpagina's zonder tekst", _buf.getvalue().encode("utf-8-sig"),
                    file_name="auteurs_zonder_tekst.csv", mime="text/csv")
_b2.download_button("⬇️ Lijst teksten zonder auteurspagina", _buf2.getvalue().encode("utf-8-sig"),
                    file_name="teksten_zonder_auteurspagina.csv", mime="text/csv")

only_missing = st.checkbox("Alleen auteurs zonder tekst tonen", value=True)
search = st.text_input("Zoek een auteur", placeholder="bijvoorbeeld Manara").strip().lower()
shown = [
    a for a in authors
    if (not only_missing or a["slug"] not in with_text) and (not search or search in a["name"].lower())
]

if not shown:
    st.info("Geen auteurs gevonden met deze keuze.")
else:
    def _label(a):
        mark = "✔ " if a["slug"] in with_text else ""
        return f"{mark}{a['name']} ({a['count']} boeken)"

    choice = st.selectbox("Auteur", shown, format_func=_label, key="author_choice")
    slug, name = choice["slug"], choice["name"]
    current = texts.get(slug, {}).get("text", "")
    new_text = st.text_area(
        f"Tekst over {name}",
        value=current,
        height=160,
        key=f"author_text_{slug}",
        help="Twee of drie zinnen is genoeg. Regeleindes worden spaties: het blijft één alinea.",
    )
    st.caption(f"Staat op: /auteur/{slug}/")
    if new_text.strip():
        st.markdown(f"**Zo komt het op de pagina:** {' '.join(new_text.split())} (Daarna volgt een zin over het aantal boeken van {name}.)")
    if st.button("Opslaan", type="primary", key=f"author_save_{slug}"):
        save_author_text(slug, name, new_text)
        st.success("Opgeslagen. Staat online na de eerstvolgende volledige webshop-run.")
        st.rerun()

if parked:
    st.divider()
    st.subheader("Bewaarde teksten zonder pagina")
    st.markdown(
        (f"Van deze **{len(parked)}** auteurs staan" if len(parked) != 1 else "Van deze **1** auteur staan")
        + " nu minder dan 2 boeken in de webshop, dus er is geen pagina. De tekst blijft bewaard en komt "
        "terug zodra er weer 2 boeken te koop staan."
    )
    _flash = st.session_state.pop("parked_saved", None)
    if _flash:
        st.success(_flash)
    _parked_search = st.text_input("Zoek in deze auteurs", placeholder="bijvoorbeeld Manara", key="parked_search").strip().lower()
    _parked_shown = {
        s: v for s, v in parked.items()
        if not _parked_search or _parked_search in (v["name"] or s).lower()
    }
    if _parked_search:
        st.caption(f"{len(_parked_shown)} van de {len(parked)} auteurs getoond. Sla wijzigingen op voor je een andere zoekterm intikt, anders gaan ze verloren.")
    _df = pd.DataFrame(
        [{"slug": s, "Auteur": v["name"] or s, "Tekst": v["text"]} for s, v in sorted(_parked_shown.items(), key=lambda kv: (kv[1]["name"] or kv[0]).lower())],
        columns=["slug", "Auteur", "Tekst"],
    ).set_index("slug")
    st.caption("Klik op een tekst om hem aan te passen. Maak de tekst leeg om hem te wissen.")
    if _df.empty:
        st.info("Geen auteurs gevonden met deze zoekterm.")
    _edited = st.data_editor(
        _df, hide_index=True, width="stretch", key=f"parked_editor_{_parked_search}", disabled=["Auteur"],
        column_config={"Auteur": st.column_config.TextColumn(width="small"), "Tekst": st.column_config.TextColumn(width="large")},
    )
    if st.button("Wijzigingen opslaan", type="primary", key="parked_save"):
        _n = 0
        for _slug, _row in _edited.iterrows():
            _new = " ".join(str(_row["Tekst"] or "").split())
            if _new != " ".join(str(_df.loc[_slug, "Tekst"]).split()):
                save_author_text(_slug, parked[_slug]["name"], _new)
                _n += 1
        if _n:
            st.session_state["parked_saved"] = f"{_n} tekst(en) opgeslagen."
            st.rerun()
        else:
            st.info("Er is niets gewijzigd.")
