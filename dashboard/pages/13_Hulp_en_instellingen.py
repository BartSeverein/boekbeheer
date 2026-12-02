"""
pages/13_Hulp_en_instellingen.py — Architectuurschema, handleiding-download,
supportgegevens en overige instellingen.
"""

import datetime as dt
import json
import re
from pathlib import Path

import pandas as pd
import streamlit as st
from i18n import t, tdf, is_english

from dropbox_files import fetch_help_file
from common import (
    _get_secret,
    active_daily_codes,
    AMSTERDAM_TZ,
    delete_placeholder_uploads,
    list_placeholder_images,
    raw_boekwinkeltjes_market_response,
    add_placeholder_image,
    delete_placeholder_image,
    find_placeholder_uploads,
    get_all_images,
    GITHUB_TOKEN_NEVER,
    get_github_token_expiry,
    github_token_banner,
    render_logo,
    require_login,
    get_setting,
    set_github_token_expiry,
    set_setting,
    get_heavy_shipping_cost,
    get_packaging_weights,
    get_shipping_costs,
)

st.set_page_config(page_title="Hulp en instellingen", page_icon="ℹ️", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
require_login()
st.title(t('ℹ️ Hulp en instellingen'))

# ---------- Info & help ----------

@st.cache_data(ttl=600, show_spinner=False)
def _help_file(filename):
    """Een bestand uit de Dropbox-map 'handleiding' (alleen opgehaald voor ingelogde gebruikers). (bytes, fout)."""
    return fetch_help_file(
        filename,
        _get_secret("DROPBOX_APP_KEY"),
        _get_secret("DROPBOX_APP_SECRET"),
        _get_secret("DROPBOX_REFRESH_TOKEN"),
    )


st.subheader(t('Architectuur'))
if is_english():   # Engelse variant, zo niet aanwezig dan de Nederlandse
    architecture_bytes, architecture_error = _help_file("Architecture.png")
    if not architecture_bytes:
        architecture_bytes, architecture_error = _help_file("Architectuur.png")
else:
    architecture_bytes, architecture_error = _help_file("Architectuur.png")
if architecture_bytes:
    st.image(architecture_bytes, width="stretch")
else:
    st.info(t('Het architectuurschema kon niet worden getoond: {0}', architecture_error))

st.divider()

manual_bytes, manual_error = _help_file("boekbeheer.pdf")
manual_en_bytes, manual_en_error = _help_file("boekbeheer_en.pdf")
_m1, _m2, _ = st.columns([1, 1, 2])
if manual_bytes:
    _m1.download_button(
        t('Download Nederlandse handleiding (PDF, {0} Kb)', round(len(manual_bytes) / 1024)),
        data=manual_bytes,
        file_name="boekbeheer.pdf",
        mime="application/pdf",
    )
else:
    st.info(t('De handleiding kon niet worden opgehaald: {0}', manual_error))
if manual_en_bytes:
    _m2.download_button(
        t('Download Engelse handleiding (PDF, {0} Kb)', round(len(manual_en_bytes) / 1024)),
        data=manual_en_bytes,
        file_name="boekbeheer_en.pdf",
        mime="application/pdf",
    )
else:
    st.info(t('De Engelse handleiding kon niet worden opgehaald: {0}', manual_en_error))

st.markdown(
    t('**Support:** Bart, +31 (0)6 20539792 of [klik hier voor Whatsapp](https://wa.me/31620539792) (in het Nederlands of Engels)')
)

st.divider()
st.markdown(t('Het Boek- en kaartbeheersysteem is © 2026, Severein Services'))

# ---------- Verzendkosten Boekwinkeltjes ----------

st.divider()
st.header(t('Verzendkosten Boekwinkeltjes'))
st.caption(
    t('De verzendkosten die je klanten betalen. Bij een nieuw boek stelt de app het hoogste van de twee bedragen voor; je kunt dat bij het boek zelf aanpassen. Past de vervoerder zijn prijzen aan, dan kun je dat hier doen. De nieuwe bedragen gelden voor boeken die je vanaf nu invoert; boeken die al zijn opgeslagen houden hun eigen verzendkosten.')
)

current_briefpost, current_pakketpost = get_shipping_costs()
current_zwaar = get_heavy_shipping_cost() or 0.0
shipping_col1, shipping_col2, shipping_col3 = st.columns(3)
with shipping_col1:
    shipping_briefpost = st.number_input(
        t('✉️ Briefpost (€)'), min_value=0.0, value=current_briefpost, step=0.05, format="%.2f",
        key="shipping_briefpost",
    )
with shipping_col2:
    shipping_pakketpost = st.number_input(
        t('📦 Pakketpost (€)'), min_value=0.0, value=current_pakketpost, step=0.05, format="%.2f",
        key="shipping_pakketpost",
    )
with shipping_col3:
    shipping_zwaar = st.number_input(
        t('🏋️ Zwaar pakket, 2 kg of meer (€)'), min_value=0.0, value=current_zwaar, step=0.05, format="%.2f",
        key="shipping_zwaar", help=t('Leeg laten (0) als je geen aparte klasse voor zware pakketten gebruikt.'),
    )

if st.button(t('Opslaan'), type="primary", key="save_shipping_costs"):
    if shipping_briefpost <= 0 or shipping_pakketpost <= 0:
        st.error(t('Niet opgeslagen — vul bij allebei een bedrag in dat groter is dan 0.'))
    else:
        set_setting("bw_shipping_briefpost", f"{shipping_briefpost:.2f}")
        set_setting("bw_shipping_pakketpost", f"{shipping_pakketpost:.2f}")
        set_setting("bw_shipping_zwaar", f"{shipping_zwaar:.2f}" if shipping_zwaar > 0 else "")
        get_heavy_shipping_cost.clear()
        get_shipping_costs.clear()  # zodat de andere pagina's meteen met de nieuwe bedragen werken
        st.success(t('Opgeslagen.'))
        if shipping_zwaar > 0 and shipping_zwaar <= shipping_pakketpost:
            st.warning(t('Let op: het bedrag voor een zwaar pakket moet hoger zijn dan dat voor pakketpost, anders kan de app ze niet uit elkaar houden.'))
        if shipping_briefpost > shipping_pakketpost:
            st.warning(t('Let op: briefpost is nu duurder dan pakketpost. Klopt dat? Zo niet, dan staan ze mogelijk verwisseld.'))

st.subheader(t('Gewicht van de verpakking'))
st.caption(t('Het gewicht van een boek is zonder verpakking. Dit komt erbij om de verzendklasse te bepalen: boek + envelop voor een brievenbuspakje (max 1 kg), boek + doos of envelop voor een pakje (vanaf 2 kg is het een zwaar pakket).'))
_pm, _pp = get_packaging_weights()
pack_col1, pack_col2 = st.columns(2)
with pack_col1:
    pack_mail = st.number_input(t('✉️ Envelop brievenbuspakje (g)'), min_value=0, max_value=1000, value=_pm, step=5, key="weight_pack_mail_g")
with pack_col2:
    pack_parcel = st.number_input(t('📦 Doos of envelop pakje (g)'), min_value=0, max_value=1000, value=_pp, step=5, key="weight_pack_parcel_g")
if st.button(t('Opslaan'), key="save_pack_weights"):
    set_setting("weight_pack_mail_g", str(int(pack_mail)))
    set_setting("weight_pack_parcel_g", str(int(pack_parcel)))
    if hasattr(get_packaging_weights, "clear"):
        get_packaging_weights.clear()
    st.success(t('Opgeslagen.'))


# ---------- Dagcode voor klanten ----------

DAILY_SETTING = "webshop_daily_code"

st.divider()
st.header(t('Dagcode voor klanten'))
st.caption(
    t('Elke dag verzint het systeem één code van vier tekens (zonder I, O, 1 en 0). Klanten die die dag een bestelling betalen krijgen die code in de bevestigingsmail, met een percentage korting op hun volgende boeken. Elke code is een maand geldig. Je kunt de code van vandaag hier opzoeken om hem zelf aan een klant te geven, bijvoorbeeld via Boekwinkeltjes. De codes zijn voor de webshop-server altijd direct geldig.')
)

try:
    _daily_cfg = json.loads(get_setting(DAILY_SETTING, "{}") or "{}")
    if not isinstance(_daily_cfg, dict):
        _daily_cfg = {}
except ValueError:
    _daily_cfg = {}
_daily_active_now = bool(_daily_cfg.get("active", True))
try:
    _daily_pct_now = max(1, min(100, int(round(float(_daily_cfg.get("percent", 15))))))
except (TypeError, ValueError):
    _daily_pct_now = 15

_daily_left, _daily_right = st.columns(2)
daily_active = _daily_left.checkbox(t('Dagcode in de bevestigingsmail zetten'), value=_daily_active_now, key="daily_active")
daily_pct = _daily_right.number_input(t('Percentage korting'), min_value=1, max_value=100, value=_daily_pct_now, step=1, key="daily_pct")
if st.button(t('Dagcode-instelling opslaan'), type="primary", key="save_daily_code"):
    set_setting(DAILY_SETTING, json.dumps({"active": bool(daily_active), "percent": int(daily_pct)}))
    if daily_active:
        st.success(t('Opgeslagen. De mails en de webshop gebruiken dit na de eerstvolgende catalogus-update (binnen een half uur). Let op: het percentage geldt voor alle codes die nog geldig zijn.'))
    else:
        st.success(t('Opgeslagen. De mails van de webshop gebruiken de dagcode niet meer vanaf de volgende catalogus-update (binnen een half uur). Oude dagcodes blijven nog geldig.'))

_data_key = (_get_secret("WEBSHOP_DATA_KEY") or "").strip()
if not _data_key:
    st.info(t('Om de codes hier te kunnen tonen is de sleutel nodig: zet in de secrets van Streamlit WEBSHOP_DATA_KEY (dezelfde waarde als het geheim WEBSHOP_DATA_KEY in GitHub).'))
else:
    _codes = active_daily_codes(_data_key)
    _today, _today_code, _today_until = _codes[0]
    st.markdown(t('**Code van vandaag ({0}):**', _today.strftime('%d-%m-%Y')))
    st.code(_today_code, language=None)
    st.caption(t('Geldig tot en met {0}. Een klant die vandaag betaalt, krijgt deze code in de mail.', _today_until.strftime('%d-%m-%Y')))
    with st.expander(t('Alle codes die nu nog geldig zijn')):
        st.dataframe(
            tdf(pd.DataFrame([{"Uitgegeven op": d.strftime("%d-%m-%Y"), "Code": c, "Geldig tot en met": u.strftime("%d-%m-%Y")} for d, c, u in _codes])),
            hide_index=True, width="stretch",
        )


# ---------- Kortingscodes webshop ----------

if not is_english():   # Engelse gebruikers zien de kortingscodes van de webshop niet

    DISCOUNT_SETTING = "webshop_discount_codes"
    DISCOUNT_KINDS = {"Percentage korting": "percent", "Gratis verzending": "shipping"}

    st.divider()
    st.header(t('Kortingscodes webshop'))
    st.caption(
        t('Codes die klanten bij het afrekenen op severein.nl kunnen invullen. Er zijn twee soorten: een percentage korting op de boekenprijs, of geen verzendkosten. Een code mag je uitzetten (vinkje) of laten verlopen met een einddatum (die dag geldt hij nog). Een wijziging staat in de webshop zodra de catalogus de eerstvolgende keer wordt bijgewerkt (binnen een half uur); de server controleert elke code bij het afrekenen opnieuw.')
    )


    def _load_discount_rows():
        try:
            raw = json.loads(get_setting(DISCOUNT_SETTING, "[]") or "[]")
        except ValueError:
            raw = []
        rows = []
        for it in raw if isinstance(raw, list) else []:
            if not isinstance(it, dict):
                continue
            until = None
            try:
                if it.get("until"):
                    until = pd.to_datetime(it["until"]).date()
            except Exception:
                until = None
            rows.append({
                "Code": it.get("code", ""),
                "Omschrijving": it.get("description", ""),
                "Soort": "Gratis verzending" if it.get("type") == "shipping" else "Percentage korting",
                "Percentage": None if it.get("type") == "shipping" else it.get("percent"),
                "Tot en met": until,
                "Actief": bool(it.get("active", True)),
            })
        return pd.DataFrame(rows, columns=["Code", "Omschrijving", "Soort", "Percentage", "Tot en met", "Actief"])


    discount_df = st.data_editor(
        _load_discount_rows(), num_rows="dynamic", hide_index=True, width="stretch", key="discount_editor",
        column_config={
            "Code": st.column_config.TextColumn(t("Code"), help=t("Letters en cijfers; hoofdletters maken niet uit."), max_chars=30),
            "Omschrijving": st.column_config.TextColumn(t("Omschrijving"), help=t("Alleen voor jezelf: waar deze code voor bedoeld was. Klanten zien dit niet."), max_chars=200),
            "Soort": st.column_config.SelectboxColumn(t("Soort"), options=list(DISCOUNT_KINDS), default="Percentage korting", required=True),
            "Percentage": st.column_config.NumberColumn(t("Percentage (%)"), min_value=1, max_value=100, step=1, format="%d"),
            "Tot en met": st.column_config.DateColumn(t("Tot en met (optioneel)"), format="DD-MM-YYYY"),
            "Actief": st.column_config.CheckboxColumn(t("Actief"), default=True),
        },
    )

    if st.button(t('Kortingscodes opslaan'), type="primary", key="save_discount_codes"):
        problems, saved, seen = [], [], set()
        for _, row in discount_df.iterrows():
            code = re.sub(r"[^A-Z0-9_.\-]", "", str(row.get("Code") or "").strip().upper())[:30]
            if not code:
                if str(row.get("Code") or "").strip():
                    problems.append(f"'{row.get('Code')}' bevat geen bruikbare tekens.")
                continue
            if code in seen:
                problems.append(f"De code {code} staat er twee keer in.")
                continue
            seen.add(code)
            kind = DISCOUNT_KINDS.get(row.get("Soort"), "percent")
            entry = {"code": code, "type": kind, "active": bool(row.get("Actief", True))}
            description = str(row.get("Omschrijving") or "").strip()
            if description and description.lower() != "nan":
                entry["description"] = description[:200]
            if kind == "percent":
                pct = row.get("Percentage")
                if pct is None or pd.isna(pct) or not 1 <= float(pct) <= 100:
                    problems.append(t('{0}: vul een percentage tussen 1 en 100 in.', code))
                    continue
                entry["percent"] = int(round(float(pct)))
            until = row.get("Tot en met")
            if until is not None and not pd.isna(until):
                entry["until"] = pd.to_datetime(until).strftime("%Y-%m-%d")
            saved.append(entry)
        if problems:
            st.error(t("Niet opgeslagen — ") + " ".join(problems))
        else:
            set_setting(DISCOUNT_SETTING, json.dumps(saved, ensure_ascii=False))
            st.success(t('Opgeslagen ({0} code(s)). Actief in de webshop na de eerstvolgende catalogus-update.', len(saved)))


# ---------- GitHub-sleutel ----------

st.divider()
st.header(t('GitHub-sleutel'))
st.caption(
    t('Alle geplande taken (cron-job.org) en de knoppen in dit dashboard gebruiken één GitHub-sleutel. Heeft die een einddatum, dan stoppen alle taken tegelijk zodra hij verloopt. GitHub geeft die datum niet betrouwbaar door, dus vul je hem hier in, zoals GitHub hem toont ("Expires on …"). Home waarschuwt dan 30 dagen van tevoren, en de waakhond mailt je. Heeft de sleutel geen einddatum, vink dan "verloopt niet" aan: dan blijft de waarschuwing weg.')
)
current_token_expiry = get_github_token_expiry()
banner_kind, banner_text = github_token_banner(current_token_expiry)
getattr(st, banner_kind)(banner_text)
token_never_expires = st.checkbox(
    t('Deze sleutel verloopt niet'), value=(current_token_expiry == GITHUB_TOKEN_NEVER), key="github_token_never"
)
token_expiry_input = st.date_input(
    t('Einddatum van de GitHub-sleutel'),
    value=None if current_token_expiry in (None, GITHUB_TOKEN_NEVER) else current_token_expiry,
    format="DD-MM-YYYY",
    disabled=token_never_expires,
    key="github_token_expiry_input",
)
if st.button(t('Opslaan'), type="primary", key="save_github_token_expiry"):
    if token_never_expires:
        set_github_token_expiry(GITHUB_TOKEN_NEVER)
        st.success(t('Opgeslagen: de sleutel verloopt niet.'))
        st.rerun()
    elif token_expiry_input is None:
        st.error(t('Niet opgeslagen — kies eerst een datum, of vink aan dat de sleutel niet verloopt.'))
    else:
        set_github_token_expiry(token_expiry_input)
        st.success(t('Opgeslagen: de sleutel verloopt op {0}.', token_expiry_input.strftime('%d-%m-%Y')))
        st.rerun()
with st.expander(t('Zo vernieuw je de sleutel')):
    st.markdown(
        t('\n1. Ga op GitHub (profielfoto rechtsboven) naar **Settings → Developer settings → Personal access tokens → Fine-grained tokens**.\n2. Maak een nieuwe sleutel voor alleen de repository `boekbeheer`, met het recht **Actions: Read and write**. Kies de langst\n   mogelijke looptijd, of geen einddatum als GitHub dat aanbiedt en je dat risico aanvaardbaar vindt. Of kies **Regenerate\n   token** bij de bestaande sleutel, als GitHub dat aanbiedt.\n3. Kopieer de nieuwe waarde meteen, want GitHub toont hem maar één keer. Deel hem nergens, ook niet in een chat.\n4. Vervang hem op twee plekken: in de Streamlit-instellingen (`GITHUB_TOKEN`) en in de kopregel `Authorization`\n   (`Bearer …`) van **elke** job bij cron-job.org.\n5. Vul hierboven de nieuwe einddatum in, of vink aan dat de sleutel niet verloopt.\n        ')
    )


st.divider()
st.header(t("Nepfoto's die nog niet naar Boekwinkeltjes zijn gestuurd"))
st.caption(
    t('Soms geeft Google of een andere bron als omslag alleen een plaatshouder ("BOOK COVER NOT AVAILABLE"). Nieuwe boeken krijgen die niet meer mee, maar boeken die al eerder zijn aangemaakt (in de bulk-wachtrij of via Nieuw boek) kunnen er nog een hebben. Hier zoek je ze op en verwijder je ze, **voordat** ze naar Boekwinkeltjes gaan. Dit geldt voor alle foto\'s die nog niet zijn doorgestuurd, niet alleen voor de bulk-wachtrij. Foto\'s die al bij Boekwinkeltjes staan, worden niet bekeken of aangeraakt. Je ziet eerst welke het zijn, en verwijdert ze zelf.')
)

with st.expander(t("🖼️ Voorbeelden van nepfoto's bekijken en toevoegen")):
    st.caption(
        t("Met deze voorbeelden herkent de app een nepfoto: elk plaatje dat op een voorbeeld lijkt, wordt als nep behandeld. Voeg dus alleen echte plaatshouders toe, nooit een omslag of een logo. Eén voorbeeld per soort is genoeg; formaat en compressie maken niet uit. Voorbeelden 'uit de repo' staan vast in dashboard/assets/placeholders/; wat je hier toevoegt, staat in de database en kun je hier ook weer weghalen.")
    )
    _ph_msg = st.session_state.pop("placeholder_example_message", None)
    if _ph_msg:
        (st.success if _ph_msg[0] else st.warning)(_ph_msg[1])
    _examples = list_placeholder_images()
    for _start in range(0, len(_examples), 6):
        for _col, _ex in zip(st.columns(6), _examples[_start:_start + 6]):
            with _col:
                st.image(_ex["data"], width=130)
                st.caption(f"{_ex['name']}  \n" + (t("uit de repo") if _ex['source'] == 'repo' else t("toegevoegd in de app")))
                if _ex["source"] == "app" and st.button("🗑️", key=f"placeholder_example_del_{_ex['id']}", help=t('Dit voorbeeld weghalen.')):
                    delete_placeholder_image(_ex["id"])
                    st.session_state["placeholder_example_message"] = (True, f"Voorbeeld '{_ex['name']}' is weggehaald.")
                    st.rerun()
    _new_examples = st.file_uploader(t('Nieuw voorbeeld toevoegen'), type=["png", "jpg", "jpeg", "gif", "webp"],
                                     accept_multiple_files=True, key=f"placeholder_example_upload_{st.session_state.get('placeholder_example_n', 0)}")
    if _new_examples and st.button(t('Toevoegen als nepfoto-voorbeeld'), type="primary", key="placeholder_example_add"):
        _lines, _all_ok = [], True
        for _f in _new_examples:
            _ok, _m = add_placeholder_image(_f.name, _f.getvalue(), _f.type or "image/png")
            _all_ok = _all_ok and _ok
            _lines.append(f"{_f.name}: {'toegevoegd' if _ok else _m}")
        st.session_state["placeholder_example_message"] = (_all_ok, "  \n".join(_lines))
        st.session_state["placeholder_example_n"] = st.session_state.get("placeholder_example_n", 0) + 1
        st.rerun()

delete_message = st.session_state.pop("placeholder_delete_message", None)
if delete_message:
    st.success(delete_message)

if st.button(t("Zoek nepfoto's"), key="find_placeholder_uploads"):
    st.session_state["placeholder_uploads_found"] = find_placeholder_uploads()

found_placeholders = st.session_state.get("placeholder_uploads_found")
if found_placeholders is not None:
    if not found_placeholders:
        st.success(t("Geen nepfoto's gevonden."))
    else:
        st.warning(t("{0} nepfoto('s) gevonden bij {1} boek(en).", len(found_placeholders), len({f['book_id'] for f in found_placeholders})))
        st.dataframe(
            tdf(pd.DataFrame(
                [{"Boek": f["title"], "ISBN": f["ean"], "Boek-id": f["book_id"]} for f in found_placeholders]
            )),
            width="stretch",
            hide_index=True,
        )
        if st.button(t("Verwijder deze {0} nepfoto('s)", len(found_placeholders)), key="delete_placeholder_uploads"):
            deleted_count = delete_placeholder_uploads([f["upload_id"] for f in found_placeholders])
            get_all_images.clear()  # zodat Boekdetails de foto's meteen opnieuw laadt
            st.session_state["placeholder_uploads_found"] = None
            st.session_state["placeholder_delete_message"] = (
                t("{0} nepfoto('s) verwijderd. De boeken zelf zijn niet aangeraakt.", deleted_count)
            )
            st.rerun()


st.header(t('Test: marktgegevens van Boekwinkeltjes'))
st.caption(t('Toont het ruwe antwoord van de Boekwinkeltjes-API voor één ISBN (adres /books/market/:isbn). Alleen voor diagnose.'))
_market_test_isbn = st.text_input(t('ISBN'), key="market_test_isbn")
if st.button(t('Toon ruw antwoord'), key="market_test_btn") and _market_test_isbn.strip():
    st.code(raw_boekwinkeltjes_market_response(_market_test_isbn), language="json")
