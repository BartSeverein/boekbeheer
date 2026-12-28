"""
webshop/orders.py — betaalde webshop-bestellingen (uit shop.sqlite op de server) overnemen in de Postgres-database.

Dezelfde aanpak als bij Bol: elke eenheid wordt één rij in 'orders' (platform 'Webshop', negatief id), de voorraad gaat
precies één keer omlaag (stock_adjusted) en de nieuwe voorraad gaat naar Boekwinkeltjes.
"""
import datetime as dt
import sqlite3
from zoneinfo import ZoneInfo

AMS = ZoneInfo("Europe/Amsterdam")
INVITE_COUNTRIES = ("NL", "BE")   # WebwinkelKeur-uitnodigingen alleen naar kopers uit deze landen


def local_time(ts):
    """Unix-tijd -> Nederlandse kloktijd zonder tijdzone (zelfde formaat als Bol en Boekwinkeltjes)."""
    return dt.datetime.fromtimestamp(ts, AMS).strftime("%Y-%m-%d %H:%M:%S")

from .common import is_kaart_id, kaartnummer_uit_id

CARD_AUTHOR = "Ansichtkaart"   # in de orders-tabel herkennen we een kaartverkoop hieraan (book_id leeg, book_ean = kaartnummer)

WEBSHOP_ID_BASE = 3_000_000_000   # orders.id = -(BASE + shop_order_id * 1000 + eenheid_nr)


def shop_order_id_from(pg_id):
    return (-int(pg_id) - WEBSHOP_ID_BASE) // 1000


def _unit_price_cents(order, line):
    """Prijs van één exemplaar na kortingscode (type 'percent'); zelfde afronding als lib.php (half omhoog per prijs)."""
    price = int(line["price_cents"])
    if (order.get("discount_kind") == "percent") and int(order.get("discount_pct") or 0) > 0:
        price -= (price * int(order["discount_pct"]) + 50) // 100
    return price


def _discount_note(order):
    code = order.get("discount_code")
    if not code:
        return ""
    if order.get("discount_kind") == "shipping":
        return f" | Kortingscode {code}: gratis verzending"
    return f" | Kortingscode {code}: {int(order.get('discount_pct') or 0)}% korting"


def read_paid_orders(shop_db_path):
    con = sqlite3.connect(shop_db_path)
    con.row_factory = sqlite3.Row
    try:
        orders = [dict(r) for r in con.execute("SELECT * FROM orders WHERE status = 'paid' ORDER BY id")]
        for o in orders:
            o["lines"] = [dict(r) for r in con.execute("SELECT * FROM order_lines WHERE order_id = ? ORDER BY rowid", (o["id"],))]
    finally:
        con.close()
    return orders


