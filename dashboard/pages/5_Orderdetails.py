"""
pages/5_Orderdetails.py — Aparte pagina om één order in detail te bekijken, met zoekfunctie.
"""

from zoneinfo import ZoneInfo

import pandas as pd
import psycopg2
import streamlit as st
from pathlib import Path

import kaarten_db as K
from common import get_db_url, load_books, load_orders, get_all_image_urls, format_price, format_order_status, format_payment_status, format_datetime_nl, format_order_datetime, format_isbn, render_logo, require_login, na, _get_secret


def _s(value):
    """Zet NaN/None om naar een lege string; anders de waarde zelf."""
    if value is None:
        return ""
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return value


st.set_page_config(page_title="Orderdetails", page_icon="🛒", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
require_login()
st.title("🛒 Orderdetails")

_PLATFORM_NAMES = {"Webshop": "Webshop", "Bol": "Bol", "BW": "Boekwinkeltjes", "": "Boekwinkeltjes"}


# Alle statussen die een webshop-bestelling kan krijgen, in de volgorde van Boekwinkeltjes.
WEBSHOP_STATUS_CHOICES = [
    "new_order", "wait_for_customer", "wait_for_payment", "wait_for_shipping", "wait_for_pickup", "shipped_wait_for_payment",
    "shipped_paid", "picked_up_paid", "return_received", "lost_in_transit", "sold_or_unavailable", "no_response",
]


def _set_webshop_status(lo, hi, new):
    """Zet de status in de database en onthoudt hem in de sessie, zodat de pagina direct klopt zonder alles opnieuw te laden."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE orders SET status = %(s)s WHERE platform = 'Webshop' AND id BETWEEN %(lo)s AND %(hi)s",
                        {"s": new, "lo": lo, "hi": hi})
        conn.commit()
    finally:
        conn.close()
    st.session_state.setdefault("status_override", {})[(lo, hi)] = new


books, orders = load_books(), load_orders(full=True)
for (_lo_, _hi_), _new_ in st.session_state.get("status_override", {}).items():
    orders.loc[(orders["platform"] == "Webshop") & orders["id"].between(_lo_, _hi_), "status"] = _new_


# ---------- Picklist: alles wat besteld is en nog niet verstuurd, op locatie ----------
_SHOP_CODES = {"BW": "BW", "Webshop": "WS", "Bol": "Bol"}


def _picklist_rows(orders, books, since=None):
    """Lijst van (locatie, titel, auteur, shop) voor orders die op verzending wachten, op locatie gesorteerd. Met 'since' alleen orders erna."""
    if orders.empty:
        return []
    platform = orders["platform"].fillna("BW").replace({"": "BW"})
    status = orders["status"].fillna("")
    # Zoals in de dagelijkse mail: Boekwinkeltjes en webshop 'wachten op verzending', Bol 'OPEN'.
    todo = orders[(platform.isin(["BW", "Webshop"]) & (status == "wait_for_shipping")) | ((platform == "Bol") & (status == "OPEN"))]
    if since is not None:
        todo = todo[todo["order_date"] > since]
    by_id, by_ean = {}, {}
    if not books.empty and "location" in books.columns:
        for _, b in books.iterrows():
            by_id[b["id"]] = b
            ean = str(b.get("ean") or "").strip()
            if ean and ean != "0":
                by_ean.setdefault(ean, b)
    rows = []
    for _, o in todo.iterrows():
        b = by_id.get(o["book_id"]) if pd.notna(o["book_id"]) else None
        if b is None and pd.notna(o["book_ean"]):
            b = by_ean.get(str(o["book_ean"]).strip())
        location = str(_s(b["location"]) if b is not None else "").strip()
        title = str(_s(o["book_title"]) or (_s(b["title"]) if b is not None else "")).strip()
        author = str(_s(o["book_author"]) or (_s(b["author"]) if b is not None else "")).strip()
        rows.append((location, title, author, _SHOP_CODES.get(platform[o.name], str(platform[o.name]))))
    rows.sort(key=lambda r: (r[0] == "", r[0].lower(), r[1].lower()))
    return rows


def _picklist_png(rows, heading):
    """De picklist als plaatje (PNG, wit, groot lettertype), geschikt om door te sturen."""
    from io import BytesIO
    from PIL import Image, ImageDraw, ImageFont

    def font(size, bold=False):
        names = (["DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf"] if bold else ["DejaVuSans.ttf", "LiberationSans-Regular.ttf"])
        for name in names:
            try:
                return ImageFont.truetype(name, size)
            except OSError:
                continue
        return ImageFont.load_default(size)

    scale = 2
    widths = [150, 470, 280, 80]   # Locatie, Titel, Auteur, Shop (in beeldpunten voor schaal 1)
    pad, row_h, head_h = 14, 46, 92
    total_w = sum(widths) + 2 * pad
    height = head_h + row_h * (len(rows) + 1) + pad
    img = Image.new("RGB", (total_w * scale, height * scale), "white")
    d = ImageDraw.Draw(img)
    f_title, f_head = font(34 * scale, True), font(21 * scale, True)
    f_loc, f_txt = font(25 * scale, True), font(23 * scale)

    def fit(text, fnt, max_w):
        text = str(text)
        if d.textlength(text, font=fnt) <= max_w:
            return text
        while text and d.textlength(text + "…", font=fnt) > max_w:
            text = text[:-1]
        return text.rstrip() + "…"

    d.text((pad * scale, 14 * scale), "Picklist", font=f_title, fill="black")
    d.text((pad * scale, 58 * scale), heading, font=font(20 * scale), fill="#555555")
    y = head_h
    xs = [pad]
    for w in widths[:-1]:
        xs.append(xs[-1] + w)
    d.rectangle([0, y * scale, total_w * scale, (y + row_h) * scale], fill="#E8EEF5")
    for x, label in zip(xs, ["Locatie", "Titel", "Auteur", "Shop"]):
        d.text(((x + 6) * scale, (y + 11) * scale), label, font=f_head, fill="black")
    for i, (loc, title, author, shop) in enumerate(rows, start=1):
        top = y + i * row_h
        if i % 2 == 0:
            d.rectangle([0, top * scale, total_w * scale, (top + row_h) * scale], fill="#F5F7FA")
        d.text(((xs[0] + 6) * scale, (top + 10) * scale), fit(loc or "–", f_loc, (widths[0] - 12) * scale), font=f_loc, fill="black")
        d.text(((xs[1] + 6) * scale, (top + 11) * scale), fit(title, f_txt, (widths[1] - 12) * scale), font=f_txt, fill="black")
        d.text(((xs[2] + 6) * scale, (top + 11) * scale), fit(author, f_txt, (widths[2] - 12) * scale), font=f_txt, fill="#333333")
        d.text(((xs[3] + 6) * scale, (top + 10) * scale), shop, font=f_loc, fill="black")
    d.line([0, (y + row_h) * scale, total_w * scale, (y + row_h) * scale], fill="#B0B8C4", width=scale)
    buf = BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _picklist_xlsx(rows):
    """De picklist als Excel-bestand (Locatie, Titel, Auteur, Shop), in Aptos."""
    from io import BytesIO
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Picklist"
    ws.append(["Locatie", "Titel", "Auteur", "Shop"])
    for row in rows:
        ws.append(list(row))
    for r in ws.iter_rows():
        for c in r:
            c.font = Font(name="Aptos", size=11, bold=(c.row == 1))
            c.alignment = Alignment(vertical="top")
    for col, width in zip("ABCD", (12, 60, 32, 8)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _mail_picklist(png, filename, heading):
    """Mailt het plaatje naar jezelf; lukt het niet (SMTP niet ingesteld), dan komt er een melding."""
    import smtplib
    from email.message import EmailMessage
    user, password = _get_secret("SMTP_USERNAME"), _get_secret("SMTP_PASSWORD")
    to = _get_secret("SMTP_TO") or user
    if not user or not password or not to:
        raise RuntimeError("SMTP_USERNAME/SMTP_PASSWORD ontbreken in de instellingen (Secrets) van deze app.")
    msg = EmailMessage()
    msg["Subject"], msg["From"], msg["To"] = f"Picklist {heading}", user, to
    msg.set_content(f"De picklist van {heading} staat als plaatje in de bijlage.")
    msg.add_attachment(png, maintype="image", subtype="png", filename=filename)
    with smtplib.SMTP(_get_secret("SMTP_HOST") or "smtp.office365.com", int(_get_secret("SMTP_PORT") or 587), timeout=30) as server:
        server.starttls()
        server.login(user, password)
        server.send_message(msg)
    return to


preselect_id = st.session_state.pop("preselect_order_id", None)

if orders.empty:
    st.info("Nog geen orders om te tonen.")
else:
    default_search = ""
    if preselect_id is not None:
        match = orders[orders["id"] == preselect_id]
        if not match.empty:
            default_search = match.iloc[0]["book_title"] or ""

    search = st.text_input(
        "🔎 Zoek op boektitel, ISBN, koper of stad", default_search, key="order_search_input"
    )

    if search:
        s = search.strip().lower()
        mask = (
            orders["book_title"].str.lower().str.contains(s, na=False, regex=False)
            | orders["book_ean"].fillna("").astype(str).str.lower().str.contains(s, na=False, regex=False)
            | orders["buyer_name"].fillna("").str.lower().str.contains(s, na=False, regex=False)
            | orders["buyer_last_name"].fillna("").str.lower().str.contains(s, na=False, regex=False)
            | orders["buyer_city"].fillna("").str.lower().str.contains(s, na=False, regex=False)
        )
        filtered = orders[mask]
    else:
        filtered = orders  # orders zijn doorgaans veel minder dan boeken, dus dit is prima om standaard te tonen

    # Meest recente order bovenaan
    filtered = filtered.sort_values("order_date", ascending=False, na_position="last")

    if search and filtered.empty:
        st.warning("Geen orders gevonden voor deze zoekterm.")
    else:
        st.caption(f"{len(filtered)} resultaat/resultaten")
        order_options = {
            f"{format_order_datetime(row['order_date'])} — {row['book_title']} — {_s(row['buyer_city']) or 'onbekende plaats'}": row["id"]
            for _, row in filtered.iterrows()
        }
        option_labels = list(order_options.keys())
        default_index = 0
        if preselect_id is not None:
            for i, _id in enumerate(order_options.values()):
                if _id == preselect_id:
                    default_index = i
                    break
        chosen_label = st.selectbox(
            "Kies een order", option_labels, index=default_index, key="order_search_select"
        )
        chosen_id = order_options[chosen_label]
        o = orders[orders["id"] == chosen_id].iloc[0]

        st.markdown(f"## {o['book_title']}")

        image_urls = get_all_image_urls(o["book_id"]) if pd.notna(o["book_id"]) else []
        _is_kaart = _s(o.get("book_author")) == "Ansichtkaart"   # webshop-order voor een ansichtkaart (kaartnummer staat in book_ean)

        image_col, info_col1, info_col2 = st.columns([1, 1, 1])
        with image_col:
            if _is_kaart:
                _voorkant = None
                try:
                    _voorkant = K.get_scans(_s(o["book_ean"]))[0]
                except Exception:
                    pass
                if _voorkant:
                    st.image(K.verklein_scan(_voorkant, 640), width=320)
                else:
                    st.caption("De kaart staat niet meer in de database (kaarten met voorraad 0 worden na drie weken opgeruimd).")
            elif image_urls:
                st.markdown(
                    f'<img src="{image_urls[0]}" style="height:320px; width:auto; max-width:100%; object-fit:contain;" />',
                    unsafe_allow_html=True,
                )
            else:
                st.caption("Geen afbeelding beschikbaar (boek mogelijk verkocht/verwijderd vóór sync, of nog niet gesynchroniseerd).")
        with info_col1:
            # Bol-orders bevatten geen auteur: dan halen we die uit het boek zelf (via boek-id, anders via ISBN).
            _author = o["book_author"]
            if (_author is None or pd.isna(_author) or not str(_author).strip()) and "author" in books.columns:
                _m = books[books["id"] == o["book_id"]] if pd.notna(o["book_id"]) else books.iloc[0:0]
                if _m.empty and pd.notna(o["book_ean"]) and str(o["book_ean"]).strip():
                    _m = books[books["ean"].astype(str) == str(o["book_ean"]).strip()]
                if not _m.empty and pd.notna(_m.iloc[0]["author"]):
                    _author = _m.iloc[0]["author"]
            st.markdown(f"**Auteur:** {na(_author)}")
            st.markdown(f"**{'Kaartnummer' if _is_kaart else 'ISBN'}:** {format_isbn(o['book_ean'])}")
            _loc = books.loc[books["id"] == o["book_id"], "location"] if pd.notna(o["book_id"]) and "location" in books.columns else []
            _loc = _s(_loc.iloc[0]) if len(_loc) else ""
            st.markdown(f"**Locatie:** {_loc or '–'}")
            st.markdown(f"**{'Prijs kaart' if _is_kaart else 'Prijs boek'}:** €{format_price(o['book_price'])}")
            st.markdown(f"**Verzendkosten:** €{format_price(o['book_shipping_cost'])}")
            st.markdown(f"**Totaal (omzet):** €{format_price(o['revenue'])}")
        with info_col2:
            st.markdown(f"**Status:** {format_order_status(o['status'])}")
            st.markdown(f"**Waar:** {_PLATFORM_NAMES.get(_s(o.get('platform')), 'Boekwinkeltjes')}")
            st.markdown(f"**Betaalstatus:** {format_payment_status(o['online_payment_status'])}")
            st.markdown(f"**Datum:** {format_order_datetime(o['order_date'])}")
            st.markdown(f"**Notitie:** {_s(o['note']) or '–'}")

        # Webshop-bestellingen krijgen hun status nergens anders: hier kies je zelf de status (verstuurd, reeds verkocht, geannuleerd, enz.).
        if _s(o.get("platform")) == "Webshop":
            _shop_nr = (-int(o["id"]) - 3_000_000_000) // 1000
            _lo, _hi = -(3_000_000_000 + _shop_nr * 1000 + 999), -(3_000_000_000 + _shop_nr * 1000)
            st.write("")
            # Alle statussen (dezelfde als bij Boekwinkeltjes), bijvoorbeeld 'Reeds verkocht / boek onvindbaar' als je een boek
            # niet meer hebt en het bedrag hebt teruggestort. Zo'n bestelling telt dan niet meer mee in de omzet.
            _current = o["status"] if o["status"] in WEBSHOP_STATUS_CHOICES else "wait_for_shipping"
            _sc1, _sc2, _ = st.columns([2, 1, 6], vertical_alignment="bottom")
            _chosen = _sc1.selectbox("Status wijzigen", WEBSHOP_STATUS_CHOICES, index=WEBSHOP_STATUS_CHOICES.index(_current),
                                     format_func=format_order_status, key=f"status_pick_{o['id']}_{o['status']}")
            _sc2.button("Status opslaan", key=f"status_save_{o['id']}", on_click=_set_webshop_status, args=(_lo, _hi, _chosen),
                        disabled=_chosen == o["status"])

        st.markdown("**Koper:**")
        buyer_name =_s(o["buyer_name"]) or f"{_s(o['buyer_first_name'])} {_s(o['buyer_last_name'])}".strip()
        st.write(buyer_name or "—")
        st.write(_s(o["buyer_email"]) or "—")
        st.write(_s(o["buyer_phone"]) or "—")

        st.markdown("**Adres:**")
        address_line = f"{_s(o['buyer_street'])} {_s(o['buyer_number'])}{_s(o['buyer_number_extra'])}".strip()
        st.write(address_line or "—")
        st.write(f"{_s(o['buyer_zip_code'])} {_s(o['buyer_city'])}".strip() or "—")
        st.write(_s(o["buyer_country"]) or "—")

        if not _is_kaart:
            st.caption(f"Laatst gesynchroniseerd met Boekwinkeltjes: {format_datetime_nl(o['last_synced_at'])}")


# ---------- Picklist onderaan de pagina, onder de orderdetails ----------
st.divider()
import datetime as _dt
_since = None
if st.session_state.get("pick_filter_on"):
    _since = _dt.datetime.combine(st.session_state.get("pick_since_date") or _dt.date.today(),
                                  st.session_state.get("pick_since_time") or _dt.time(0, 0))
_pick = _picklist_rows(orders, books, _since)
with st.expander(f"📋 Picklist ({len(_pick)} {'item' if len(_pick) == 1 else 'items'} te verzenden)", expanded=False):
    _f1, _f2, _f3 = st.columns([2, 1, 1])
    _f1.checkbox("Alleen orders na een bepaalde datum en tijd", key="pick_filter_on")
    if st.session_state.get("pick_filter_on"):
        _f2.date_input("Datum", value=_dt.date.today(), key="pick_since_date", format="DD-MM-YYYY")
        _f3.time_input("Tijd", value=_dt.time(0, 0), key="pick_since_time", step=300)
    if not _pick:
        st.info("Geen items te verzenden met dit filter." if _since else "Er is niets te verzenden: alle bestelde items zijn verstuurd.")
    else:
        _now = _dt.datetime.now(ZoneInfo("Europe/Amsterdam"))
        _heading = f"{_now:%d-%m-%Y %H:%M} · {len(_pick)} {'item' if len(_pick) == 1 else 'items'}" + (f" · orders na {_since:%d-%m-%Y %H:%M}" if _since else "")
        st.dataframe(pd.DataFrame(_pick, columns=["Locatie", "Titel", "Auteur", "Shop"]), hide_index=True, width="stretch")
        _png = _picklist_png(_pick, _heading)
        _name = f"picklist_{_now:%Y-%m-%d_%H%M}.png"
        _c1, _c1b, _c2, _c3 = st.columns(4)
        _c1.download_button("⬇️ Download als plaatje", _png, file_name=_name, mime="image/png", width="stretch")
        _c1b.download_button("⬇️ Download als Xlsx", _picklist_xlsx(_pick), file_name=_name.replace(".png", ".xlsx"),
                             mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", width="stretch")
        if _c2.button("✉️ Mail naar beheerder", width="stretch", key="picklist_mail"):
            try:
                st.success(f"Verstuurd naar {_mail_picklist(_png, _name, _heading)}.")
            except Exception as exc:
                st.error(f"Mailen lukte niet: {exc}")
        with _c3:
            import base64
            import streamlit.components.v1 as components
            _b64 = base64.b64encode(_png).decode()
            components.html(
                f"""<button id="b" style="width:100%;padding:0.45rem;font:inherit;border:1px solid #ccc;border-radius:0.5rem;background:#fff;cursor:pointer">📤 Delen (WhatsApp, Signal…)</button>
<div id="m" style="font:13px sans-serif;color:#555;margin-top:4px"></div>
<script>
const b64="{_b64}", name="{_name}";
document.getElementById('b').onclick=async()=>{{
  try {{
    const bin=atob(b64), arr=new Uint8Array(bin.length); for(let i=0;i<bin.length;i++) arr[i]=bin.charCodeAt(i);
    const file=new File([arr],name,{{type:'image/png'}});
    if(navigator.canShare && navigator.canShare({{files:[file]}})) {{ await navigator.share({{files:[file],title:'Picklist'}}); }}
    else {{ document.getElementById('m').textContent='Delen kan hier niet: download het plaatje en deel het vanuit je galerij.'; }}
  }} catch(e) {{ document.getElementById('m').textContent='Delen lukte niet: download het plaatje en deel het vanuit je galerij.'; }}
}};
</script>""",
                height=80,
            )
        st.image(_png, caption="Zo ziet het plaatje eruit", width="stretch")
