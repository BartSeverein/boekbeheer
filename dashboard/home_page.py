"""
home_page.py — Boekwinkeltjes-dashboard (de overzichtspagina 'Home').

Het menu en de paginavolgorde staan in Home.py (de startpagina van de app, die alleen het menu opbouwt);
de losse pagina's staan in de map pages/.
"""

import datetime as dt
import time

import plotly.express as px
import plotly.graph_objects as go
import psycopg2
import pandas as pd
import streamlit as st
from i18n import category_label, t, tdf, tlog
from pathlib import Path

from common import (
    get_db_url,
    load_books,
    count_books_without_shipping_format,
    get_queued_books,
    queued_counts,
    get_books_awaiting_admin,
    render_books_added_admin_chart,
    get_users_with_stats,
    current_user_short_name,
    load_orders,
    load_revenue_history,
    load_sales_history,
    format_price,
    format_order_status,
    format_datetime_nl,
    format_order_datetime,
    AMSTERDAM_TZ,
    cron_status_label,
    failed_cron_jobs,
    get_cron_job_status,
    get_github_token_expiry,
    github_token_banner,
    format_isbn,
    trigger_github_workflow,
    render_logo,
    require_login,
    get_database_size_mb,
    get_largest_objects,
    get_search_console_data,
    get_search_console_queries,
    get_github_workflow_runs,
    github_run_for_cron_job,
    github_run_label,
    github_run_duration_label,
    get_mollie_payments,
    WEBSHOP_FIRST_REAL_ORDER,
    GSC_PERIODS,
    get_bol_condition_rows,
    get_weekly_stock_snapshots,
    get_current_stock_snapshot,
    bol_condition_counts,
    BOL_CONDITION_ORDER,
)

st.set_page_config(page_title="Boek- en kaartbeheersysteem", page_icon="📚", layout="wide")

# Kleurbolletje voor de kolom "Met": Boekwinkeltjes geel, Bol blauw, eigen webshop paars.
PLATFORM_EMOJI = {"BW": "🟡", "Bol": "🔵", "Webshop": "🟣"}
# Laatste orders: kolom 'Met' houdt de kolom smal, dus korte namen ('WS' = Webshop); kaarten hebben een eigen, lichter paars blokje
LAATSTE_ORDERS_WEBSHOP = {"boeken": "🟣Webshop, boek", "kaarten": "🟪Webshop, kaart"}

render_logo(Path(__file__).parent / "assets" / "logo_mail.png")
current_user = require_login()
# Omzetcijfers en betalingen zijn alleen voor beheerders (Gebruikersbeheer); zonder gebruikers (opstartfase) is alles zichtbaar.
can_see_finance = current_user is None or current_user.get("role") == "beheerder"

st.title(t('📚 Boek- en kaartbeheersysteem'))

books, orders = load_books(), load_orders()

# Zonder verzendformaat kan Boekwinkeltjes een boek niet verkopen: laat zien als er boeken zijn die dat nog missen.
try:
    _missing_format = count_books_without_shipping_format(books)
    if _missing_format:
        st.warning(
            t("⚠️ {0} boek heeft nog geen verzendformaat bij Boekwinkeltjes en kan daar niet worden verkocht. "
              "Zie de workflow 'Verzendformaat vullen (eenmalig)' in GitHub Actions.", _missing_format)
            if _missing_format == 1 else
            t("⚠️ {0} boeken hebben nog geen verzendformaat bij Boekwinkeltjes en kunnen daar niet worden verkocht. "
              "Zie de workflow 'Verzendformaat vullen (eenmalig)' in GitHub Actions.", _missing_format)
        )
except Exception:
    pass  # een hulpmelding mag Home nooit laten crashen