def sync_intime_status(conn, shop_db_path, key, execute=True, log=print, get=None, invite=None):
    """
    Terugkoppeling van Intime: zodra daar voor een webshop-bestelling een label is gemaakt (er is dan een track-and-trace-code),
    gaat de bestelling in het dashboard van 'Wachten op verzending' naar 'Verstuurd en betaald' en komt de code in de notitie.
    Alleen bestellingen die nog op 'Wachten op verzending' staan worden aangepast; een handmatige keuze blijft dus staan.
    Geeft het aantal bijgewerkte bestellingen terug.
    """
    if not key:
        return 0
    if get is None:
        import requests

        def get(url):
            r = requests.get(url, headers={"X-API-KEY": key, "Accept": "application/json"}, timeout=20)
            return r.status_code, (r.json() if r.ok else None)
    changed = 0
    for o in read_paid_orders(shop_db_path):
        sid = o.get("intime_id")
        if not sid:
            continue
        units = [-(WEBSHOP_ID_BASE + o["id"] * 1000 + k) for k in range(sum(int(l["qty"]) for l in o["lines"]))]
        if not units:
            continue
        with conn.cursor() as cur:
            cur.execute("SELECT count(*) AS n FROM orders WHERE id = ANY(%(ids)s) AND status = 'wait_for_shipping'", {"ids": units})
            if not cur.fetchone()["n"]:
                continue
        try:
            code, data = get(f"https://api.intime.delivery/v1/shipping/shipments/{sid}")
        except Exception as exc:
            log(f"Intime: zending {sid} niet opgehaald ({exc}).")
            continue
        if code != 200 or not isinstance(data, dict):
            log(f"Intime: zending {sid} gaf HTTP {code}.")
            continue
        track = ((data.get("tracking") or {}).get("code") or "").strip()
        if not track:
            continue
        log(f"Intime: bestelling #{o['id']} heeft een label (code {track}), status status={data.get('status')}.")
        if execute:
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE orders SET status = 'shipped_paid', note = CASE WHEN COALESCE(note, '') = '' THEN %(t)s ELSE note || ' | ' || %(t)s END "
                    "WHERE id = ANY(%(ids)s) AND status = 'wait_for_shipping'",
                    {"t": f"Track & trace: {track}", "ids": units})
                changed_rows = cur.rowcount
            conn.commit()
            if invite and changed_rows:   # uitnodiging voor een beoordeling (WebwinkelKeur), één keer per bestelling
                try:
                    with conn.cursor() as cur:
                        cur.execute("SELECT buyer_email, buyer_name, buyer_country FROM orders WHERE id = ANY(%(ids)s) AND buyer_email IS NOT NULL LIMIT 1", {"ids": units})
                        buyer = cur.fetchone()
                    if buyer and buyer["buyer_email"]:
                        land = (buyer["buyer_country"] or "").strip().upper()
                        if land in INVITE_COUNTRIES:   # alleen kopers uit Nederland of België (volgens het adres van de bestelling)
                            invite(buyer["buyer_email"], buyer["buyer_name"], o["id"])
                        else:
                            log(f"WebwinkelKeur: geen uitnodiging voor bestelling #{o['id']} (land {land or 'onbekend'}).")
                except Exception as exc:   # een storing bij WebwinkelKeur mag de verzendstatus nooit tegenhouden
                    log(f"WebwinkelKeur: uitnodiging voor bestelling #{o['id']} overgeslagen ({exc}).")
        changed += 1
    return changed


