"""
pages/11_Backup_bekijken.py — Een back-up (zip uit Dropbox, of losse CSV-bestanden) inzien en vergelijken met de
huidige database. De bestanden worden alleen in het geheugen gelezen en nergens opgeslagen.
"""

import hashlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from backup_view import (
    BackupReadError,
    COMPARE_BOOK_FIELDS,
    add_titles,
    compare_books,
    compare_kaarten,
    compare_meldingen,
    compare_orders,
    read_backup,
    read_backup_extra,
    search_frame,
)
import bw_live
import kaarten_db as K
import requests
from common import (
    FIELD_LABELS,
    _get_secret,
    format_order_datetime,
    format_order_status,
    format_payment_status,
    load_books,
    load_orders,
    render_logo,
    require_login,
    shipping_format_label,
)

st.set_page_config(page_title="Back-up bekijken", page_icon="💾", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
require_login()
st.title("💾 Back-up bekijken")
st.caption(
    "Open de dagelijkse back-up (de zip uit Dropbox, of de losse CSV-bestanden) en zoek erin, of vergelijk hem met "
    "de huidige database. De bestanden worden alleen hier gelezen en nergens opgeslagen. Let op: de bestellingen "
    "bevatten gegevens van kopers en de aanmeldingen e-mailadressen van bezoekers."
)

ORDER_LABELS = {
    "id": "Ordernummer", "order_date": "Datum", "status": "Status", "online_payment_status": "Betaling",
    "platform": "Platform", "book_id": "Boeknummer", "book_title": "Titel", "book_author": "Auteur",
    "book_price": "Prijs", "book_shipping_cost": "Verzendkosten", "book_ean": "ISBN", "buyer_name": "Koper",
    "buyer_email": "E-mail", "buyer_phone": "Telefoon", "buyer_street": "Straat", "buyer_number": "Nummer",
    "buyer_zip_code": "Postcode", "buyer_city": "Plaats", "buyer_country": "Land", "buyer_company": "Bedrijf",
    "note": "Opmerking",
}
BOOK_LABELS = {"id": "Boeknummer", "book_number": "Intern nummer", "queued": "Wachtrij",
               "pending_push": "Wacht op verzenden", "pending_create": "Nog aan te maken", **FIELD_LABELS}
BOOK_DEFAULT_COLUMNS = ["id", "title", "author", "location", "amount", "price", "shipping_cost", "shipping_format",
                        "ean"]
ORDER_DEFAULT_COLUMNS = ["id", "order_date", "status", "online_payment_status", "platform", "book_title", "buyer_name",
                         "book_price", "book_shipping_cost"]

uploaded = st.file_uploader(
    "Back-up kiezen (zip, of de CSV-bestanden van boeken en bestellingen)",
    type=["zip", "csv"],
    accept_multiple_files=True,
)
if not uploaded:
    st.info("Kies hierboven een back-upbestand. Je vindt ze in 'Dropbox\\Apps\\Boekbeheer-backup\\back-ups'.")
    st.stop()

try:
    backup_books, backup_orders, info = read_backup([(f.name, f.getvalue()) for f in uploaded])
except BackupReadError as e:
    st.error(str(e))
    st.stop()

extra = read_backup_extra([(f.name, f.getvalue()) for f in uploaded])
backup_kaarten, backup_meldingen = extra["kaarten"], extra["meldingen"]

date_text = f" van {info['date']}" if info.get("date") else ""
st.success(
    f"Back-up{date_text} gelezen: "
    f"{0 if backup_books is None else len(backup_books)} boeken, "
    f"{0 if backup_orders is None else len(backup_orders)} bestellingen, "
    f"{'geen' if backup_kaarten is None else len(backup_kaarten)} ansichtkaarten, "
    f"{'geen' if backup_meldingen is None else len(backup_meldingen)} aanmeldingen."
)
if backup_kaarten is None or backup_meldingen is None:
    st.caption(
        "Ontbreekt iets? Back-ups van vóór de uitbreiding bevatten geen ansichtkaarten, en de aanmeldingen staan er alleen in "
        "als de sleutel WEBSHOP_DATA_KEY bij de back-up is ingesteld. De scans zelf zitten nooit in deze back-up, alleen hun "
        "grootte en controlegetal; de scans staan in de database en dus in de dagelijkse back-up van Supabase."
    )


def _pretty_books(frame):
    out = frame.copy()
    if "shipping_format" in out.columns:
        out["shipping_format"] = [shipping_format_label(None if pd.isna(v) else int(v)) for v in out["shipping_format"]]
    return out


tab_books, tab_orders, tab_compare, tab_bw, tab_kaarten, tab_meld = st.tabs(
    ["Boeken", "Bestellingen", "Vergelijken met app nu", "Vergelijken met BW nu", "Ansichtkaarten", "Aanmeldingen"])

with tab_books:
    if backup_books is None:
        st.info("Geen boekenbestand in deze back-up.")
    else:
        col1, col2 = st.columns([3, 1])
        query = col1.text_input("Zoeken (titel, auteur, ISBN, locatie of boeknummer)", key="bk_q")
        stock = col2.selectbox("Voorraad", ["Alle", "Op voorraad", "Uitverkocht"], key="bk_stock")
        shown = backup_books
        if stock == "Op voorraad":
            shown = shown[shown["amount"].fillna(0) > 0]
        elif stock == "Uitverkocht":
            shown = shown[shown["amount"].fillna(0) <= 0]
        shown = search_frame(shown, query, ["id", "title", "author", "ean", "location"])
        columns = st.multiselect(
            "Kolommen", list(backup_books.columns),
            default=[c for c in BOOK_DEFAULT_COLUMNS if c in backup_books.columns],
            format_func=lambda c: BOOK_LABELS.get(c, c), key="bk_cols",
        )
        st.caption(f"{len(shown)} van {len(backup_books)} boeken")
        table = _pretty_books(shown)[columns].rename(columns=BOOK_LABELS)
        st.dataframe(table, hide_index=True, width="stretch")
        pick = st.number_input("Alle gegevens van boeknummer", min_value=0, step=1, value=0, key="bk_pick")
        if pick:
            row = backup_books[backup_books["id"] == pick]
            if row.empty:
                st.warning(f"Boek {pick} staat niet in deze back-up.")
            else:
                detail = _pretty_books(row).iloc[0]
                st.dataframe(
                    pd.DataFrame({"Veld": [BOOK_LABELS.get(c, c) for c in detail.index],
                                  "Waarde": ["" if pd.isna(v) else str(v) for v in detail.values]}),
                    hide_index=True, width="stretch",
                )

with tab_orders:
    if backup_orders is None:
        st.info("Geen bestellingenbestand in deze back-up.")
    else:
        col1, col2 = st.columns([3, 1])
        query = col1.text_input("Zoeken (koper, titel, e-mail, plaats of ordernummer)", key="or_q")
        statuses = sorted(backup_orders["status"].dropna().unique()) if "status" in backup_orders.columns else []
        chosen = col2.multiselect("Status", statuses, format_func=format_order_status, key="or_status")
        shown = backup_orders
        if chosen:
            shown = shown[shown["status"].isin(chosen)]
        shown = search_frame(shown, query, ["id", "buyer_name", "book_title", "buyer_email", "buyer_city", "book_ean"])
        columns = st.multiselect(
            "Kolommen", list(backup_orders.columns),
            default=[c for c in ORDER_DEFAULT_COLUMNS if c in backup_orders.columns],
            format_func=lambda c: ORDER_LABELS.get(c, c), key="or_cols",
        )
        st.caption(f"{len(shown)} van {len(backup_orders)} bestellingen")
        table = shown[columns].copy()
        if "order_date" in table.columns:
            table["order_date"] = table["order_date"].map(format_order_datetime)
        if "status" in table.columns:
            table["status"] = table["status"].map(format_order_status)
        if "online_payment_status" in table.columns:
            table["online_payment_status"] = table["online_payment_status"].map(format_payment_status)
        st.dataframe(table.rename(columns=ORDER_LABELS), hide_index=True, width="stretch")

with tab_compare:
    st.write(
        "Legt de back-up naast wat er nu in de database van de app staat. Zo zie je wat er sinds de back-up is veranderd, "
        "bijvoorbeeld na een herstel bij Boekwinkeltjes."
    )
    if st.button("Huidige database opnieuw laden"):
        load_books.clear()
        load_orders.clear()
    if backup_books is None:
        st.info("Geen boekenbestand in deze back-up.")
    else:
        now_books = load_books(full=True)
        only_backup, only_now, diffs = compare_books(backup_books, now_books)
        diffs = add_titles(diffs, backup_books, now_books)
        changed_books = diffs["id"].nunique() if not diffs.empty else 0
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Boeken in back-up", len(backup_books))
        m2.metric("Boeken nu", len(now_books[now_books["id"] > 0]))
        m3.metric("Alleen in back-up", len(only_backup))
        m4.metric("Alleen nu", len(only_now))
        st.metric("Boeken met een verschil", changed_books)
        if diffs.empty:
            st.success("Geen verschillen in de vergeleken velden.")
        else:
            counts = diffs.groupby("veld")["id"].nunique().rename("Boeken").reset_index()
            counts["Veld"] = counts["veld"].map(lambda f: BOOK_LABELS.get(f, f))
            st.dataframe(counts[["Veld", "Boeken"]].sort_values("Boeken", ascending=False), hide_index=True)
            field_choice = st.multiselect(
                "Alleen deze velden tonen", COMPARE_BOOK_FIELDS, format_func=lambda f: BOOK_LABELS.get(f, f),
                key="cmp_fields",
            )
            shown = diffs[diffs["veld"].isin(field_choice)] if field_choice else diffs
            shown = shown.assign(veld=shown["veld"].map(lambda f: BOOK_LABELS.get(f, f)))
            shown = shown.rename(columns={"id": "Boeknummer", "titel": "Titel", "veld": "Veld",
                                          "back-up": "In back-up", "nu": "Nu"})
            st.caption(f"{len(shown)} verschillen")
            st.dataframe(shown, hide_index=True, width="stretch")
            st.download_button("Verschillen downloaden (CSV)", shown.to_csv(index=False, sep=";").encode("utf-8-sig"),
                               file_name="verschillen_boeken.csv", mime="text/csv")
        with st.expander("Boeken die alleen in de back-up of alleen nu bestaan"):
            titles_b = dict(zip(backup_books["id"], backup_books["title"]))
            titles_n = dict(zip(now_books["id"], now_books["title"]))
            st.write(f"Alleen in de back-up ({len(only_backup)}):")
            st.dataframe(pd.DataFrame({"Boeknummer": only_backup, "Titel": [titles_b.get(i, "") for i in only_backup]}),
                         hide_index=True, width="stretch")
            st.write(f"Alleen nu ({len(only_now)}):")
            st.dataframe(pd.DataFrame({"Boeknummer": only_now, "Titel": [titles_n.get(i, "") for i in only_now]}),
                         hide_index=True, width="stretch")
    if backup_orders is not None:
        st.divider()
        st.subheader("Bestellingen")
        now_orders = load_orders(include_tests=True, full=True)
        o_only_b, o_only_n, o_diffs = compare_orders(backup_orders, now_orders)
        c1, c2, c3 = st.columns(3)
        c1.metric("Alleen in back-up", len(o_only_b))
        c2.metric("Alleen nu (nieuwer dan de back-up)", len(o_only_n))
        c3.metric("Bestellingen met een verschil", o_diffs["id"].nunique() if not o_diffs.empty else 0)
        if not o_diffs.empty:
            o_show = o_diffs.assign(veld=o_diffs["veld"].map(lambda f: ORDER_LABELS.get(f, f)))
            st.dataframe(o_show.rename(columns={"id": "Ordernummer", "veld": "Veld", "back-up": "In back-up",
                                                "nu": "Nu"}), hide_index=True, width="stretch")
        if o_only_b:
            st.warning(
                f"{len(o_only_b)} bestellingen staan wel in de back-up maar niet meer in de database. "
                "Controleer die: ze kunnen door een herstel zijn verdwenen."
            )


with tab_bw:
    st.write(
        "Haalt de stand van Boekwinkeltjes zelf op (alleen lezen) en legt die naast de app of de back-up. Er wordt "
        "niets in onze database veranderd en niets naar Boekwinkeltjes gestuurd. Zo zie je wat er bij Boekwinkeltjes "
        "staat, bijvoorbeeld na een herstel, voordat je de sync weer aanzet."
    )
    api_key = _get_secret(f"BOEKWINKELTJES_API_KEY_{(_get_secret('BOEKWINKELTJES_ENV') or 'sandbox').strip().upper()}")
    api_env = _get_secret("BOEKWINKELTJES_ENV") or "sandbox"
    if not api_key:
        st.info(
            "Voor deze vergelijking is de API-sleutel van Boekwinkeltjes nodig in de secrets van het dashboard: "
            "BOEKWINKELTJES_ENV (live) en BOEKWINKELTJES_API_KEY_LIVE. Die staan nu alleen bij GitHub."
        )
    else:
        with_orders = st.checkbox("Ook de bestellingen ophalen", value=True, key="bw_with_orders")
        if st.button("Stand van Boekwinkeltjes ophalen", key="bw_fetch"):
            try:
                with st.spinner("Bezig met ophalen bij Boekwinkeltjes (duurt even)..."):
                    base = bw_live.base_url_for(api_env)
                    st.session_state["bw_books"] = bw_live.books_to_frame(bw_live.fetch_books(api_key, base))
                    st.session_state["bw_orders"] = (
                        bw_live.orders_to_frame(bw_live.fetch_orders(api_key, base)) if with_orders else None
                    )
                    st.session_state["bw_fetched_at"] = pd.Timestamp.now(tz="Europe/Amsterdam").strftime("%d-%m-%Y %H:%M:%S")
            except bw_live.BWLiveError as e:
                st.error(str(e))
        bw_books = st.session_state.get("bw_books")
        if bw_books is None:
            st.caption("Nog niet opgehaald.")
        else:
            st.success(f"Stand van {st.session_state.get('bw_fetched_at')}: {len(bw_books)} boeken bij Boekwinkeltjes.")
            source = st.radio("Vergelijken met", ["App nu (database)", "De geopende back-up"], horizontal=True,
                              key="bw_source")
            if source == "App nu (database)":
                left_books, left_orders, left_name = load_books(full=True), load_orders(include_tests=True, full=True), "App"
            else:
                left_books, left_orders, left_name = backup_books, backup_orders, "Back-up"
            if left_books is None:
                st.info("Geen boekenbestand in deze back-up.")
            else:
                only_left, only_bw, diffs = compare_books(left_books, bw_books)
                diffs = add_titles(diffs, left_books, bw_books)
                m1, m2, m3, m4 = st.columns(4)
                m1.metric(f"Boeken in {left_name.lower()}", int((pd.to_numeric(left_books["id"]) > 0).sum()))
                m2.metric("Boeken bij Boekwinkeltjes", len(bw_books))
                m3.metric(f"Alleen in {left_name.lower()}", len(only_left))
                m4.metric("Alleen bij Boekwinkeltjes", len(only_bw))
                st.caption(
                    f"'Alleen in {left_name.lower()}' zijn boeken die Boekwinkeltjes niet (meer) toont: uitverkocht, "
                    "verwijderd, of door het herstel verdwenen."
                )
                st.metric("Boeken met een verschil", diffs["id"].nunique() if not diffs.empty else 0)
                if diffs.empty:
                    st.success("Geen verschillen in de vergeleken velden.")
                else:
                    counts = diffs.groupby("veld")["id"].nunique().rename("Boeken").reset_index()
                    counts["Veld"] = counts["veld"].map(lambda f: BOOK_LABELS.get(f, f))
                    st.dataframe(counts[["Veld", "Boeken"]].sort_values("Boeken", ascending=False), hide_index=True)
                    field_choice = st.multiselect(
                        "Alleen deze velden tonen", COMPARE_BOOK_FIELDS, format_func=lambda f: BOOK_LABELS.get(f, f),
                        key="bw_fields",
                    )
                    shown = diffs[diffs["veld"].isin(field_choice)] if field_choice else diffs
                    shown = shown.assign(veld=shown["veld"].map(lambda f: BOOK_LABELS.get(f, f))).rename(
                        columns={"id": "Boeknummer", "titel": "Titel", "veld": "Veld", "back-up": left_name,
                                 "nu": "Boekwinkeltjes"})
                    st.caption(f"{len(shown)} verschillen")
                    st.dataframe(shown, hide_index=True, width="stretch")
                    st.download_button("Verschillen downloaden (CSV)",
                                       shown.to_csv(index=False, sep=";").encode("utf-8-sig"),
                                       file_name="verschillen_boekwinkeltjes.csv", mime="text/csv", key="bw_dl")
            bw_orders = st.session_state.get("bw_orders")
            if bw_orders is not None and left_orders is not None:
                st.divider()
                st.subheader("Bestellingen")
                o_left, o_bw, o_diffs = compare_orders(left_orders, bw_orders)
                c1, c2, c3 = st.columns(3)
                c1.metric(f"Alleen in {left_name.lower()}", len(o_left))
                c2.metric("Alleen bij Boekwinkeltjes", len(o_bw))
                c3.metric("Bestellingen met een verschil", o_diffs["id"].nunique() if not o_diffs.empty else 0)
                if o_left:
                    st.warning(
                        f"{len(o_left)} bestellingen staan wel in de {left_name.lower()} maar niet bij Boekwinkeltjes. "
                        "Controleer die: ze kunnen door een herstel zijn verdwenen."
                    )
                if not o_diffs.empty:
                    o_show = o_diffs.assign(veld=o_diffs["veld"].map(lambda f: ORDER_LABELS.get(f, f)))
                    st.dataframe(o_show.rename(columns={"id": "Ordernummer", "veld": "Veld", "back-up": left_name,
                                                        "nu": "Boekwinkeltjes"}), hide_index=True, width="stretch")


with tab_kaarten:
    if backup_kaarten is None:
        st.info("Geen ansichtkaarten in deze back-up (oudere back-ups hebben ze niet).")
    else:
        col1, col2 = st.columns([3, 1])
        query = col1.text_input("Zoeken (kaartnummer, titel, locatie of opmerking)", key="kk_q")
        stock = col2.selectbox("Voorraad", ["Alle", "Op voorraad", "Uitverkocht"], key="kk_stock")
        shown = backup_kaarten
        if stock == "Op voorraad":
            shown = shown[shown["amount"].fillna(0) > 0]
        elif stock == "Uitverkocht":
            shown = shown[shown["amount"].fillna(0) <= 0]
        shown = search_frame(shown, query, ["kaartnummer", "titel", "locatie", "opmerking"])
        scan_cols = [c for c in backup_kaarten.columns if "_scan_" in c]
        default_cols = [c for c in ["kaartnummer", "titel", "provincie", "plaats_id", "periode", "prijs", "amount", "locatie"]
                        if c in backup_kaarten.columns]
        columns = st.multiselect("Kolommen", list(backup_kaarten.columns), default=default_cols, key="kk_cols")
        st.caption(f"{len(shown)} van {len(backup_kaarten)} kaarten. 'plaats_id' verwijst naar de tabel kaart_plaatsen "
                   f"(ook in de back-up). De scans staan er niet in; wel hun grootte en controlegetal.")
        st.dataframe(shown[columns], hide_index=True, width="stretch")
        if "voorkant_scan_bytes" in backup_kaarten.columns:
            zonder = backup_kaarten[pd.to_numeric(backup_kaarten["voorkant_scan_bytes"], errors="coerce").fillna(0) == 0]
            if len(zonder):
                st.warning(f"{len(zonder)} kaarten hadden op de back-updatum geen voorkantscan.")

        st.divider()
        st.subheader("Vergelijken met de database nu")
        st.caption("Vergelijkt ook de scans (via het controlegetal). Dit leest alle scans op de server door en kan even duren.")
        if st.button("Kaarten vergelijken met nu", key="kk_cmp"):
            with st.spinner("Bezig met vergelijken..."):
                st.session_state["kk_now"] = [dict(r) for r in K.kaarten_voor_vergelijking()]
        now_kaarten = st.session_state.get("kk_now")
        if now_kaarten is not None:
            only_b, only_n, diffs = compare_kaarten(backup_kaarten, now_kaarten)
            m1, m2, m3, m4 = st.columns(4)
            m1.metric("Kaarten in back-up", len(backup_kaarten))
            m2.metric("Kaarten nu", len(now_kaarten))
            m3.metric("Alleen in back-up", len(only_b))
            m4.metric("Alleen nu", len(only_n))
            if only_b:
                st.warning(f"{len(only_b)} kaarten staan wel in de back-up maar niet meer in de database. Controleer die: "
                           "ze kunnen per ongeluk zijn verwijderd.")
                titels = dict(zip(backup_kaarten["kaartnummer"].astype(str), backup_kaarten.get("titel", "")))
                st.dataframe(pd.DataFrame({"Kaartnummer": only_b, "Titel": [titels.get(k, "") for k in only_b]}),
                             hide_index=True, width="stretch")
            if diffs.empty:
                st.success("Geen verschillen in de vergeleken velden.")
            else:
                st.caption(f"{diffs['kaartnummer'].nunique()} kaarten met een verschil, {len(diffs)} verschillen "
                           "(voorkant_scan_md5 of achterkant_scan_md5 anders = de scan is gewijzigd).")
                st.dataframe(diffs.rename(columns={"kaartnummer": "Kaartnummer", "veld": "Veld", "back-up": "In back-up",
                                                   "nu": "Nu"}), hide_index=True, width="stretch")
                st.download_button("Verschillen downloaden (CSV)", diffs.to_csv(index=False, sep=";").encode("utf-8-sig"),
                                   file_name="verschillen_kaarten.csv", mime="text/csv", key="kk_dl")
    other = extra["tabellen"]
    other = {k: v for k, v in other.items() if k != "kaarten"}
    if other:
        st.divider()
        st.subheader("Andere tabellen van de ansichtkaarten")
        name = st.selectbox("Tabel", sorted(other), key="kk_tab")
        st.caption(f"{len(other[name])} rijen")
        st.dataframe(other[name], hide_index=True, width="stretch")


def _tijd(ts):
    try:
        return datetime.fromtimestamp(int(float(ts)), ZoneInfo("Europe/Amsterdam")).strftime("%d-%m-%Y %H:%M") if str(ts).strip() else ""
    except (ValueError, TypeError, OverflowError):
        return ""


with tab_meld:
    if backup_meldingen is None:
        st.info("Geen aanmeldingen in deze back-up. Ze komen er alleen in als de sleutel WEBSHOP_DATA_KEY en WEBSHOP_BASE_URL "
                "bij de dagelijkse back-up (GitHub) zijn ingesteld.")
    else:
        st.write("Bezoekers van kaarten.severein.nl die een mail willen bij nieuwe kaarten van een plaats. Persoonsgegevens: "
                 "ga er zorgvuldig mee om en bewaar deze lijst nergens anders.")
        query = st.text_input("Zoeken (e-mail of plaats)", key="ml_q")
        shown = search_frame(backup_meldingen, query, ["email", "plaats"])
        table = shown.copy()
        for col in ("aangemeld_op", "bevestigd_op", "laatste_mail"):
            if col in table.columns:
                table[col] = table[col].map(_tijd)
        if "omgeving" in table.columns:
            table["omgeving"] = table["omgeving"].map(lambda v: "ja" if str(v).strip() in ("1", "True", "true") else "nee")
        labels = {"email": "E-mail", "plaats": "Plaats", "omgeving": "Ook plaatsen vlakbij", "aangemeld_op": "Aangemeld",
                  "bevestigd_op": "Bevestigd", "laatste_mail": "Laatste mail"}
        n_bev = int((backup_meldingen.get("bevestigd_op", pd.Series(dtype=str)).astype(str).str.strip() != "").sum())
        st.caption(f"{len(shown)} van {len(backup_meldingen)} aanmeldingen, waarvan {n_bev} bevestigd.")
        st.dataframe(table.drop(columns=["id"], errors="ignore").rename(columns=labels), hide_index=True, width="stretch")

        st.divider()
        st.subheader("Vergelijken met de aanmeldingen nu")
        _key = (_get_secret("WEBSHOP_DATA_KEY") or "").strip()
        _base = ((_get_secret("WEBSHOP_BASE_URL") or "https://severein.nl").strip()).rstrip("/")
        if not _key:
            st.info("Hiervoor is WEBSHOP_DATA_KEY nodig in de secrets van Streamlit (zoals bij Gebruikersbeheer).")
        elif st.button("Aanmeldingen vergelijken met nu", key="ml_cmp"):
            try:
                tok = hashlib.sha256(("melding|" + _key).encode()).hexdigest()
                d = requests.post(_base + "/melding.php", data={"t": tok, "a": "lijst"}, timeout=30).json()
                if not d.get("ok"):
                    raise RuntimeError("geen ok")
                st.session_state["ml_now"] = d["rijen"]
            except Exception:
                st.error("De aanmeldingen konden niet worden opgehaald. Staat melding.php op de server en klopt WEBSHOP_DATA_KEY?")
        now_m = st.session_state.get("ml_now")
        if now_m is not None:
            only_b, only_n = compare_meldingen(backup_meldingen, now_m)
            c1, c2 = st.columns(2)
            c1.metric("Alleen in back-up", len(only_b))
            c2.metric("Alleen nu (nieuwer dan de back-up)", len(only_n))
            if only_b:
                st.warning(f"{len(only_b)} aanmeldingen staan in de back-up maar niet meer op de server. Dat is normaal als iemand "
                           "zich heeft afgemeld of als je een adres hebt gewist; anders zijn ze verdwenen. Terugzetten kan alleen "
                           "als de persoon zich opnieuw aanmeldt: een afgemeld adres mag niet zomaar worden teruggezet.")
                st.dataframe(pd.DataFrame(only_b, columns=["E-mail", "Plaats"]), hide_index=True, width="stretch")