def _poll_sync_completion(timeout_seconds=360, quiet_seconds=6):
    """
    Peilt de sync_log-tabel na het starten van een GitHub Action: laat zien zodra
    er nieuwe regels verschijnen, en meldt 'voltooid' zodra het een tijdje stil is
    gebleven (geen exacte voortgangsbalk — de app ziet niet wat er op GitHub
    zelf gebeurt, alleen wat er uiteindelijk in de log wordt bijgeschreven).
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(MAX(id), 0) FROM sync_log")
            start_id = cur.fetchone()[0]
    finally:
        conn.close()

    placeholder = st.empty()
    placeholder.info(t('Sync gestart, wachten op de eerste update...'))
    start_time = time.time()
    last_new_row_time = None
    latest_detail = None
    seen_any = False

    while time.time() - start_time < timeout_seconds:
        conn = psycopg2.connect(get_db_url())
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, detail FROM sync_log WHERE id > %(id)s ORDER BY id ASC",
                    {"id": start_id},
                )
                rows = cur.fetchall()
        finally:
            conn.close()

        if rows:
            seen_any = True
            start_id = rows[-1][0]
            latest_detail = rows[-1][1]
            last_new_row_time = time.time()
            placeholder.info(t('Bezig... laatste update: {0}', tlog(latest_detail)))
        elif seen_any and last_new_row_time and (time.time() - last_new_row_time) > quiet_seconds:
            placeholder.success(t('Sync voltooid. Laatste update: {0}', tlog(latest_detail)))
            load_books.clear()
            load_orders.clear()
            return

        time.sleep(2)

    placeholder.warning(
        t("Nog niet klaar na een paar minuten — controleer 'Laatste sync-runs' hieronder.")
    )


btn_col1, btn_col2, btn_col3, _spacer = st.columns([1, 1, 1, 4])

with btn_col1:
    if st.button(t('🔄 Ververs data')):
        st.cache_data.clear()
        load_books.clear()
        st.rerun()

with btn_col2:
    if st.button(t('📚 Sync boeken nu')):
        ok, msg = trigger_github_workflow("sync.yml")
        if ok:
            _poll_sync_completion()
        else:
            st.error(msg)

with btn_col3:
    if st.button(t('🖼️ Sync afbeeldingen nu')):
        ok, msg = trigger_github_workflow("sync-images.yml")
        if ok:
            _poll_sync_completion()
        else:
            st.error(msg)


# ---------- Kerncijfers ----------

# Boeken in de wachtrij (na bulk-import, nog niet handmatig gecontroleerd) horen
# nog niet mee te tellen in het gewone overzicht.
queued_mask = books["queued"].fillna(False).astype(bool) if not books.empty else pd.Series(dtype=bool)
amount_mask = books["amount"].fillna(0) > 0 if not books.empty else pd.Series(dtype=bool)
visible_books = books[(~queued_mask) & amount_mask] if not books.empty else books
n_queued = int(queued_mask.sum()) if not books.empty else 0

col1, col_total, col_kaart, col3, col4, col5 = st.columns(6)
col1.metric(t('Boekvoorraad'), int(visible_books["amount"].fillna(0).sum()) if not visible_books.empty else 0,
             help=t('Alle boeken in de database die te koop staan (van sommige titels meerdere)'))
# Alle titels in de database die al op Boekwinkeltjes staan, dus ook verkochte boeken (voorraad 0); zonder bulkwachtrij en zonder boeken die nog niet op BW staan.
col_total.metric(t('Boektitels totaal'), int(((~queued_mask) & (books["id"] > 0)).sum()) if not books.empty else 0,
                 help=t('Alle boeken in de database, ook die verkocht zijn en niet meer op voorraad'))
# Kaartvoorraad = alle kaarten met een titel; kaarten zonder titel staan nog in de bulkwachtrij.
try:
    import kaarten_db as _K
    _kt = _K.kaarten_tellingen() if _K.tabellen_aanwezig() else {"met_titel": 0, "zonder_titel": 0}
    _n_kaart, _n_kaart_wacht = int(_kt["met_titel"]), int(_kt["zonder_titel"])
except Exception:
    _n_kaart, _n_kaart_wacht = "–", "–"
col_kaart.metric(t('Kaartvoorraad'), _n_kaart, help=t('Alle ansichtkaarten in de database die te koop staan'))
# Bulkwachtrij: alle boeken die nog moeten worden uitgewerkt / alle kaarten zonder titel.
try:
    _n_queued_mine, _n_queued_total = queued_counts(get_queued_books(), current_user_short_name())
except Exception:
    _n_queued_total = n_queued
col3.metric(t('Bulkwachtrij (boek/kaart)'), f"{_n_queued_total}/{_n_kaart_wacht}")

if can_see_finance:
    # Boeken die gebruikers hebben ingevoerd en gecontroleerd, en nu wachten op vrijgave door de beheerder.
    try:
        _n_release = len(get_books_awaiting_admin())
    except Exception:
        _n_release = "–"
    col4.metric(t('Vrijgeven (ik)'), _n_release)

if not orders.empty:
    seven_days_ago = pd.Timestamp.now() - pd.Timedelta(days=7)
    recent_orders = orders[orders["order_date"] >= seven_days_ago]
    order_platform = recent_orders["platform"].fillna("BW")
    n_orders_bw = int((order_platform == "BW").sum())
    n_orders_bol = int((order_platform == "Bol").sum())
    n_orders_ws = int((order_platform == "Webshop").sum())
else:
    n_orders_bw = 0
    n_orders_bol = 0
    n_orders_ws = 0
col5.metric(t('Orders laatste 7 dagen (BW/Bol/WS)'), f"{n_orders_bw}/{n_orders_bol}/{n_orders_ws} ({n_orders_bw + n_orders_bol + n_orders_ws})")

st.divider()

# ---------- Tabellen ----------

# "Laatste orders" staat vooraan, zodat die bij het openen van Home meteen zichtbaar is
# (dat overzicht toont wat actie vraagt).
orders_tab, books_tab, sync_tab = st.tabs([t("Laatste orders"), t("Laatst toegevoegde boeken"), t("Laatste sync-runs")])

with books_tab:
    if visible_books.empty:
        st.info(t('Geen voorradige boeken gevonden.'))
    else:
        books_sorted = visible_books.copy()
        # Sorteren op id (hoogste eerst) i.p.v. listing_date: het id verandert
        # nooit meer na aanmaak, terwijl listing_date mogelijk meebeweegt bij
        # latere bewerkingen aan het boek.
        # Nieuwe boeken die nog bij Boekwinkeltjes aangemaakt moeten worden hebben een tijdelijk NEGATIEF id (hoe nieuwer, hoe
        # lager). Die horen bovenaan: daarna komen de boeken met een echt id, hoogste eerst.
        books_sorted["_volgorde"] = books_sorted["id"].where(books_sorted["id"] > 0, 10**12 - books_sorted["id"])
        books_sorted = books_sorted.sort_values("_volgorde", ascending=False).drop(columns="_volgorde").reset_index(drop=True)

        # Boeken met voorraad 0 niet tonen in dit overzicht (onbekende/lege
        # voorraad blijft wel zichtbaar, alleen expliciet 0 wordt uitgesloten).
        amount_ok = books_sorted["amount"].isna() | (books_sorted["amount"] != 0)
        books_sorted = books_sorted[amount_ok].reset_index(drop=True)

        book_cols = ["title", "author", "ean", "amount", "price", "category1", "location"]
        books_display = books_sorted[book_cols].copy()
        books_display["price"] = books_display["price"].apply(format_price)
        books_display["ean"] = books_display["ean"].apply(format_isbn)
        books_display["category1"] = books_sorted.apply(
            lambda r: f"{category_label(r['category1'])}, {category_label(r['category2'])}"
            if pd.notna(r["category2"]) and str(r["category2"]).strip()
            else category_label(r["category1"]),
            axis=1,
        )
        books_display = books_display.rename(
            columns={
                "title": "Titel",
                "author": "Auteur",
                "ean": "ISBN",
                "amount": "Aantal",
                "price": "Prijs",
                "category1": "Categorie",
                "location": "Locatie",
            }
        )
        event = st.dataframe(
            tdf(books_display),
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key="books_overview_table",
        )
        st.caption(t('Klik op een rij om de boekdetails te openen. Gesorteerd op laatst toegevoegd; boeken die nog bij Boekwinkeltjes moeten worden aangemaakt staan bovenaan.'))
        selected_rows = event.selection.rows if event and event.selection else []
        if selected_rows:
            selected_book_id = int(books_sorted.iloc[selected_rows[0]]["id"])
            st.session_state["preselect_book_id"] = selected_book_id
            del st.session_state["books_overview_table"]  # voorkomt dat de selectie blijft hangen
            st.switch_page("pages/3_Boekdetails.py")

with orders_tab:
    if orders.empty:
        st.dataframe(tdf(orders), width="stretch")
    else:
        orders_sorted = orders.sort_values(
            "order_date", ascending=False, na_position="last"
        ).reset_index(drop=True)

        orders_sorted["koper"] = orders_sorted["buyer_name"].fillna("").where(
            orders_sorted["buyer_name"].fillna("").str.strip() != "",
            (orders_sorted["buyer_first_name"].fillna("") + " " + orders_sorted["buyer_last_name"].fillna("")).str.strip(),
        )
        _is_kaart = (orders_sorted["platform"] == "Webshop") & (orders_sorted["book_author"] == "Ansichtkaart") \
            if "book_author" in orders_sorted.columns else pd.Series(False, index=orders_sorted.index)
        orders_sorted["platform"] = orders_sorted["platform"].fillna("BW").map(
            lambda p: LAATSTE_ORDERS_WEBSHOP["boeken"] if p == "Webshop" else PLATFORM_EMOJI.get(p, "🔵") + p
        )
        orders_sorted.loc[_is_kaart, "platform"] = LAATSTE_ORDERS_WEBSHOP["kaarten"]

        _locs = books.drop_duplicates("id").set_index("id")["location"] if "location" in books.columns else {}
        orders_sorted["location"] = orders_sorted["book_id"].map(_locs).fillna("") if len(_locs) else ""
        order_cols = ["order_date", "platform", "status", "book_title", "location", "book_ean", "revenue", "koper"]
        orders_display = orders_sorted[order_cols].copy()
        orders_display["order_date"] = orders_display["order_date"].apply(format_order_datetime)
        orders_display["revenue"] = orders_display["revenue"].apply(format_price)
        orders_display["status"] = orders_display["status"].map(format_order_status)
        orders_display["book_ean"] = orders_display["book_ean"].apply(format_isbn)
        orders_display = orders_display.rename(
            columns={
                "order_date": "Besteldatum",
                "platform": "Met",
                "status": "Status",
                "book_title": "Titel",
                "location": "Locatie",
                "book_ean": "ISBN/kaartnr",
                "revenue": "Prijs",
                "koper": "Koper",
            }
        )
        event = st.dataframe(
            tdf(orders_display),
            width="stretch",
            on_select="rerun",
            selection_mode="single-row",
            key="orders_overview_table",
        )
        st.caption(t('Klik op een rij om de orderdetails te openen. Gesorteerd op orderdatum.'))
        selected_rows = event.selection.rows if event and event.selection else []
        if selected_rows:
            selected_order_id = int(orders_sorted.iloc[selected_rows[0]]["id"])
            st.session_state["preselect_order_id"] = selected_order_id
            del st.session_state["orders_overview_table"]
            st.switch_page("pages/5_Orderdetails.py")

with sync_tab:
    conn = psycopg2.connect(get_db_url())
    log = pd.read_sql("SELECT * FROM sync_log ORDER BY run_at DESC LIMIT 20", conn)
    conn.close()
    log["run_at"] = log["run_at"].apply(format_datetime_nl)
    log["trigger"] = log["trigger"].fillna("Handmatig")
    log["platform"] = log["platform"].fillna("BW").map(lambda p: PLATFORM_EMOJI.get(p, "🔵") + p)
    log = log.rename(
        columns={
            "id": "ID",
            "run_at": "Datum en tijd",
            "platform": "Met",
            "trigger": "Type",
            "direction": "Richting",
            "resource": "Bron",
            "status": "Status",
            "detail": "Details",
        }
    )
    log = log[["ID", "Datum en tijd", "Met", "Type", "Richting", "Bron", "Status", "Details"]]
    log["Details"] = log["Details"].apply(tlog)
    st.dataframe(tdf(log), width="stretch")

st.divider()

# ---------- Geplande taken (cron-job.org) ----------

st.subheader(t('Geplande taken'))

# De status van cron-job.org wordt 6 uur onthouden (zijn daglimiet is klein). Deze knop haalt hem nu opnieuw op: dat kost
# één aanroep.
if st.button(t('🔄 Status verversen'), key="refresh_cron_status", help=t('Haalt de actuele status van cron-job.org op (kost één van de 100 aanroepen per dag).')):
    get_cron_job_status.clear()
    get_github_workflow_runs.clear()
    st.rerun()

try:
    # De einddatum van de GitHub-sleutel: verloopt die, dan stoppen alle geplande taken. Een storing hier mag Home niet breken.
    banner_kind, banner_text = github_token_banner(get_github_token_expiry())
    getattr(st, banner_kind)(banner_text)
except Exception:
    st.caption(t('De einddatum van de GitHub-sleutel kon nu niet worden opgevraagd.'))

try:
    # Blokkade door Boekwinkeltjes: de laatste 12 uur gemeld en sindsdien geen geslaagde ophaalactie van boeken.
    _bconn = psycopg2.connect(get_db_url())
    with _bconn.cursor() as _bcur:
        _bcur.execute("SELECT max(run_at) FROM sync_log WHERE resource = 'blokkade' AND run_at > now() - interval '12 hours'")
        _blocked_at = _bcur.fetchone()[0]
        _ok_after = None
        if _blocked_at:
            _bcur.execute("SELECT max(run_at) FROM sync_log WHERE direction = 'pull' AND resource = 'books' AND status = 'ok' AND run_at > %s",
                          (_blocked_at,))
            _ok_after = _bcur.fetchone()[0]
    _bconn.close()
    if _blocked_at and not _ok_after:
        st.error(t('🚫 Boekwinkeltjes weigert onze aanroepen (403 Forbidden van de webserver), laatst gemeld {0}. Waarschijnlijk is het IP-adres van GitHub geblokkeerd. De synchronisatie met Boekwinkeltjes stopt direct tot dit is opgelost; neem contact op met Boekwinkeltjes. Deze melding verdwijnt zodra een ophaalactie weer lukt.', format_datetime_nl(_blocked_at)))
except Exception:
    pass

cron_jobs, cron_error = get_cron_job_status()
if not cron_jobs:
    if cron_error:
        st.info(t('Geen gegevens van cron-job.org beschikbaar: {0}', cron_error))
    else:
        st.info(t('Geen gegevens van cron-job.org beschikbaar (geen taken gevonden).'))
else:
    # --- mislukte taken (begin) ---
    failed_jobs = failed_cron_jobs(cron_jobs)
    if failed_jobs:
        failed_names = ", ".join(job.get("title", "(naamloos)") for job in failed_jobs)
        st.error(
            (t("🚨 {0} geplande taak is mislukt bij de laatste uitvoering: {1}. Open de taak bij cron-job.org en kijk in de "
               "geschiedenis naar de HTTP-code. Deze tabel kan tot 6 uur oud zijn; met de knop hierboven haal je de actuele status op.",
               len(failed_jobs), failed_names)
             if len(failed_jobs) == 1 else
             t("🚨 {0} geplande taken zijn mislukt bij de laatste uitvoering: {1}. Open de taak bij cron-job.org en kijk in de "
               "geschiedenis naar de HTTP-code. Deze tabel kan tot 6 uur oud zijn; met de knop hierboven haal je de actuele status op.",
               len(failed_jobs), failed_names))
        )
        with st.expander(t('Wat betekent de HTTP-code?')):
            st.markdown(
                t('\nAlle taken roepen GitHub aan om een workflow te starten. Bij een HTTP-fout is dit meestal de oorzaak:\n- **401**: de GitHub-sleutel in de kopregel `Authorization` klopt niet, is ingetrokken of vervangen. Let op: `Bearer ` met een spatie ervoor.\n- **403**: de sleutel mist het recht *Actions: Read and write*.\n- **404**: de sleutel heeft geen toegang tot de repository `boekbeheer`, of de URL of bestandsnaam van de workflow klopt niet.\n- **422**: de workflow heeft geen handmatige start, of de gegevens in de body kloppen niet.\n- **429**: te veel aanroepen kort na elkaar.\n                ')
            )
    # --- mislukte taken (einde) ---

    rows = []
    github_failed = []
    for job in cron_jobs:
        last_exec = job.get("lastExecution") or 0
        next_exec = job.get("nextExecution") or 0
        try:
            gh_run, gh_error = github_run_for_cron_job(job)
        except Exception:
            gh_run, gh_error = None, "onbekend"
        if gh_run is not None and gh_run["conclusion"] in ("failure", "timed_out"):
            github_failed.append(job.get("title", "(naamloos)"))
        rows.append(
            {
                "Taak": job.get("title", "(naamloos)"),
                "Laatste run": format_datetime_nl(dt.datetime.fromtimestamp(last_exec, tz=dt.timezone.utc)) if last_exec else "–",
                "Status": cron_status_label(job.get("lastStatus")),
                "Uitkomst bij GitHub": t("⚠️ niet op te halen") if gh_error else github_run_label(gh_run),
                "Duur": "–" if gh_error else github_run_duration_label(gh_run),
                "Volgende run": format_datetime_nl(dt.datetime.fromtimestamp(next_exec, tz=dt.timezone.utc)) if next_exec else "–",
            }
        )
    if github_failed:
        st.error(t('🚨 Bij GitHub is de laatste uitvoering mislukt van: {0}. De aanroep zelf slaagde, maar de taak liep daarna fout. Open GitHub onder Actions voor de foutmelding.', ', '.join(github_failed)))
    st.dataframe(tdf(pd.DataFrame(rows)), width="stretch", hide_index=True)
    st.caption(t("'Status' is of cron-job.org GitHub heeft aangeroepen; 'Uitkomst bij GitHub' en 'Duur' gaan over de taak zelf bij GitHub."))

st.divider()

# Blauwtinten voor de taarten Boeken per conditie, Boeken per taal en Orders per status: van licht (#83C9FF) naar donker
# (#00386C), gelijkmatig verdeeld; bij taal en status hoe hoger de waarde hoe lichter.
_BLUE_SCALE = ["#83C9FF", "#269CFF", "#0068C9", "#00386C"]


def _blue_shades(n):
    """n tinten uit _BLUE_SCALE, gelijkmatig verdeeld van licht naar donker (bij 1 stuk het lichtste)."""
    if n <= 0:
        return []
    if n == 1:
        return [_BLUE_SCALE[0]]
    rgb = [tuple(int(c[i:i + 2], 16) for i in (1, 3, 5)) for c in _BLUE_SCALE]
    out = []
    for k in range(n):
        pos = k * (len(rgb) - 1) / (n - 1)
        lo = int(pos)
        hi = min(lo + 1, len(rgb) - 1)
        frac = pos - lo
        mix = tuple(round(rgb[lo][j] + (rgb[hi][j] - rgb[lo][j]) * frac) for j in range(3))
        out.append("#%02X%02X%02X" % mix)
    return out


def _blue_pie(df, names, values, grey=()):
    """Taart waarbij de grootste punt het lichtst is en de kleinste het donkerst; namen in 'grey' (Onbekend, Overig) worden grijs."""
    df = df.sort_values(values, ascending=False).reset_index(drop=True)
    colored = [n for n in df[names] if n not in grey]
    shades = dict(zip(colored, _blue_shades(len(colored))))
    cmap = {n: shades.get(n, "#9E9E9E") for n in df[names]}
    fig = px.pie(df, names=names, values=values, color=names, color_discrete_map=cmap)
    fig.update_traces(sort=False)
    return fig


# ---------- Orderstatus overzicht + Boeken van Rick ----------

left1, right1 = st.columns(2)

with left1:
    st.subheader(t('Orders Boekwinkeltjes per status'))
    orders_bw = orders[orders["platform"].fillna("BW") == "BW"] if not orders.empty else orders
    if not orders_bw.empty:
        status_counts = orders_bw["status"].map(format_order_status).value_counts().reset_index()
        status_counts.columns = ["status", "aantal"]
        fig = _blue_pie(status_counts, "status", "aantal")
        st.plotly_chart(fig, width="stretch")
    else:
        st.info(t('Nog geen orders om te tonen.'))

with right1:
    st.subheader(t('Rick of China'))
    if not books.empty:
        _rick_sale = books[(books["amount"].fillna(0) > 0) & (books["id"] > 0)]
        if "queued" in _rick_sale.columns:
            _rick_sale = _rick_sale[~_rick_sale["queued"].fillna(False).astype(bool)]
        _loc = _rick_sale["location"].fillna("")
        is_china = _loc.str.contains("c", case=False, regex=False)                 # een C wint altijd (ook bij R en C)
        is_rick = _loc.str.contains("r", case=False, regex=False) & ~is_china
        _n_rick, _n_china = int(is_rick.sum()), int(is_china.sum())
        _n_overig = len(_rick_sale) - _n_rick - _n_china
        rick_counts = pd.DataFrame({
            "wie": [f"{t('Van Rick')} ({_n_rick})", f"{t('Over China')} ({_n_china})", f"{t('Overig')} ({_n_overig})"],
            "aantal boeken": [_n_rick, _n_china, _n_overig],
        })
        _bl = _blue_shades(5)   # lichtst = Overig, twee tinten donkerder = China, één tint donkerder dan China = Rick
        _kleur = dict(zip(rick_counts["wie"], [_bl[3], _bl[2], _bl[0]]))
        fig = px.pie(rick_counts, names="wie", values="aantal boeken", color="wie", color_discrete_map=_kleur,
                     category_orders={"wie": rick_counts["wie"].tolist()})
        fig.update_traces(sort=False)
        st.plotly_chart(fig, width="stretch")
        st.caption(t('Van de verkoopvoorraad.'))
    else:
        st.info(t('Nog geen boeken om te tonen.'))


st.divider()

# ---------- Conditie + Boeken per taal ----------

left3, right3 = st.columns(2)

with left3:
    st.subheader(t('Boeken per conditie'))
    try:
        condition_rows = get_bol_condition_rows()
        condition_error = None
    except Exception as error:
        condition_rows = None
        condition_error = type(error).__name__
    if condition_error:
        st.info(t('De conditie van het Bol-aanbod kon nu niet worden opgevraagd ({0}).', condition_error))
    elif condition_rows is None:
        st.info(t('Nog niet beschikbaar: de conditie wordt bij de eerstvolgende voorraadsync met Bol opgeslagen.'))
    else:
        condition_counts = bol_condition_counts(condition_rows)
        if not condition_counts:
            st.info(t('Nog geen conditie bekend. Die wordt bij de eerstvolgende voorraadsync met Bol opgeslagen.'))
        else:
            condition_df = pd.DataFrame(condition_counts, columns=["conditie", "aantal"])
            fig_condition = px.pie(
                condition_df,
                names="conditie",
                values="aantal",
                category_orders={"conditie": BOL_CONDITION_ORDER},
                color="conditie",
                # Zelfde blauwtinten als de andere taarten (_blue_shades): 'Nieuw' het lichtst, 'Matig' het donkerst.
                color_discrete_map={**dict(zip(["Nieuw", "Als nieuw", "Goed", "Redelijk", "Matig"], _blue_shades(5))), "Onbekend": "#9E9E9E"},
            )
            fig_condition.update_traces(sort=False, textinfo="label+percent")
            st.plotly_chart(fig_condition, width="stretch")
            st.caption(t('Van de verkoopvoorraad.'))

with right3:
    st.subheader(t('Boeken per taal'))
    # Alle boeken in de verkoop (voorraad, niet in de wachtrij). Schrijfwijzen van dezelfde taal tellen samen (gb/en/English -> Engels).
    _LANG_NAMES = {"nl": "Nederlands", "en": "Engels", "de": "Duits", "fr": "Frans", "es": "Spaans", "it": "Italiaans"}
    _LANG_ALIASES = {
        "en": "en", "gb": "en", "uk": "en", "en-gb": "en", "en-us": "en", "us": "en", "eng": "en", "english": "en", "engels": "en",
        "nl": "nl", "nld": "nl", "dut": "nl", "dutch": "nl", "nederlands": "nl",
        "de": "de", "deu": "de", "ger": "de", "german": "de", "duits": "de",
        "fr": "fr", "fra": "fr", "fre": "fr", "french": "fr", "frans": "fr",
        "es": "es", "spa": "es", "spanish": "es", "spaans": "es",
        "it": "it", "ita": "it", "italian": "it", "italiaans": "it",
    }
    if not books.empty:
        _sale = books[(books["amount"].fillna(0) > 0) & (books["id"] > 0)]
        if "queued" in _sale.columns:
            _sale = _sale[~_sale["queued"].fillna(False).astype(bool)]
        _raw = _sale["language"].fillna("").astype(str).str.strip().str.lower()

        def _lang_label(value):
            if not value:
                return "Onbekend"
            code = _LANG_ALIASES.get(value, value)
            return _LANG_NAMES.get(code, value.upper() if len(value) <= 3 else value.capitalize())

        _counts = _raw.map(_lang_label).value_counts()
        if _counts.empty:
            st.info(t('Nog geen boeken om te tonen.'))
        else:
            # Kleine talen (onder 1%) samenvoegen, anders wordt de taart onleesbaar.
            _small = _counts[_counts / _counts.sum() < 0.01]
            _counts = _counts.drop(_small.index)
            if len(_small):
                _counts["Overig (" + str(len(_small)) + " talen)"] = _small.sum()
            _df_lang = _counts.reset_index()
            _df_lang.columns = ["taal", "aantal boeken"]
            fig_lang = _blue_pie(_df_lang, "taal", "aantal boeken", grey=("Onbekend",) + tuple(n for n in _df_lang["taal"] if str(n).startswith("Overig")))
            fig_lang.update_traces(textinfo="label+percent")
            st.plotly_chart(fig_lang, width="stretch")
            st.caption(t('Van de verkoopvoorraad.'))
    else:
        st.info(t('Nog geen boeken om te tonen.'))

# ---------- Boeken per uitgavejaar ----------

st.subheader(t('Boeken per uitgavejaar'))
if not books.empty:
    _ysale = books[(books["amount"].fillna(0) > 0) & (books["id"] > 0)]
    if "queued" in _ysale.columns:
        _ysale = _ysale[~_ysale["queued"].fillna(False).astype(bool)]
    # Jaar = het eerste viercijferige getal in Bijzonderheden; boeken zonder (geloofwaardig) jaar tellen niet mee.
    _this_year = dt.date.today().year
    _years = pd.to_numeric(
        _ysale["short_description"].fillna("").astype(str).str.extract(r"(?<!\d)(\d{4})(?!\d)")[0], errors="coerce"
    ).dropna().astype(int)
    _years = _years[(_years >= 1400) & (_years <= _this_year + 1)]
    _OLD = 1926
    if _years.empty:
        st.info(t('Nog geen boeken met een uitgavejaar in Bijzonderheden.'))
    else:
        _years = _years.clip(lower=_OLD)
        _ycounts = _years.value_counts().reindex(range(_OLD, int(_years.max()) + 1), fill_value=0).sort_index()
        _ticks = [_OLD] + list(range(1930, int(_years.max()) + 1, 5))
        fig_year = go.Figure(go.Bar(
            x=_ycounts.index, y=_ycounts.values,
            customdata=["1926 of ouder" if y == _OLD else str(y) for y in _ycounts.index],
            hovertemplate="%{customdata}: %{y} boeken<extra></extra>",
        ))
        fig_year.update_layout(
            xaxis=dict(tickmode="array", tickvals=_ticks, ticktext=["1926 of ouder" if t == _OLD else str(t) for t in _ticks],
                       tickangle=-45, title=None),
            yaxis=dict(title=t("aantal boeken")), bargap=0.15, margin=dict(t=10),
        )
        st.plotly_chart(fig_year, width="stretch")
        st.caption(t('Van de verkoopvoorraad; {0} van {1} boeken hebben een jaartal in Bijzonderheden.', len(_years), len(_ysale)))
else:
    st.info(t('Nog geen boeken om te tonen.'))

st.divider()

# ---------- Wekelijks aanbod: titels en exemplaren, met het deel dat ook op Bol staat ----------

def _euro(value):
    """Bedrag als € 1.234,50 (Nederlandse schrijfwijze)."""
    return "€ " + f"{float(value):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _nl_number(value):
    """Nederlandse schrijfwijze van een heel getal: punt als duizendtalscheiding, maar pas vanaf 10.000 (dus 3400, 12.345)."""
    value = int(round(float(value)))
    return f"{value:,}".replace(",", ".") if abs(value) >= 10000 else str(value)


def _weekly_stock_chart(snapshots, total_key, bol_key, y_title, money=False):
    """Gestapelde staaf per meting: onderaan wat ook op Bol staat, daarboven de rest van wat in de verkoop is (samen = totaal)."""
    data = pd.DataFrame(snapshots)
    data["week"] = pd.to_datetime(data["measured_on"]).dt.strftime("%m-%Y")   # een staaf per maand
    if "label" in data.columns:   # de laatste, actuele staaf heet 'Vandaag' in plaats van een datum
        data["week"] = data["label"].where(data["label"].notna(), data["week"])
    # Hele getallen (ook bij euro's): eerst afronden, dan pas 'alleen Boekwinkeltjes' = totaal min Bol,
    # zodat de getoonde delen precies bij het totaal optellen.
    data[total_key] = data[total_key].astype(float).round(0)
    data[bol_key] = data[bol_key].astype(float).round(0)
    prefix = "€ " if money else ""
    long_rows = []
    for _, row in data.iterrows():
        alone = max(float(row[total_key]) - float(row[bol_key]), 0)
        long_rows.append({"week": row["week"], "soort": "Ook op Bol", "aantal": float(row[bol_key]),
                          "label": prefix + _nl_number(row[bol_key])})
        long_rows.append({"week": row["week"], "soort": "Alleen BW en webshop", "aantal": alone,
                          "label": prefix + _nl_number(alone)})
    fig = px.bar(
        pd.DataFrame(long_rows), x="week", y="aantal", color="soort", text="label",
        category_orders={"week": list(data["week"]), "soort": ["Ook op Bol", "Alleen BW en webshop"]},
        # Dezelfde blauwtinten als de andere grafieken: donker = ook op Bol, licht = alleen BW en webshop.
        color_discrete_map={"Ook op Bol": "#0068C9", "Alleen BW en webshop": "#83C9FF"},
    )
    fig.update_traces(texttemplate="%{text}", hovertemplate="%{x}<br>%{fullData.name}: %{text}<extra></extra>")
    # Komma voor decimalen, punt voor duizendtallen (voor de aslabels; de getallen in de staven zijn hierboven al gezet).
    fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title=y_title, legend_title_text=None, separators=",.")
    top = float(data[total_key].max()) if len(data) else 0
    fig.update_yaxes(tickformat=",.0f" if top >= 10000 else ".0f", tickprefix=prefix)
    # Het totaal (hele staaf) boven elke staaf.
    fig.add_scatter(
        x=list(data["week"]), y=[float(v) for v in data[total_key]], mode="text",
        text=[prefix + _nl_number(v) for v in data[total_key]],
        textposition="top center", showlegend=False, hoverinfo="skip",
    )
    return fig


try:
    weekly_snapshots = get_weekly_stock_snapshots()
    weekly_error = None
    if weekly_snapshots:
        # Laatste staaf = de stand van nu (ververst elke paar minuten); een meting uit de huidige maand maakt daar plaats voor.
        try:
            live = get_current_stock_snapshot()
            this_month = (live["measured_on"].year, live["measured_on"].month)
            weekly_snapshots = [r for r in weekly_snapshots
                                if (r["measured_on"].year, r["measured_on"].month) != this_month] + [live]
        except Exception:
            pass
except Exception as error:
    weekly_snapshots = None
    weekly_error = type(error).__name__

week_left, week_right = st.columns(2)
with week_left:
    st.subheader(t('Boekenvoorraad, aantallen'))
    if weekly_error:
        st.info(t('De wekelijkse metingen konden nu niet worden opgevraagd ({0}).', weekly_error))
    elif not weekly_snapshots:
        st.info(t("Nog geen metingen. De eerste komt aan het einde van de maand, of start de workflow 'Maandelijkse voorraadmeting' handmatig."))
    else:
        st.plotly_chart(_weekly_stock_chart(weekly_snapshots, "bw_titles", "bol_titles", "aantal boeken"), width="stretch")
        st.caption(t('Titels met voorraad boven 0. Het donkere deel staat ook op Bol. De laatste staaf is de stand na de laatste sync, de andere zijn metingen aan het einde van iedere maand.'))
with week_right:
    st.subheader(t('Boekenvoorraad, in waarde'))
    if weekly_error:
        st.info(t('De wekelijkse metingen konden nu niet worden opgevraagd ({0}).', weekly_error))
    elif not weekly_snapshots:
        st.info(t('Nog geen metingen.'))
    else:
        st.plotly_chart(_weekly_stock_chart(weekly_snapshots, "bw_value", "bol_value", "verkoopwaarde (€)", money=True), width="stretch")
        st.caption(t('Gebaseerd op de prijzen op Boekwinkeltjes en de webshop, van alle boeken met voorraad boven 0. Het donkere deel staat ook op Bol.'))


# ---------- Kaartenvoorraad: één lichtblauwe staaf per maand en 'Vandaag' ----------

def _kaarten_chart(metingen, key, y_title, money=False):
    prefix = "€ " if money else ""
    data = pd.DataFrame(metingen)
    data["week"] = pd.to_datetime(data["measured_on"]).dt.strftime("%m-%Y")
    if "label" in data.columns:
        data["week"] = data["label"].where(data["label"].notna(), data["week"])
    data[key] = data[key].astype(float).round(0)
    fig = px.bar(data, x="week", y=key, text=[prefix + _nl_number(v) for v in data[key]],
                 category_orders={"week": list(data["week"])}, color_discrete_sequence=["#83C9FF"])
    fig.update_traces(textposition="outside", hovertemplate="%{x}<br>%{text}<extra></extra>")
    fig.update_layout(xaxis_title=None, yaxis_title=y_title, showlegend=False, separators=",.")
    top = float(data[key].max()) if len(data) else 0
    fig.update_yaxes(tickformat=",.0f" if top >= 10000 else ".0f", tickprefix=prefix, range=[0, top * 1.15 if top else 1])
    return fig


try:
    import kaarten_db as _KK
    if _KK.tabellen_aanwezig():
        _kaart_metingen = list(_KK.kaarten_voorraad_metingen())
        _nu = _KK.kaarten_voorraad_nu()
        _nu_dag = dt.datetime.now(__import__("zoneinfo").ZoneInfo("Europe/Amsterdam")).date()
        _kaart_metingen = [r for r in _kaart_metingen if (r["measured_on"].year, r["measured_on"].month) != (_nu_dag.year, _nu_dag.month)]
        # Vanaf december 2025 (net als de boekenvoorraad) elke maand zonder meting als 0 tonen, zodat het een staafdiagram blijft
        _heeft = {(r["measured_on"].year, r["measured_on"].month) for r in _kaart_metingen}
        _jr, _mnd = 2025, 12
        while (_jr, _mnd) < (_nu_dag.year, _nu_dag.month):
            if (_jr, _mnd) not in _heeft:
                _kaart_metingen.append({"measured_on": dt.date(_jr, _mnd, 1), "titles": 0, "value": 0})
            _jr, _mnd = (_jr + 1, 1) if _mnd == 12 else (_jr, _mnd + 1)
        _kaart_metingen.sort(key=lambda r: (r["measured_on"].year, r["measured_on"].month))
        _kaart_metingen.append({"measured_on": _nu_dag, "titles": _nu["titles"], "value": _nu["value"], "label": "Vandaag"})
    else:
        _kaart_metingen = None
    _kaart_fout = None
except Exception as error:
    _kaart_metingen, _kaart_fout = None, type(error).__name__

kaart_left, kaart_right = st.columns(2)
with kaart_left:
    st.subheader(t('Kaartenvoorraad, aantallen'))
    if _kaart_fout:
        st.info(t('De wekelijkse metingen konden nu niet worden opgevraagd ({0}).', _kaart_fout))
    elif _kaart_metingen:
        st.plotly_chart(_kaarten_chart(_kaart_metingen, "titles", "aantal kaarten"), width="stretch")
        st.caption(t('Kaarten met een titel en voorraad boven 0. De laatste staaf is de stand van nu, de andere zijn metingen aan het einde van iedere maand.'))
with kaart_right:
    st.subheader(t('Kaartenvoorraad, in waarde'))
    if _kaart_fout:
        st.info(t('De wekelijkse metingen konden nu niet worden opgevraagd ({0}).', _kaart_fout))
    elif _kaart_metingen:
        st.plotly_chart(_kaarten_chart(_kaart_metingen, "value", "verkoopwaarde (€)", money=True), width="stretch")
        st.caption(t('Gebaseerd op de prijzen van alle kaarten met een titel en voorraad boven 0.'))

st.divider()

# ---------- Bruto omzet per maand en platform ----------

# Kleuren als de bolletjes in "Laatste orders": Boekwinkeltjes geel, Bol blauw, eigen webshop paars.
PLATFORM_COLORS = {"Boekwinkeltjes": "#F5C518", "Bol": "#0068C9", "Webshop": "#8E5BD9"}
# In de omzetgrafiek staan de ansichtkaarten van de webshop apart (orders met auteur 'Ansichtkaart', zie webshop/orders.py).
# Volgorde = stapelvolgorde van onder naar boven (en in de legenda): Boekwinkeltjes, Bol, Webshop kaarten, Webshop boeken.
REVENUE_COLORS = {"Boekwinkeltjes": PLATFORM_COLORS["Boekwinkeltjes"], "Bol": PLATFORM_COLORS["Bol"], "Kaarten": "#C9A7F0", "Webshop": PLATFORM_COLORS["Webshop"]}
# Namen in de legenda van de omzet- en verkoopgrafiek
LEGENDA_NAAM = {"Webshop": "Webshop, boeken", "Kaarten": "Webshop, kaarten"}
LEGENDA_KLEUREN = {LEGENDA_NAAM.get(k, k): v for k, v in REVENUE_COLORS.items()}
# Orders die niet tot omzet leiden: geannuleerd, geen reactie, niet te vinden, retour.
NO_REVENUE_STATUSES = {"CANCELLED", "CANCELLATION_REQUESTED", "no_response", "sold_or_unavailable", "return_received"}


def _gross_revenue_chart(orders_df, history=None, months=12):
    """
    Gestapelde staaf per maand: bruto boekprijs (zonder verzendkosten) per platform, met het maandtotaal erboven.
    history = aangeleverde bedragen uit het verleden (month, platform, amount): voor zo'n maand en platform geldt dat bedrag
    in plaats van de som van de orders. months=None toont alle maanden.
    """
    df = orders_df[~orders_df["status"].isin(NO_REVENUE_STATUSES)].dropna(subset=["order_date"]).copy()
    sums = {}
    if not df.empty:
        df["maand"] = df["order_date"].dt.to_period("M")
        df["platform"] = df["platform"].fillna("BW").map({"BW": "Boekwinkeltjes", "Bol": "Bol", "Webshop": "Webshop"}).fillna("Boekwinkeltjes")
        if "book_author" in df.columns:
            df.loc[(df["platform"] == "Webshop") & (df["book_author"] == "Ansichtkaart"), "platform"] = "Kaarten"
        sums = {k: float(v) for k, v in df.groupby(["maand", "platform"])["book_price"].sum().fillna(0).items()}
    if history is not None and not history.empty:
        for _, h in history.iterrows():
            try:
                period = pd.Period(str(h["month"]), freq="M")
            except Exception:
                continue
            name = {"BW": "Boekwinkeltjes", "Bol": "Bol", "Webshop": "Webshop"}.get(h["platform"], h["platform"])
            sums[(period, name)] = float(h["amount"])
    if not sums:
        return None
    this_month = pd.Period(dt.datetime.now(AMSTERDAM_TZ).strftime("%Y-%m"), freq="M")
    first, last = min(k[0] for k in sums), max(max(k[0] for k in sums), this_month)
    all_months = pd.period_range(start=first, end=last, freq="M") if months is None else pd.period_range(end=last, periods=months, freq="M")
    labels = [p.strftime("%m-%Y") for p in all_months]
    long_rows, totals = [], []
    for period, label in zip(all_months, labels):
        total = 0.0
        for platform in REVENUE_COLORS:
            value = round(sums.get((period, platform), 0.0))
            total += value
            long_rows.append({"maand": label, "platform": LEGENDA_NAAM.get(platform, platform), "omzet": value, "label": "€ " + _nl_number(value) if value else ""})
        totals.append(total)
    fig = px.bar(pd.DataFrame(long_rows), x="maand", y="omzet", color="platform", text="label",
                 category_orders={"maand": labels, "platform": list(LEGENDA_KLEUREN)}, color_discrete_map=LEGENDA_KLEUREN)
    fig.update_traces(texttemplate="%{text}", hovertemplate="%{x}<br>%{fullData.name}: %{text}<extra></extra>")
    # Legenda van onder naar boven in dezelfde volgorde als de blokken in de staaf (Boekwinkeltjes onderaan, Kaarten bovenaan).
    fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title=t("bruto omzet (€)"), legend_title_text=None, separators=",.",
                      legend=dict(traceorder="reversed"))
    fig.update_yaxes(tickformat=",.0f" if max(totals) >= 10000 else ".0f", tickprefix="€ ")
    fig.add_scatter(x=labels, y=totals, mode="text", text=["€ " + _nl_number(t) for t in totals],
                    textposition="top center", showlegend=False, hoverinfo="skip")
    return fig


def _daily_sales_chart(orders_df, days=180, history=None):
    """
    Gestapelde staaf per dag: aantal verkochte boeken en kaarten (orders) per platform over de laatste `days` dagen, in dezelfde kleuren
    en volgorde als de omzet per maand. Geannuleerde orders, orders zonder reactie en retouren tellen niet mee.
    Met een groene lijn bij 10 verkopen per dag.
    """
    df = orders_df[~orders_df["status"].isin(NO_REVENUE_STATUSES)].dropna(subset=["order_date"]).copy()
    if df.empty and (history is None or history.empty):
        return None
    dates = pd.to_datetime(df["order_date"])
    if getattr(dates.dt, "tz", None) is not None:
        dates = dates.dt.tz_convert(AMSTERDAM_TZ)
    df["dag"] = dates.dt.normalize().dt.tz_localize(None)
    df["platform"] = df["platform"].fillna("BW").map({"BW": "Boekwinkeltjes", "Bol": "Bol", "Webshop": "Webshop"}).fillna("Boekwinkeltjes")
    if "book_author" in df.columns:   # ansichtkaarten van de webshop apart (zie webshop/orders.py)
        df.loc[(df["platform"] == "Webshop") & (df["book_author"] == "Ansichtkaart"), "platform"] = "Kaarten"
    today = pd.Timestamp(dt.datetime.now(AMSTERDAM_TZ).date())
    all_days = pd.date_range(end=today, periods=days, freq="D")
    counts = df.groupby(["dag", "platform"]).size().to_dict()
    if history is not None and not history.empty:
        # aangeleverde aantallen gaan voor op de orders van dezelfde dag en hetzelfde platform
        for h in history.itertuples():
            pl = {"BW": "Boekwinkeltjes", "Bol": "Bol", "Webshop": "Webshop"}.get(h.platform)
            if pl:
                counts[(pd.Timestamp(h.day), pl)] = int(h.quantity)
    rows = [{"dag": d, "platform": LEGENDA_NAAM.get(pl, pl), "aantal": int(counts.get((d, pl), 0))} for d in all_days for pl in REVENUE_COLORS]
    fig = px.bar(pd.DataFrame(rows), x="dag", y="aantal", color="platform",
                 category_orders={"platform": list(LEGENDA_KLEUREN)}, color_discrete_map=LEGENDA_KLEUREN)
    fig.update_traces(hovertemplate="%{x|%d-%m-%Y}<br>%{fullData.name}: %{y}<extra></extra>")
    fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title=t("verkochte boeken en kaarten per dag"), legend_title_text=None,
                      legend=dict(traceorder="reversed"), bargap=0.15)
    fig.update_xaxes(tickformat="%d-%m", dtick="M1" if days > 120 else 7 * 86400000)
    fig.add_hline(y=10, line_dash="solid", line_color="green", line_width=2, annotation_text="10", annotation_position="top left",
                  annotation_font_color="green")
    return fig


if can_see_finance:
    st.subheader(t('Bruto omzet per maand'))
    try:
        revenue_history = load_revenue_history()
    except Exception:
        revenue_history = None   # een ontbrekende of onleesbare geschiedenis mag de grafiek nooit stoppen
    revenue_period = st.radio(t('Periode omzet'), ["Laatste 12 maanden", "Alles"], index=0, horizontal=True, format_func=t,
                              key="revenue_period", label_visibility="collapsed")
    revenue_fig = _gross_revenue_chart(orders, revenue_history, months=12 if revenue_period == "Laatste 12 maanden" else None)
    if revenue_fig is None:
        st.info(t('Nog geen orders om te tonen.'))
    else:
        st.plotly_chart(revenue_fig, width="stretch")
        st.caption(t('Prijs van de boeken per orderdatum, zonder verzendkosten en zonder aftrek van commissie of andere kosten. Geannuleerde orders, orders zonder reactie en retouren tellen niet mee. Voor maanden met een aangeleverd bedrag uit het verleden geldt dat bedrag. De laatste staaf is de lopende maand.'))
    st.subheader(t('Verkopen per dag (laatste 180 dagen)'))
    try:
        sales_history = load_sales_history()
        if sales_history.empty:
            st.warning(t('Tabel sales_history is leeg of bestaat niet: de aangeleverde Bol-aantallen worden niet gebruikt.'))
    except Exception as exc:
        sales_history = None
        st.warning(t('Aangeleverde verkoopaantallen konden niet worden gelezen: {0}', exc))
    daily_fig = _daily_sales_chart(orders, days=180, history=sales_history)
    if daily_fig is None:
        st.info(t('Nog geen orders om te tonen.'))
    else:
        st.plotly_chart(daily_fig, width="stretch")
        st.caption(t('Aantal verkochte boeken (orders) per dag en platform. Geannuleerde orders, orders zonder reactie en retouren tellen niet mee. De groene lijn is het streefgetal.'))
    st.divider()
    try:
        render_books_added_admin_chart(get_users_with_stats(), key_prefix="home")
    except Exception as exc:
        st.warning(t('Grafiek Boeken toegevoegd kon niet worden getoond: {0}', exc))
    st.divider()

# ---------- Categorie-overzicht + Boeken per uitgever ----------

left2, right2 = st.columns(2)

with left2:
    st.subheader(t('Boekenvoorraad per categorie'))
    if not books.empty:
        # Geteld per hoofd- en subcategorie samen, maar als label alleen de subcategorie (korter, beter leesbaar).
        # Komt dezelfde subcategorie onder meer hoofdcategorieën voor, dan blijft bij die de volledige naam staan.
        _has_sub = books["category2"].notna() & books["category2"].astype(str).str.strip().ne("")
        _full = books.apply(
            lambda r: f"{category_label(r['category1'])}, {category_label(r['category2'])}" if _has_sub[r.name]
            else category_label(r["category1"]), axis=1).fillna("onbekend")
        _short = books.apply(lambda r: category_label(r["category2"]) if _has_sub[r.name] else category_label(r["category1"]),
                             axis=1).fillna("onbekend")
        _pairs = pd.DataFrame({"full": _full, "short": _short}).drop_duplicates()
        _dupes = set(_pairs.loc[_pairs["short"].duplicated(keep=False), "short"])
        combined_category = pd.Series(
            [f if sh in _dupes else sh for f, sh in zip(_full, _short)], index=books.index)
        cat_counts = combined_category.value_counts().head(20).reset_index()
        cat_counts.columns = ["categorie", "aantal titels"]
        fig = px.bar(cat_counts, x="categorie", y="aantal titels")
        st.plotly_chart(fig, width="stretch")
    else:
        st.info(t('Nog geen boeken om te tonen.'))

with right2:
    st.subheader(t('Boeken per uitgever (top 20)'))
    if not books.empty:
        pub_series = books["publisher_name"].fillna("").astype(str).str.strip()
        pub_counts = pub_series[pub_series != ""].value_counts().head(20).reset_index()
        pub_counts.columns = ["uitgever", "aantal boeken"]
        fig = px.bar(pub_counts, x="uitgever", y="aantal boeken")
        st.plotly_chart(fig, width="stretch")
    else:
        st.info(t('Nog geen boeken om te tonen.'))

st.divider()

# ---------- Supabase-opslag + grootste objecten ----------

left_db, right_db = st.columns(2)

with left_db:
    st.subheader(t('Supabase-opslag'))
    DB_LIMIT_MB = 8192.0  # Supabase Pro: 8 GB; houd gelijk aan STORAGE_LIMIT_MB in sync.py
    try:
        # Zelf omzetten naar een gewoon kommagetal: Postgres levert een som als Decimal, en die laat zich niet
        # delen door de limiet hieronder. Lukt het meten niet, dan een melding; één grafiek mag de pagina niet breken.
        db_size_mb = float(get_database_size_mb())
        db_error = None
    except Exception as error:
        db_size_mb = None
        db_error = type(error).__name__
    if db_size_mb is None:
        st.info(t('De grootte van de database kon nu niet worden opgevraagd ({0}).', db_error))
    else:
        db_used_pct = min(db_size_mb / DB_LIMIT_MB * 100, 100)
        fig_db = px.pie(
            values=[db_size_mb, max(DB_LIMIT_MB - db_size_mb, 0)],
            names=["Gebruikt", "Vrij"],
            title=f"Databaseopslag: {db_used_pct:.1f}% van {DB_LIMIT_MB:.0f} MB",
            hole=0.4,
        )
        st.plotly_chart(fig_db, width="stretch")

with right_db:
    st.subheader(t('Grootste objecten in de database'))
    try:
        _obj_rows, _obj_total = get_largest_objects(8)
        _obj_df = pd.DataFrame(
            [
                {
                    "Object": name,
                    "Grootte": f"{size / (1024 * 1024):.2f} MB".replace(".", ","),
                    "Aandeel": f"{size / _obj_total * 100:.1f}%".replace(".", ",") if _obj_total else "–",
                }
                for name, size in _obj_rows
            ]
        )
        st.dataframe(tdf(_obj_df), hide_index=True, width="stretch")
        st.caption(t('Tabellen inclusief indexen en bijbehorende opslag; het aandeel is van de hele database.'))
    except Exception as error:
        st.info(t('De grootste objecten konden nu niet worden opgevraagd ({0}).', type(error).__name__))

# ---------- Zoekverkeer Google (Search Console) ----------

st.divider()


@st.fragment
def search_console_section():
    st.subheader(t('Zoekverkeer in Google voor webshop'))
    period = st.radio(t('Periode'), list(GSC_PERIODS), index=list(GSC_PERIODS).index("28 dagen"), horizontal=True, key="gsc_period", label_visibility="collapsed", format_func=t)
    try:
        data = get_search_console_data(period)
    except Exception as error:
        st.info(t('Het zoekverkeer kon nu niet worden opgevraagd ({0}).', error))
        return
    if data is None:
        st.info(t('Nog niet gekoppeld. Zet in de secrets GSC_SERVICE_ACCOUNT (de sleutel van het serviceaccount) en GSC_SITE_URL (bijvoorbeeld sc-domain:severein.nl).'))
        return
    if data.empty:
        st.info(t('Nog geen gegevens voor deze periode.'))
        return
    clicks = float(data["clicks"].sum())
    impressions = float(data["impressions"].sum())
    ctr = clicks / impressions if impressions else 0.0
    position = float((data["position"] * data["impressions"]).sum() / impressions) if impressions else 0.0
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(t('Klikken'), _nl_number(clicks))
    m2.metric(t('Impressies'), _nl_number(impressions))
    m3.metric(t('CTR'), f"{ctr * 100:.1f}%".replace(".", ","))
    m4.metric(t('Gemiddelde positie'), f"{position:.1f}".replace(".", ","))
    fig = go.Figure()
    # De lopende dag (of het lopende uur) is bij Google nog niet af en staat dus bijna op nul: die laten we weg uit de lijnen (anders duikt de
    # grafiek aan het eind naar nul). De as loopt wel door tot het einde van de periode, zodat de lijnen "in de lucht" eindigen.
    # Search Console rekent in Pacific Time; bij de uurcijfers (24 uur) gaat het om het lopende uur.
    if GSC_PERIODS[period][1]:
        _grens = pd.Timestamp.now(tz="Europe/Amsterdam").tz_localize(None).floor("h")
    else:
        _grens = pd.Timestamp.now(tz="America/Los_Angeles").tz_localize(None).normalize()
    shown = data[data["moment"] < _grens]
    _gevuld = (shown["impressions"] > 0) | (shown["clicks"] > 0)   # en eventuele lege staart erachter
    shown = shown.loc[:_gevuld[::-1].idxmax()] if _gevuld.any() else data
    # Zelfde blauwtinten als de andere grafieken: licht = impressies, donker = CTR (beide lijnen).
    fig.add_scatter(x=shown["moment"], y=shown["impressions"], name="Impressies", mode="lines+markers",
                    line=dict(color="#83C9FF", width=3),
                    hovertemplate="%{x}<br>Impressies: %{y}<extra></extra>")
    fig.add_scatter(x=shown["moment"], y=(shown["ctr"] * 100).round(2), name="CTR (%)", mode="lines+markers",
                    line=dict(color="#0068C9", width=3), yaxis="y2",
                    hovertemplate="%{x}<br>CTR: %{y:.1f}%<extra></extra>")
    fig.update_layout(
        yaxis=dict(title=t("impressies"), rangemode="tozero"),
        yaxis2=dict(title="CTR (%)", overlaying="y", side="right", rangemode="tozero", showgrid=False, ticksuffix="%"),
        xaxis_title=None, legend_title_text=None, legend=dict(orientation="h", y=1.12), separators=",.",
        hovermode="x unified",
    )
    if len(shown) < len(data):
        fig.update_xaxes(range=[data["moment"].min(), data["moment"].max()])
    st.plotly_chart(fig, width="stretch")
    st.caption(t('Bron: Google Search Console (zoektype Web). De cijfers van de laatste uren zijn nog voorlopig en worden elk half uur ververst.'))

    # De 20 zoekopdrachten met de meeste impressies: laatste 24 uur en laatste 3 maanden (los van de gekozen periode hierboven).
    q_left, q_right = st.columns(2)
    for column, query_period, title in ((q_left, "24 uur", "Top 20 zoekopdrachten, laatste 24 uur"),
                                        (q_right, "3 maanden", "Top 20 zoekopdrachten, laatste 3 maanden")):
        with column:
            st.markdown(f"**{t(title)}**")
            try:
                queries = get_search_console_queries(query_period)
            except Exception as error:
                st.info(t('De zoekopdrachten konden nu niet worden opgevraagd ({0}).', error))
                continue
            if queries is None or queries.empty:
                st.caption(t('Nog geen zoekopdrachten voor deze periode.'))
                continue
            st.dataframe(
                tdf(queries.rename(columns={"query": t("Zoekopdracht"), "impressions": t("Impressies"), "clicks": t("Klikken")})),
                hide_index=True, width="stretch",
            )
    st.caption(t('Google laat zeldzame zoekopdrachten weg (privacy), dus de lijst is nooit helemaal compleet.'))


search_console_section()


# ---------- Betalingen volgens Mollie ----------

if can_see_finance:
    st.divider()


@st.fragment
def mollie_section():
    st.subheader(t('Betalingen in Mollie'))
    try:
        payments = get_mollie_payments()
    except Exception as error:
        st.info(t('De betalingen konden nu niet worden opgevraagd bij Mollie ({0}).', error))
        return
    if payments is None:
        st.info(t('Nog niet gekoppeld. Zet in de secrets MOLLIE_API_KEY (dezelfde Mollie-sleutel als WEBSHOP_MOLLIE_API_KEY in GitHub).'))
        return
    if payments.empty:
        st.info(t('Nog geen betalingen.'))
        return
    # Verlopen betalingen (klant heeft niet betaald binnen de tijd) zijn ruis: die tonen we niet.
    payments = payments[~payments["status"].str.startswith("Verlopen")]
    if payments.empty:
        st.info(t('Nog geen betalingen.'))
        return
    paid = payments[payments["paid"]]
    m1, m2 = st.columns(2)
    m1.metric(t('Betaald in deze lijst'), _euro(paid["bedrag"].sum()))
    m2.metric(t('Aantal betaalde betalingen'), len(paid))
    shown = pd.DataFrame({
        "Datum": payments["moment"].apply(lambda t: t.strftime("%d-%m-%Y %H:%M") if pd.notna(t) else ""),
        "Bedrag": payments["bedrag"].apply(_euro),
        "Status": payments["status"],
        "Omschrijving": payments["omschrijving"],
        "Methode": payments["methode"],
        "Betaler": payments["betaler"],
    })
    st.dataframe(tdf(shown), hide_index=True, width="stretch")
    st.caption(t('Bron: Mollie, de laatste 100 betalingen (nieuwste eerst), elke 5 minuten ververst. Testbestellingen vóór webshopbestelling #{0} en verlopen betalingen worden niet getoond.', WEBSHOP_FIRST_REAL_ORDER))


if can_see_finance:
    mollie_section()