def import_shop_orders(conn, shop_db_path, execute=True, update_book=None, log=print):
    """
    Geeft (nieuwe_orders, voorraad_verwerkt, aandachtspunten) terug. Met execute=False wordt niets geschreven.
    update_book(book_id, payload): stuurt de nieuwe voorraad naar Boekwinkeltjes (standaard api_client.update_book).
    """
    orders = read_paid_orders(shop_db_path)
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM orders WHERE platform = 'Webshop'")
        have = {int(r["id"]) for r in cur.fetchall()}
    new_orders, attention = 0, []
    rows = []
    for o in orders:
        k = 0
        first = True
        unit_ids = []
        for line in o["lines"]:
            for _ in range(int(line["qty"])):
                pid = -(WEBSHOP_ID_BASE + o["id"] * 1000 + k)
                unit_ids.append(pid)
                rows.append((o, line, pid, first))
                first = False
                k += 1
        is_new = bool(unit_ids) and not any(u in have for u in unit_ids)
        if is_new:
            new_orders += 1
        if is_new and o.get("attention"):
            attention.append(f"Webshop-bestelling #{o['id']}: {o['attention']}")
    todo = [r for r in rows if r[2] not in have]
    if not execute:
        return new_orders, 0, attention

    # Eerder overgenomen bestellingen stonden in UTC (2 uur te vroeg): elke run opnieuw gelijk zetten met de echte betaaltijd.
    for o, line, pid, first in rows:
        if pid in have:
            with conn.cursor() as cur:
                cur.execute("UPDATE orders SET order_date = %(d)s WHERE id = %(id)s AND order_date IS DISTINCT FROM %(d)s",
                            {"d": local_time(o["paid_at"] or o["created_at"]), "id": pid})

    for o, line, pid, first in todo:
        paid = local_time(o["paid_at"] or o["created_at"])
        note = (o.get("note") or "").strip()
        is_card = is_kaart_id(line["book_id"])
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO orders (id, order_date, status, online_payment_status, platform, stock_adjusted, book_id, book_title,
                    book_author, book_price, book_shipping_cost, book_ean, buyer_name, buyer_email, buyer_language, buyer_street,
                    buyer_zip_code, buyer_city, buyer_country, note, last_synced_at)
                VALUES (%(id)s, %(date)s, 'wait_for_shipping', 'paid', 'Webshop', FALSE, %(book_id)s, %(title)s, %(author)s, %(price)s,
                    %(ship)s, %(ean)s, %(name)s, %(email)s, 'nl', %(street)s, %(zip)s, %(city)s, %(country)s, %(note)s, now())
                ON CONFLICT (id) DO NOTHING
                """,
                {
                    # Een kaart heeft geen boek-id: de kaart zit in book_ean (kaartnummer) en de auteur is 'Ansichtkaart'.
                    "id": pid, "date": paid, "book_id": None if is_card else line["book_id"], "title": line["title"],
                    "author": CARD_AUTHOR if is_card else line["author"],
                    "price": _unit_price_cents(o, line) / 100, "ship": (o["ship_cents"] / 100) if first else 0,
                    "ean": (line["isbn"] or kaartnummer_uit_id(line["book_id"])) if is_card else line["isbn"],
                    "name": o["name"], "email": o["email"], "street": o["street"], "zip": o["postcode"], "city": o["city"],
                    "country": o["country"], "note": ((note + " | ") if note else "") + f"Webshop-bestelling #{o['id']}" + _discount_note(o) +
                    (f" — LET OP: {o['attention']}" if o.get("attention") else ""),
                },
            )
    conn.commit()

    if update_book is None:
        import api_client
        update_book = api_client.update_book

    with conn.cursor() as cur:
        cur.execute("SELECT id, book_id FROM orders WHERE platform = 'Webshop' AND COALESCE(stock_adjusted, FALSE) = FALSE AND book_id IS NOT NULL")
        pending = cur.fetchall()
    done = 0
    # Verkochte kaarten: de voorraad in de kaartentabel gaat één keer omlaag (geen push naar Boekwinkeltjes).
    with conn.cursor() as cur:
        cur.execute("SELECT id, book_ean FROM orders WHERE platform = 'Webshop' AND COALESCE(stock_adjusted, FALSE) = FALSE "
                    "AND book_id IS NULL AND book_author = %(a)s AND book_ean IS NOT NULL", {"a": CARD_AUTHOR})
        card_sales = cur.fetchall()
    for sale in card_sales:
        with conn.cursor() as cur:
            cur.execute("UPDATE kaarten SET amount = GREATEST(COALESCE(amount, 0) - 1, 0) WHERE kaartnummer = %(n)s", {"n": sale["book_ean"]})
            cur.execute("UPDATE orders SET stock_adjusted = TRUE WHERE id = %(id)s", {"id": sale["id"]})
        conn.commit()
        done += 1
    for sale in pending:
        with conn.cursor() as cur:
            cur.execute("SELECT amount, price FROM books WHERE id = %(id)s", {"id": sale["book_id"]})
            book = cur.fetchone()
            if book:
                new_amount = max((book["amount"] or 0) - 1, 0)
                cur.execute("UPDATE books SET amount = %(a)s WHERE id = %(id)s", {"a": new_amount, "id": sale["book_id"]})
                try:
                    payload = {"amount": new_amount}
                    if book["price"] is not None:
                        payload["price"] = float(book["price"])
                    update_book(sale["book_id"], payload)
                except Exception:
                    # Lukt het niet, dan pakt de gewone push het later op.
                    cur.execute("UPDATE books SET pending_push = TRUE WHERE id = %(id)s", {"id": sale["book_id"]})
            cur.execute("UPDATE orders SET stock_adjusted = TRUE WHERE id = %(id)s", {"id": sale["id"]})
        conn.commit()
        done += 1
    return new_orders, done, attention
