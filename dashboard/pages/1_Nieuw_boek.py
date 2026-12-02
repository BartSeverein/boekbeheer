"""
pages/1_Nieuw_boek.py — Nieuw boek toevoegen vanuit het dashboard.

Het boek wordt lokaal in Supabase gezet met een tijdelijk id, en pas bij de
eerstvolgende sync (of via de knop 'Sync boeken nu' op Home) daadwerkelijk
aangemaakt bij Boekwinkeltjes. Zodra dat gelukt is, krijgt het boek zijn
echte id en verschijnt het gewoon tussen de andere boeken.

Elk veld (behalve Locatie) heeft een 'versienummer' in zijn widget-key, dat na
elke succesvolle opslag omhoog gaat. Zo is elk veld na 'Nog een boek
toevoegen' een gegarandeerd verse, lege widget, in plaats van te vertrouwen op
het losstaand verwijderen van de oude waarde uit de sessiestatus (wat bij
sommige widgets in Streamlit niet altijd betrouwbaar leeg blijft ogen).

ISBN staat bovenaan: naast marktinfo (via een onofficieel endpoint) vult dat,
indien beschikbaar, ook Titel/Auteur/Uitgever/Taal/Bijzonderheden voor als
uitgangswaarde (zonder iets te overschrijven wat je al zelf had ingevuld).

Categorie 1 (en indien van toepassing Categorie 2), Uitgever, Verzendkosten
Boekwinkeltjes en de Bol-prijs staan buiten een formulier om, zodat de
afhankelijke velden direct meebewegen.
"""

from pathlib import Path

import io
import base64
import re
from concurrent.futures import ThreadPoolExecutor

import streamlit as st
from i18n import category_option, current_language, is_english, t
from bijz_en import bijz_input, finalize as finalize_bijz, finalize_long, long_label

from common import (
    create_new_book_draft,
    load_books,
    get_known_publishers,
    add_known_publisher,
    render_logo,
    require_login,
    current_user_short_name,
    get_user_last_location,
    order_main_first,
    save_uploaded_images,
    lookup_boekwinkeltjes_market_info,
    lookup_book_metadata_external,
    lookup_vaste_boekenprijs,
    apply_binding_to_bijz,
    author_to_sort_form,
    match_subjects_to_category,
    find_matching_publisher,
    record_isbn_prefix_observation,
    lookup_publisher_by_isbn_prefix,
    info_box,
    find_existing_book_by_isbn,
    save_book_edits,
    determine_busstuk,
    get_shipping_costs,
    shipping_class_for_weight,
    parse_pages_binding,
    estimate_weight_g,
    shipping_cost_for_class,
    shipping_amount_label,
    shipping_options_labels,
    lookup_abebooks_lowest_price,
    abebooks_box_line,
    lookup_bol_competing_offers,
    format_price_dot,
    suggest_bulk_price,
    lookup_bol_catalog_product,
    lookup_bol_category_names,
    find_matching_category,
    clean_boekwinkeltjes_title_and_bijz,
    normalize_isbn,
    get_top_category_pairs,
)
from categories import CATEGORY1_OPTIONS, CATEGORY2_OPTIONS, category1_label_for_value, category2_label_for_value

st.set_page_config(page_title="Nieuw boek", page_icon="📑", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
current_user = require_login()
# Alleen de beheerder mag een nieuw boek meteen laten synchroniseren; voor iedereen anders staat 'Synchronisatie' vast op 'Geen push'
# (het boek ligt dan misschien nog thuis). Zonder gebruikers (opstartfase) geldt alles als beheerder.
is_admin = current_user is None or current_user.get("role") == "beheerder"
st.title(t('📑 Nieuw boek toevoegen'))

# 'v' bepaalt de sleutel-suffix van elk veld (behalve Locatie). Na een succesvolle
# opslag gaat dit nummer omhoog, waardoor elk veld daarna een gegarandeerd nieuwe,
# lege widget is.
v = st.session_state.get("new_book_form_version", 0)


MIN_PRIJS = 3.95   # lagere prijzen worden niet opgeslagen


def k(name):
    """Bouwt een versie-afhankelijke widget-key, bijv. k('title') -> 'new_book_title_v3'."""
    return f"new_book_{name}_v{v}"


# Bevestiging van het zojuist opgeslagen boek: één keer bovenaan tonen en daarna weghalen, zodat hij nooit blijft staan
# terwijl je al aan het volgende boek werkt.
_saved_msg = st.session_state.pop("new_book_success_msg", None)
st.session_state.pop("new_book_just_saved", None)
if _saved_msg:
    st.success(_saved_msg)

    import time as _t
    import streamlit.components.v1 as _components
    # Na het opslaan naar boven springen, zodat de bevestiging meteen in beeld is.
    _components.html(
        "<script>/*" + str(_t.time()) + "*/(function(){var d=window.parent.document;"
        "var els=[d.querySelector('[data-testid=stMain]'),d.querySelector('section.main'),"
        "d.querySelector('[data-testid=stAppViewContainer]'),d.scrollingElement,d.documentElement];"
        "els.forEach(function(e){if(e){try{e.scrollTo({top:0,behavior:'instant'});}catch(x){e.scrollTop=0;}}});"
        "window.parent.scrollTo(0,0);})();</script>",
        height=0,
    )

# ---------- ISBN eerst: marktinfo + voorinvullen van een paar velden ----------

ean_typed = st.text_input(t('ISBN'), key=k("ean"))
# Een ISBN-10 wordt automatisch een ISBN-13 (zoals ook bij 'Toevoegen in bulk'); alles hieronder gebruikt het ISBN-13.
ean = normalize_isbn(ean_typed.strip()) if ean_typed.strip() else ean_typed
if ean != ean_typed.strip() and ean_typed.strip():
    st.caption(t('ISBN-10 omgezet naar ISBN-13: {0}', ean))

isbn_clean = ean.strip()
isbn_is_valid = len(re.sub(r"\D", "", isbn_clean)) >= 10

if isbn_is_valid:
    # Eén keer per ISBN opzoeken (database) en onthouden: anders gebeurt het bij elke klik opnieuw.
    if st.session_state.get("new_book_existing_for") != isbn_clean:
        st.session_state["new_book_existing"] = find_existing_book_by_isbn(isbn_clean)
        st.session_state["new_book_existing_for"] = isbn_clean
    existing_book = st.session_state["new_book_existing"]
    if existing_book:
        location_text = t(", op {0}", existing_book['location']) if existing_book.get("location") else ""
        st.warning(
            t("Dit ISBN staat al in je database: **{0}** (voorraad: {1}{2}).",
              existing_book['title'] or t('(geen titel)'), existing_book['amount'], location_text)
        )
        existing_col_increase, existing_col_button = st.columns([1.3, 1])
        with existing_col_increase:
            if st.button(t('Voorraad +1'), key="existing_book_increase"):
                save_book_edits(
                    existing_book["id"],
                    {"amount": (existing_book["amount"] or 0) + 1},
                    user_short_name=current_user_short_name(),
                    previous_values={"amount": existing_book["amount"]},
                )
                load_books.clear([existing_book["id"]])
                st.session_state.pop("new_book_existing_for", None)
                st.success(t('Voorraad verhoogd naar {0}.', (existing_book['amount'] or 0) + 1))
        with existing_col_button:
            st.link_button(t('Naar boek'), f"Boekdetails?book_id={existing_book['id']}")


# De verzendkosten voor briefpost en pakketpost komen uit de instellingen (pagina
# 'Hulp en instellingen'). Eenmaal per run ophalen, zodat de voorinvulling en de
# keuzelijst verderop gegarandeerd met dezelfde bedragen werken.
SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST = get_shipping_costs()
SHIPPING_BW_OPTIONS = shipping_options_labels(SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST)

market_info, market_error = None, None
bol_count, bol_laagste, bol_hoogste = None, None, None
external_metadata_preview = None
vbp = None
if isbn_is_valid:
    # Deze drie opzoekingen hebben niks met elkaar te maken, dus die halen we
    # gelijktijdig op in plaats van na elkaar — dat scheelt flink wachttijd,
    # aangezien het stuk voor stuk live netwerkverzoeken zijn.
    with ThreadPoolExecutor(max_workers=5) as executor:
        future_market = executor.submit(lookup_boekwinkeltjes_market_info, ean)
        future_bol_offers = executor.submit(lookup_bol_competing_offers, isbn_clean)
        future_metadata = executor.submit(lookup_book_metadata_external, ean)
        # Vooruit ophalen: de Bol-catalogus en Bol-categorieën worden verderop bij het invullen van het formulier
        # gebruikt. Door ze nu al gelijktijdig te starten staan ze (gecachet) klaar en hoeft het formulier er niet
        # meer na elkaar op te wachten. Een fout hier wordt verderop gewoon opnieuw (en dan zichtbaar) afgehandeld.
        future_bol_product = executor.submit(lookup_bol_catalog_product, ean)
        future_vbp = executor.submit(lookup_vaste_boekenprijs, ean)
        future_bol_cats = executor.submit(lookup_bol_category_names, ean)
        market_info, market_error = future_market.result()
        bol_count, bol_laagste, bol_hoogste = future_bol_offers.result()
        external_metadata_preview = future_metadata.result()
        vbp = future_vbp.result()
        for _f in (future_bol_product, future_bol_cats):
            try:
                _f.result()
            except Exception:
                pass

known_publishers = get_known_publishers()
NEW_PUBLISHER_SENTINEL = "➕ Nieuwe uitgever invoeren..."

box_lines = []
bw_shows_nothing = False
bw_no_offers = False  # Boekwinkeltjes heeft nu niets te koop (ook als het boek ooit wel is verkocht)
if market_info:
    active = market_info.get("activeAmount") or 0
    bw_no_offers = active == 0
    if active > 0:
        msg = t(
            "Dit boek wordt momenteel {0} keer aangeboden op Boekwinkeltjes voor €{1} t/m €{2}",
            active, format_price_dot(market_info.get('laagste_prijs')), format_price_dot(market_info.get('hoogste_prijs')),
        )
        if market_info.get("lastOrder"):
            msg += t(", en is voor het laatst verkocht op {0} voor het bedrag van {1}", market_info['lastOrder'], market_info['lastPrice'])
        box_lines.append(msg + ".")
    elif market_info.get("lastOrder"):
        box_lines.append(
            t("Bij Boekwinkeltjes wordt dit boek momenteel niet aangeboden, maar is voor het laatst verkocht op {0} voor het bedrag van {1}.",
              market_info['lastOrder'], market_info['lastPrice'])
        )
    else:
        bw_shows_nothing = True
        bw_no_offers = True
        box_lines.append(t("Bij Boekwinkeltjes wordt dit boek momenteel niet aangeboden."))
elif market_error == "Geen gegevens gevonden voor dit ISBN.":
    # Boekwinkeltjes kent dit ISBN helemaal niet: dat is hetzelfde als 'niet aangeboden'.
    bw_shows_nothing = True
    bw_no_offers = True
    box_lines.append(t("Bij Boekwinkeltjes wordt dit boek momenteel niet aangeboden."))
elif ean.strip() and ean.strip() != "0":
    st.caption(t('Kon geen marktgegevens ophalen: {0}', market_error))

if vbp:
    # Eerste regel: de wettelijke vaste prijs voor een nieuw exemplaar (register Commissariaat voor de Media)
    box_lines.insert(0, t("Vaste boekenprijs (nieuw, wettelijk): €{0}", format_price_dot(vbp["price"]))
                     + f" ({vbp['binding']}, {vbp['publisher']})")

if external_metadata_preview and external_metadata_preview.get("prices"):
    box_lines.append(t("Externe prijzen: ") + ", ".join(external_metadata_preview["prices"]))

if bol_count is not None:
    if bol_count > 0:
        box_lines.append(
            t("Bij Bol wordt dit boek door {0} verkoper aangeboden voor €{1} t/m €{2}.", bol_count, format_price_dot(bol_laagste), format_price_dot(bol_hoogste))
            if bol_count == 1 else
            t("Bij Bol wordt dit boek door {0} verkopers aangeboden voor €{1} t/m €{2}.", bol_count, format_price_dot(bol_laagste), format_price_dot(bol_hoogste))
        )
    else:
        box_lines.append(
            t("Ook bij Bol niet.")
            if bw_no_offers
            else t("Bij Bol wordt dit boek momenteel niet aangeboden.")
        )

# Is het boek bij zowel Boekwinkeltjes als Bol nergens te koop? Dan als hulpmiddel de laagste
# prijs bij Abebooks erbij (anders ga je daar buiten de app handmatig kijken). Alleen dan
# wordt Abebooks aangeroepen — zie de toelichting bij lookup_abebooks_lowest_price in common.py.
abebooks_result = None
if isbn_is_valid and bw_no_offers and bol_count == 0:
    abebooks_result = lookup_abebooks_lowest_price(isbn_clean)
    box_lines.append(abebooks_box_line(abebooks_result))

if isbn_is_valid:
    bol_url = f"https://www.bol.com/nl/nl/s/?searchtext={isbn_clean}"
    if box_lines:
        box_col, bol_col = st.columns([4, 1])
        with box_col:
            info_box("<br>".join(box_lines))
        with bol_col:
            st.link_button(t('Open op Bol'), bol_url, width="stretch")
    else:
        st.link_button(t('Open op Bol'), bol_url)

if abebooks_result:
    st.link_button(t('Zoek op Abebooks'), f"https://www.abebooks.com/servlet/SearchResults?isbn={isbn_clean}")
    with st.expander(t('Technische details van de Abebooks-opzoeking')):
        st.caption(
            t('Wat Abebooks teruggaf. Handig om te controleren of het bedrag klopt, of om door te geven als er iets niet goed gelezen wordt.')
        )
        if abebooks_result["status"] == "price":
            st.write(t('Bedrag gelezen uit het veld:'))
            st.code(abebooks_result["source"] or "(onbekend)", language=None)
            if abebooks_result.get("rate_note"):
                st.write(t('Omrekening naar euro: {0}.', abebooks_result['rate_note']))
        elif abebooks_result["message"]:
            st.write(t('Melding: {0}.', abebooks_result['message']))
        st.code(abebooks_result["raw"] or "(geen antwoord ontvangen)", language="json")

# Titel/Auteur/Taal/Bijzonderheden/Uitgever (marktinfo + ISBNdb) en omslagfoto/
# beschrijving als uitgangswaarde voorinvullen — maar alleen de eerste keer voor
# deze ISBN, en alleen in lege velden, zodat we niets overschrijven wat je zelf
# al had aangepast.
# Na het omschakelen van taal verdwijnt de inhoud van de formuliervelden (ze worden in die run niet getekend), terwijl
# 'al ingevuld voor dit ISBN' bleef staan: daarom per taal één keer opnieuw voorinvullen.
if isbn_is_valid and (st.session_state.get("new_book_prefilled_isbn") != ean
                      or st.session_state.get("new_book_prefilled_lang") != current_language()):
    if market_info:
        cleaned_titel, cleaned_bijz = clean_boekwinkeltjes_title_and_bijz(
            market_info.get("titel"), market_info.get("bijz")
        )
        prefill_map = {
            k("title"): cleaned_titel,
            k("author"): market_info.get("schrijver"),
            k("language"): market_info.get("taal"),
            k("short"): cleaned_bijz,
        }
        for key, value in prefill_map.items():
            if value:
                st.session_state[key] = value

        suggested_publisher = market_info.get("uitgever")
        if suggested_publisher:
            if suggested_publisher in known_publishers:
                st.session_state[k("publisher_dd")] = suggested_publisher
                record_isbn_prefix_observation(ean, suggested_publisher)
            else:
                fuzzy_match = find_matching_publisher(suggested_publisher)
                if fuzzy_match:
                    st.session_state[k("publisher_dd")] = fuzzy_match
                    record_isbn_prefix_observation(ean, fuzzy_match)
                else:
                    st.session_state[k("publisher_dd")] = NEW_PUBLISHER_SENTINEL
                    st.session_state[k("publisher_new")] = suggested_publisher

    metadata = external_metadata_preview
    if metadata:
        if metadata.get("title") and not st.session_state.get(k("title")):
            st.session_state[k("title")] = metadata["title"]
        if metadata.get("author") and not st.session_state.get(k("author")):
            st.session_state[k("author")] = metadata["author"]
        if metadata.get("language") and not st.session_state.get(k("language")):
            st.session_state[k("language")] = metadata["language"]
        if metadata.get("weight_g") and not st.session_state.get(k("weight_g")):   # Open Library; Bol gaat hieronder voor
            st.session_state[k("weight_g")] = int(metadata["weight_g"])
        if metadata.get("bijz") and not st.session_state.get(k("short")):
            st.session_state[k("short")] = metadata["bijz"]
        if metadata.get("description") and not st.session_state.get(k("long")):
            st.session_state[k("long")] = metadata["description"]
        if metadata.get("publisher") and not st.session_state.get(k("publisher_new")):
            if metadata["publisher"] in known_publishers:
                st.session_state[k("publisher_dd")] = metadata["publisher"]
                record_isbn_prefix_observation(ean, metadata["publisher"])
            else:
                fuzzy_match = find_matching_publisher(metadata["publisher"])
                if fuzzy_match:
                    st.session_state[k("publisher_dd")] = fuzzy_match
                    record_isbn_prefix_observation(ean, fuzzy_match)
                else:
                    st.session_state[k("publisher_dd")] = NEW_PUBLISHER_SENTINEL
                    st.session_state[k("publisher_new")] = metadata["publisher"]
        if metadata.get("cover_bytes"):
            st.session_state[k("external_images")] = [
                {
                    "data": metadata["cover_bytes"],
                    "content_type": metadata.get("cover_content_type", "image/jpeg"),
                    "label": t("Omslag via {0}", metadata.get('cover_source') or metadata.get('source', 'internet')),
                }
            ]
            st.session_state[k("cover_note")] = None
        else:
            rejected_sources = metadata.get("cover_rejected")
            st.session_state[k("cover_note")] = (
                t("Geen omslag toegevoegd: {0} gaf alleen een plaatshouder (\"geen omslag beschikbaar\").", ', '.join(rejected_sources))
                if rejected_sources else None
            )

    # Bol als laatste aanvulling voor wat nog steeds ontbreekt (best-effort, zie
    # kanttekening bij lookup_bol_catalog_product)
    bol_product = lookup_bol_catalog_product(ean)
    if bol_product:
        if bol_product.get("weight_g"):
            st.session_state[k("weight_g")] = int(bol_product["weight_g"])
        if bol_product.get("title") and not st.session_state.get(k("title")):
            st.session_state[k("title")] = bol_product["title"]
        if bol_product.get("author") and not st.session_state.get(k("author")):
            st.session_state[k("author")] = bol_product["author"]
        if bol_product.get("description") and not st.session_state.get(k("long")):
            st.session_state[k("long")] = bol_product["description"]
        if not st.session_state.get(k("short")):
            bijz_parts = []
            if bol_product.get("year"):
                bijz_parts.append(bol_product["year"])
            if bol_product.get("pages"):
                bijz_parts.append(f"{bol_product['pages']}pp")
            if bol_product.get("binding"):
                bijz_parts.append(str(bol_product["binding"]).lower())
            if bijz_parts:
                st.session_state[k("short")] = ", ".join(bijz_parts[:2]) + (
                    f", {bijz_parts[2]}" if len(bijz_parts) > 2 else ""
                )
        if bol_product.get("manufacturer_name") and not st.session_state.get(k("publisher_new")) and not st.session_state.get(k("publisher_dd")):
            bol_publisher_candidate = " ; ".join(
                [
                    bol_product.get("manufacturer_name") or "",
                    bol_product.get("manufacturer_address") or "",
                    bol_product.get("manufacturer_contact") or "",
                ]
            )
            if bol_publisher_candidate in known_publishers:
                st.session_state[k("publisher_dd")] = bol_publisher_candidate
                record_isbn_prefix_observation(ean, bol_publisher_candidate)
            else:
                fuzzy_match = find_matching_publisher(bol_publisher_candidate)
                if fuzzy_match:
                    st.session_state[k("publisher_dd")] = fuzzy_match
                    record_isbn_prefix_observation(ean, fuzzy_match)
                else:
                    st.session_state[k("publisher_dd")] = NEW_PUBLISHER_SENTINEL
                    st.session_state[k("publisher_new")] = bol_publisher_candidate

        # Geen enkele bron kon een uitgever vinden: als laatste redmiddel kijken of
        # het ISBN-uitgeverscijferblok al vaak genoeg aan een uitgever is gekoppeld.
        if not st.session_state.get(k("publisher_dd")) and not st.session_state.get(k("publisher_new")):
            learned_publisher = lookup_publisher_by_isbn_prefix(ean)
            if learned_publisher:
                st.session_state[k("publisher_dd")] = learned_publisher

        if metadata and metadata.get("subjects") and st.session_state.get(k("category1"), "(leeg)") == "(leeg)":
            matched_cat1, matched_cat2 = match_subjects_to_category(metadata["subjects"])
            if matched_cat1:
                st.session_state[k("category1")] = category1_label_for_value(matched_cat1)
                if matched_cat2:
                    st.session_state[k(f"category2_dd_{matched_cat1}")] = category2_label_for_value(
                        matched_cat1, matched_cat2
                    )

    # Bol als laatste aanvulling voor de categorie, als er nog steeds niets is gekozen
    if st.session_state.get(k("category1"), "(leeg)") == "(leeg)":
        bol_category_names = lookup_bol_category_names(ean)
        if bol_category_names:
            bol_cat1, bol_cat2 = find_matching_category(bol_category_names)
            if bol_cat1:
                st.session_state[k("category1")] = category1_label_for_value(bol_cat1)
                if bol_cat2:
                    st.session_state[k(f"category2_dd_{bol_cat1}")] = category2_label_for_value(
                        bol_cat1, bol_cat2
                    )

    # Afmetingen worden niet meer ingeschat (te onbetrouwbaar): de voorgestelde
    # verzendkosten zijn het hoogste van de twee ingestelde bedragen.
    _, suggested_shipping_cost, _ = determine_busstuk(
        None, None, SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST
    )
    # Is het gewicht bekend en zwaar genoeg, dan volgt de verzendklasse van het gewicht (die verhoogt alleen).
    _wcost = shipping_cost_for_class(
        shipping_class_for_weight(st.session_state.get(k("weight_g"))), SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST
    )
    if _wcost is not None and _wcost > suggested_shipping_cost:
        suggested_shipping_cost = _wcost
    st.session_state[k("shipping_bw_choice")] = shipping_amount_label(suggested_shipping_cost)

    # Boekwinkeltjes heeft niets, maar Bol wel: prijs voorstellen op basis van Bol's
    # laagste prijs (min €2,25 marge, min de verzendkosten die hierboven bij dit boek
    # zijn gekozen — briefpost of pakketpost — en afgerond naar beneden op ,45 of
    # ,95, met €3,95 als bodem). Pas hier, omdat de verzendkosten eerst bekend moeten zijn.
    if bw_shows_nothing and bol_count and bol_count > 0 and bol_laagste and k("price") not in st.session_state:
        suggested_bw_price = suggest_bulk_price(float(bol_laagste) - 2.25 - suggested_shipping_cost)
        if suggested_bw_price is not None:
            st.session_state[k("price")] = suggested_bw_price

    # Het register van het Commissariaat voor de Media is officiële informatie: uitgever en vorm daaruit gelden
    # als waarheid en overschrijven wat andere bronnen hierboven invulden.
    if vbp:
        if vbp.get("publisher"):
            _vp = vbp["publisher"]
            _match = _vp if _vp in known_publishers else find_matching_publisher(_vp)
            if _match:
                st.session_state[k("publisher_dd")] = _match
                record_isbn_prefix_observation(ean, _match)
            elif not st.session_state.get(k("publisher_dd")) and not st.session_state.get(k("publisher_new")):
                # onbekende uitgever: alleen de naam uit het register invullen als andere bronnen niets (of niets
                # rijkers, zoals naam + adres + contact van Bol) opleverden
                st.session_state[k("publisher_dd")] = NEW_PUBLISHER_SENTINEL
                st.session_state[k("publisher_new")] = _vp
        if vbp.get("author"):   # ook de auteur ligt wettelijk vast: geldt als waarheid
            st.session_state[k("author")] = author_to_sort_form(vbp["author"])
        if vbp.get("binding"):
            st.session_state[k("short")] = apply_binding_to_bijz(st.session_state.get(k("short")), vbp["binding"])

    # Geen gewicht gevonden (Bol, Open Library): schatten uit pagina's en vorm in Bijzonderheden, A5 (busstuk).
    st.session_state.pop(k("weight_est_value"), None)
    if not st.session_state.get(k("weight_g")):
        _pg, _kd = parse_pages_binding(st.session_state.get(k("short")), (bol_product or {}).get("pages"))
        _est = estimate_weight_g(_pg, _kd, big=False)
        if _est:
            st.session_state[k("weight_g")] = _est
            st.session_state[k("weight_est_value")] = _est

    st.session_state["new_book_prefilled_isbn"] = ean
    st.session_state["new_book_prefilled_lang"] = current_language()
    st.rerun()

st.divider()

col_a, col_b = st.columns(2)

CAT1_LABELS = ["(leeg)"] + [label for _, label in CATEGORY1_OPTIONS]
CAT1_VALUES = [""] + [value for value, _ in CATEGORY1_OPTIONS]

with col_a:
    title = st.text_input(t('Titel *'), key=k("title"))
    author = st.text_input(t('Auteur'), key=k("author"))

    pub_options = [NEW_PUBLISHER_SENTINEL] + known_publishers
    chosen_publisher_option = st.selectbox(t('Uitgever'), pub_options, key=k("publisher_dd"))
    if chosen_publisher_option == NEW_PUBLISHER_SENTINEL:
        publisher = st.text_input(
            t('Nieuwe uitgever (vorm: naam ; adres - plaats - NL ; contact)'),
            key=k("publisher_new"),
        )
    else:
        publisher = chosen_publisher_option

    price = st.number_input(t('Prijs webshop en Boekwinkeltjes (€) *'), min_value=0.0, step=0.5, key=k("price"))

    _, shipping_cost_unknown, _ = determine_busstuk(
        None, None, SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST
    )

    # Zonder keuze (bijv. nog geen ISBN ingevuld) gaan we uit van 'onbekend': het hoogste
    # bedrag, net als het advies hierboven. Staat er nog een oude keuze die niet meer in
    # de lijst voorkomt (bijv. omdat je de bedragen op 'Hulp en instellingen' hebt gewijzigd
    # terwijl dit formulier openstond), dan terugvallen daarop in plaats van vast te lopen.
    shipping_bw_fallback = shipping_amount_label(shipping_cost_unknown)
    if st.session_state.get(k("shipping_bw_choice"), shipping_bw_fallback) not in SHIPPING_BW_OPTIONS:
        st.session_state[k("shipping_bw_choice")] = shipping_bw_fallback
    shipping_bw_default = st.session_state.get(k("shipping_bw_choice"), shipping_bw_fallback)
    shipping_bw_index = SHIPPING_BW_OPTIONS.index(shipping_bw_default)
    shipping_bw_choice = st.selectbox(
        t('Verzendkosten webshop en Boekwinkeltjes (€)'), SHIPPING_BW_OPTIONS, index=shipping_bw_index, key=k("shipping_bw_choice")
    )
    if shipping_bw_choice == "Vrije invoer":
        shipping_cost = st.number_input(
            t('Verzendkosten webshop en Boekwinkeltjes - vrij bedrag (€)'),
            min_value=0.0,
            step=0.25,
            key=k("shipping_bw_free"),
        )
    else:
        shipping_cost = float(shipping_bw_choice.replace(",", "."))

    amount = st.number_input(t('Voorraad *'), min_value=0, step=1, value=1, key=k("amount"))

    isbn_present = isbn_is_valid
    if isbn_present:
        bol_unsuitable = st.checkbox(
            t('Boek is ongeschikt voor Bol (bijv. verboden type)'), key=k("bol_unsuitable")
        )
        if bol_unsuitable:
            st.markdown(t('**Prijs Bol, incl. verzendkosten en commissie (€)**'))
            st.write(t('Boek ongeschikt voor Bol'))
            shipping_cost_bol = None
        else:
            floor_bol = round(price + shipping_cost + 2.25, 2)
            bol_count, bol_laagste_offer, _ = lookup_bol_competing_offers(ean)
            if bol_count and bol_laagste_offer:
                suggested_bol = suggest_bulk_price(bol_laagste_offer, floor=floor_bol)
            else:
                suggested_bol = floor_bol
            shipping_cost_bol = st.number_input(
                t('Prijs Bol, incl. verzendkosten en commissie (€)'),
                min_value=0.0,
                step=0.5,
                value=suggested_bol,
                key=k("shipping_bol"),
            )
            st.caption(t('(aanpasbare suggestie)'))
    else:
        st.markdown(t('**Prijs Bol, incl. verzendkosten en commissie (€)**'))
        st.write(t('Boek ongeschikt voor Bol'))
        shipping_cost_bol = None

with col_b:
    if "new_book_default_location" not in st.session_state:
        st.session_state["new_book_default_location"] = (
            (get_user_last_location(current_user_short_name()) or "") if current_user_short_name() != "onbekend" else ""
        )
    default_location = st.session_state["new_book_default_location"]
    location = st.text_input(
        t('Locatie'),
        value=default_location,
        key="new_book_location",  # geen versie: blijft bewust staan voor de volgende invoer
    )

    # Categorie 1 en 2 staan in een 'fragment': kies je de eerste categorie, dan wordt alleen dit stukje opnieuw
    # getekend (met de tweede lijst) en niet de hele pagina met al zijn opzoekingen. Dat scheelt de wachttijd.
    def _quick_category_label(pair):
        c1, c2 = pair
        label = category1_label_for_value(c1)
        label = label[:1].upper() + label[1:]
        return f"{label} › {category2_label_for_value(c1, c2)}" if c2 else label

    try:
        quick_pairs = get_top_category_pairs(8)
    except Exception:
        quick_pairs = []
    quick_by_label = {_quick_category_label(pair): pair for pair in quick_pairs}

    def _apply_quick_category():
        pair = quick_by_label.get(st.session_state.get(k("quick_category")))
        if not pair:
            return
        c1, c2 = pair
        st.session_state[k("category1")] = category1_label_for_value(c1)
        if c2 and c1 in CATEGORY2_OPTIONS:
            st.session_state[k(f"category2_dd_{c1}")] = category2_label_for_value(c1, c2)

    @st.fragment
    def category_pickers():
        if quick_by_label:
            st.radio(t('Snelkeuze categorie (de meest gebruikte)'), list(quick_by_label), index=None, horizontal=True,
                     key=k("quick_category"), on_change=_apply_quick_category, format_func=category_option)
        chosen_cat1_label = st.selectbox(t('Categorie 1 *'), CAT1_LABELS, key=k("category1"), format_func=category_option)
        cat1_value = CAT1_VALUES[CAT1_LABELS.index(chosen_cat1_label)]
        if cat1_value in CATEGORY2_OPTIONS:
            st.selectbox(t('Categorie 2'), [label for _, label in CATEGORY2_OPTIONS[cat1_value]], key=k(f"category2_dd_{cat1_value}"), format_func=category_option)
        else:
            st.text_input(t('Categorie 2'), key=k("category2_txt"))

    category_pickers()

    category3 = st.text_input(t('Categorie 3'), key=k("category3"))
    language = st.text_input(t('Taal'), value="NL", key=k("language"))
    weight_g = st.number_input(
        t('Gewicht van het boek (gram, 0 = onbekend)'), min_value=0, max_value=20000, step=10, key=k("weight_g")
    )
    _weight_is_estimate = bool(weight_g) and st.session_state.get(k("weight_est_value")) == int(weight_g)
    if _weight_is_estimate:
        st.caption(t("Dit gewicht is geschat uit pagina's en vorm."))
    if is_english():
        _bijz_state = bijz_input(k("short"), new=True, long_key=k("long"))
        short_description = ""   # wordt bij het opslaan samengesteld (en zo nodig vertaald)
    else:
        _bijz_state = None
        short_description = st.text_area(
            t("Bijzonderheden (jaar, pagina's, vorm, staat)"), height=100, key=k("short")
        )
    long_description = st.text_area(
        long_label(_bijz_state) if _bijz_state is not None else t('Meer info (in Nederlands)'),
        height=150, key=k("long"),
    )
    _push_options = ["Push naar de webshop, Boekwinkeltjes en eventueel Bol", "Geen push (alleen lokaal bewaren)"]
    if is_admin:
        push_enabled_choice = st.selectbox(t('Synchronisatie'), options=_push_options, key=k("push_enabled"), format_func=t)
    else:
        push_enabled_choice = st.selectbox(
            t('Synchronisatie'), options=_push_options, index=1, disabled=True, key=k("push_enabled"), format_func=t,
            help=t('Het boek wordt pas online gezet nadat de beheerder het vrijgeeft, als het boek in de opslag ligt.'),
        )
        st.caption(t('Het boek komt pas online nadat de beheerder het vrijgeeft (zodra het in de opslag ligt).'))

st.divider()
st.subheader(t('📷 Afbeeldingen'))
st.caption(
    t("Kies de voorkant en eventueel twee extra foto's voor de webshop en overige foto's. De voorkant gaat als eerste naar Boekwinkeltjes en wordt daar de hoofdafbeelding. Daar hoef je na het opslaan dus niets meer aan te doen.")
)


def collect_images():
    """Leest de gekozen foto's uit de sessie. Geeft (voorkant, overige, alle, automatisch_gevonden) terug."""
    front_file = st.session_state.get(k("front_upload"))
    other_files = st.session_state.get(k("images_upload")) or []
    external = st.session_state.get(k("external_images"), [])
    front = None
    if front_file is not None:
        front = {"data": front_file.getvalue(), "content_type": front_file.type or "image/jpeg", "label": front_file.name}
    elif external:
        front = external[0]
    web_files = st.session_state.get(k("web_upload")) or []
    web = [{"data": f.getvalue(), "content_type": f.type or "image/jpeg", "label": f.name, "web_extra": n < 2}
           for n, f in enumerate(web_files)]
    others = web + [{"data": f.getvalue(), "content_type": f.type or "image/jpeg", "label": f.name} for f in other_files]
    return front, others, ([front] if front else []) + others, external


# De foto's staan in een 'fragment': een foto kiezen of verwijderen tekent alleen dit stuk opnieuw en niet de hele
# pagina met al zijn opzoekingen. Bij opslaan lezen we de foto's uit de sessie (collect_images).
@st.fragment
def image_section():
    # Streamlit toont onder elk uploadveld een vaste tekst ('200MB per file • JPG, PNG'); die vervangen we door onze eigen,
    # met de minimale afmeting die Google Merchant Center vanaf 31 januari 2027 eist.
    st.markdown(
        """<style>
        /* tekst van Streamlit onzichtbaar maken (op elk niveau), onze eigen tekst erachter zetten */
        [data-testid="stFileUploaderDropzoneInstructions"],
        [data-testid="stFileUploaderDropzoneInstructions"] * { font-size: 0 !important; line-height: 0 !important; }
        [data-testid="stFileUploaderDropzoneInstructions"]::after {
            content: "__UPLOADTEKST__";
            font-size: 0.875rem !important; line-height: 1.4 !important; opacity: 0.65; }
        /* 'Overige foto's' gaan niet naar de webshop: daar geldt de minimale afmeting niet */
        .st-key-__OVERIGE__ [data-testid="stFileUploaderDropzoneInstructions"]::after { content: "__OVERIGETEKST__"; }
        </style>""".replace(
            "__UPLOADTEKST__",
            "JPG, PNG \\2022  max 200MB \\2022  min 500x500px" if is_english() else "JPG, PNG \\2022  max 200 MB \\2022  min 500x500 px",
        ).replace("__OVERIGE__", k("images_upload")).replace(
            "__OVERIGETEKST__",
            "JPG, PNG \\2022  max 200MB" if is_english() else "JPG, PNG \\2022  max 200 MB",
        ),
        unsafe_allow_html=True,
    )
    front_file = st.file_uploader(
        t('Voorkant (1 afbeelding, voor alle platformen)'),
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=False,
        key=k("front_upload"),
    )
    st.file_uploader(
        t("Extra foto's (maximaal 2, de beste, voor alle platformen)"),
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
        key=k("web_upload"),
    )
    if len(st.session_state.get(k("web_upload")) or []) > 2:
        st.caption(t('Alleen de eerste twee gaan naar de webshop; de rest wordt een gewone foto.'))
    st.file_uploader(
        t("Overige foto's (onbeperkt aantal, de rest, niet voor webshop)"),
        type=["jpg", "jpeg", "png"],
        accept_multiple_files=True,
        key=k("images_upload"),
    )

    # Waarschuwing (geen blokkade) bij een webshopfoto onder 500x500 px: Google Merchant Center eist dat vanaf 31 januari 2027.
    # Alleen de kop van het bestand wordt gelezen, dus dit kost nauwelijks tijd.
    _web_files = ([front_file] if front_file is not None else []) + list((st.session_state.get(k("web_upload")) or [])[:2])
    for _f in _web_files:
        try:
            from PIL import Image
            _w, _h = Image.open(io.BytesIO(_f.getvalue())).size
        except Exception:
            continue
        if min(_w, _h) < 500:
            st.warning(t("{0}: {1} × {2} px. Google Merchant Center wil minimaal 500 × 500 px; je kunt de foto toch opslaan.",
                         _f.name, _w, _h))

    # De voorkant is de eigen upload, of anders de automatisch gevonden omslag (via ISBNdb/Google Books/Open Library).
    front_image, _others, all_images, external_images = collect_images()
    cover_note = st.session_state.get(k("cover_note"))
    if front_file is not None:
        if external_images:
            st.caption(t('De automatisch gevonden omslag wordt niet gebruikt, omdat je zelf een voorkant hebt gekozen.'))
    elif not external_images and cover_note:
        st.caption(cover_note)

    if all_images and front_image is None:
        st.warning(t('Je hebt geen voorkant gekozen: de eerste overige foto wordt nu de hoofdafbeelding.'))

    thumbs_per_row = 5
    for row_start in range(0, len(all_images), thumbs_per_row):
        row_images = all_images[row_start : row_start + thumbs_per_row]
        thumb_cols = st.columns(thumbs_per_row)
        for offset, img in enumerate(row_images):
            i = row_start + offset
            with thumb_cols[offset]:
                image_b64 = base64.b64encode(img["data"]).decode("ascii")
                st.markdown(
                    t('<img src="data:{0};base64,{1}" style="height:320px; width:auto; max-width:100%; object-fit:contain;" />', img["content_type"], image_b64),
                    unsafe_allow_html=True,
                )
                st.caption(img["label"])
                if i == 0:
                    st.markdown(
                        t("<div style='text-align:center;'>⭐ Hoofdafbeelding</div>"),
                        unsafe_allow_html=True,
                    )
                if img in external_images and front_file is None:
                    if st.button(t('Verwijderen'), key=k(f"remove_external_{i}")):
                        st.session_state[k("external_images")] = []
                        st.rerun(scope="fragment")


image_section()

if st.button(t('Boek toevoegen'), type="primary", key="new_book_submit"):
    if not title or price <= 0:
        st.error(t('Titel en een prijs groter dan €0 zijn verplicht.'))
    elif price < MIN_PRIJS:
        st.error(t("De prijs is te laag: het minimum is €{0}. Er is niets opgeslagen.", f"{MIN_PRIJS:.2f}".replace(".", ",")))
    elif st.session_state.get(k("category1"), "(leeg)") in ("(leeg)", ""):
        st.error(t('Categorie 1 is verplicht: zonder categorie is het boek in de webshop niet te vinden via de categorieën.'))
    else:
        if chosen_publisher_option == NEW_PUBLISHER_SENTINEL and publisher.strip():
            add_known_publisher(publisher)
        # De categorieën staan in een fragment; hun waarde lezen we dus uit de sessie.
        _c1_label = st.session_state.get(k("category1"), "(leeg)")
        category1 = CAT1_VALUES[CAT1_LABELS.index(_c1_label)] if _c1_label in CAT1_LABELS else ""
        if category1 in CATEGORY2_OPTIONS:
            _c2_options = CATEGORY2_OPTIONS[category1]
            _c2_label = st.session_state.get(k(f"category2_dd_{category1}"), _c2_options[0][1])
            category2 = next((value for value, label in _c2_options if label == _c2_label), _c2_options[0][0])
        else:
            category2 = st.session_state.get(k("category2_txt"), "")
        if _bijz_state is not None:
            short_description = finalize_bijz(_bijz_state)
            long_description = finalize_long(_bijz_state, long_description)
        # Pagina's en vorm staan vaak pas nu in Bijzonderheden (zelf ingevuld): is er nog geen gewicht, of was het een schatting,
        # dan wordt het nu (opnieuw) geschat. Vraagt het gewicht een hogere verzendklasse, dan gaan de verzendkosten omhoog.
        _save_weight = int(weight_g) if weight_g else None
        _save_est = _weight_is_estimate
        if not weight_g or _weight_is_estimate:
            _pg, _kd = parse_pages_binding(short_description, None)
            _e = estimate_weight_g(_pg, _kd, big=float(shipping_cost) > SHIPPING_BRIEFPOST + 0.005)
            if _e:
                _save_weight, _save_est = _e, True
        _wc = shipping_cost_for_class(shipping_class_for_weight(_save_weight), SHIPPING_BRIEFPOST, SHIPPING_PAKKETPOST)
        if _wc is not None and float(shipping_cost) < float(_wc):
            shipping_cost = float(_wc)
        temp_id = create_new_book_draft(
            {
                "title": title,
                "author": author,
                "publisher": publisher,
                "price": price,
                "shipping_cost": shipping_cost,
                "shipping_cost_bol": shipping_cost_bol,
                "amount": int(amount),
                "ean": ean,
                "location": location,
                "category1": category1,
                "category2": category2,
                "category3": category3,
                "language": language,
                "weight_g": _save_weight,
                "weight_estimated": True if _save_est else (False if _save_weight else None),
                "short_description": short_description,
                "long_description": long_description,
                "push_enabled": push_enabled_choice == "Push naar de webshop, Boekwinkeltjes en eventueel Bol",
                "length_cm": st.session_state.get(k("length_cm")),
                "width_cm": st.session_state.get(k("width_cm")),
                "thickness_cm": st.session_state.get(k("thickness_cm")),
            },
            user_short_name=current_user_short_name(),
        )

        _front_image, _other_images, all_images, _external = collect_images()
        if all_images:
            # De gekozen hoofdfoto vooraan: de volgorde bepaalt wat Boekwinkeltjes als eerste krijgt.
            images_to_save = order_main_first(
                [{"data": img["data"], "content_type": img["content_type"], "web_extra": bool(img.get("web_extra"))} for img in all_images],
                0,
            )
            save_uploaded_images(temp_id, images_to_save)

        load_books.clear([temp_id])

        # Volgend, gegarandeerd leeg formulier: de versie omhoog zodat elk veld
        # (behalve Locatie) een verse widget krijgt
        st.session_state.pop("new_book_prefilled_isbn", None)
        st.session_state.pop("new_book_prefilled_lang", None)
        st.session_state.pop("new_book_existing_for", None)
        st.session_state["new_book_form_version"] = v + 1

        if push_enabled_choice == "Push naar de webshop, Boekwinkeltjes en eventueel Bol":
            _regels = [t('✅ "{0}" is opgeslagen (tijdelijk id {1}) en komt online:', title, temp_id)]
            if not isbn_present or bol_unsuitable:
                _regels.append("- " + t("Op Boekwinkeltjes: bij de eerstvolgende synchronisatie."))
                _regels.append("- " + (t("Niet bij Bol want er is geen ISBN.") if not isbn_present
                                       else t("Niet bij Bol want het boek is daarvoor ongeschikt.")))
            else:
                _regels.append("- " + t("Op Boekwinkeltjes, Bol en Bol Tweedekans: bij de eerstvolgende synchronisatie."))
            _regels.append("- " + t("Op de webshop: aan het einde van de komende nacht."))
            st.session_state["new_book_success_msg"] = "\n".join(_regels)
        elif not is_admin:
            st.session_state["new_book_success_msg"] = t(
                '✅ "{0}" is opgeslagen (tijdelijk id {1}) en komt gefaseerd online nadat het boek in de opslag ligt en door de beheerder is vrijgegeven.',
                title, temp_id,
            )
        else:
            st.session_state["new_book_success_msg"] = t(
                '✅ "{0}" is lokaal opgeslagen (tijdelijk id {1}) met \'Geen push\' — dit boek wordt niet naar Boekwinkeltjes gestuurd totdat je dat aanpast.',
                title, temp_id,
            )
        st.rerun()
