"""
gewicht_aanvullen.py — vult het gewicht (books.weight_g, in gram) aan voor bestaande boeken.

Bronnen, in deze volgorde: Bol-catalogus, Open Library, en (alleen met --isbndb-max N) ISBNdb. AbeBooks heeft geen API
en het Commissariaat voor de Media geeft geen gewicht, die vallen af. Het schrijft ALLEEN naar books.weight_g
(draai eerst boeken_gewicht.sql). Verzendkosten en klasse worden hier NIET aangepast: boeken waarvan de klasse te laag is voor
het gewicht vind je op Boekdetails met het filter "Verzendkosten te laag voor het gewicht".
Boeken zonder gevonden gewicht krijgen 0 en worden niet opnieuw geprobeerd.

Gebruik:
    python gewicht_aanvullen.py --dry-run --limit 20
    python gewicht_aanvullen.py --limit 500 --isbndb-max 100
    python gewicht_aanvullen.py                     # alle boeken met voorraad, zonder ISBNdb
Opnieuw draaien is veilig: het gaat verder waar het gebleven was.
"""
import argparse
import os
import re
import time

import requests

import bol_client
from db import get_connection

WEIGHT_PLAUSIBLE_G = (20, 10000)
_UNITS = (
    ("kilogram", 1000.0), ("kilo", 1000.0), ("kg", 1000.0), ("gram", 1.0), ("grams", 1.0), ("gr", 1.0), ("g", 1.0),
    ("pounds", 453.592), ("pound", 453.592), ("lbs", 453.592), ("lb", 453.592), ("ounces", 28.3495), ("ounce", 28.3495), ("oz", 28.3495),
)


def parse_weight_to_grams(value, unit=None):
    """Zelfde logica als in dashboard/common.py: '1.1 Pounds', '500 g', '0,5 kg'; kaal getal < 10 = kilo, anders gram."""
    if value is None:
        return None
    text = str(value).strip().lower().replace(",", ".")
    if unit:
        text = f"{text} {str(unit).strip().lower()}"
    m = re.search(r"weight\W*([\d.]+)\s*([a-z]+)?", text) or re.search(r"([\d.]+)\s*([a-z]+)?", text)
    if not m:
        return None
    try:
        number = float(m.group(1).rstrip("."))
    except ValueError:
        return None
    word = (m.group(2) or "").strip()
    factor = next((f for name, f in _UNITS if word == name), None)
    if factor is None:
        factor = 1000.0 if number < 10 else 1.0
    grams = int(round(number * factor))
    return grams if WEIGHT_PLAUSIBLE_G[0] <= grams <= WEIGHT_PLAUSIBLE_G[1] else None


def from_bol(ean):
    """(gram of None, status) met status 'ok', 'unknown' of 'error'."""
    try:
        resp = requests.get(f"https://api.bol.com/retailer/content/catalog-products/{ean}",
                            headers={"Accept": "application/vnd.retailer.v10+json", "Accept-Language": "nl",
                                     "Authorization": f"Bearer {bol_client._get_access_token()}"}, timeout=20)
    except requests.RequestException:
        return None, "error"
    if resp.status_code == 404:
        return None, "unknown"
    if resp.status_code == 429 or resp.status_code >= 500:
        return None, "error"
    if not resp.ok:
        return None, "unknown"
    try:
        data = resp.json()
    except ValueError:
        return None, "error"
    product = (data.get("products") or [None])[0] if isinstance(data, dict) and "products" in data else data
    for attr in (product or {}).get("attributes") or []:
        attr_id = (attr.get("id") or "").lower()
        if "gewicht" in attr_id or "weight" in attr_id:
            v = (attr.get("values") or [{}])[0]
            g = parse_weight_to_grams(v.get("value"), v.get("unitId") or v.get("unit"))
            if g:
                return g, "ok"
    return None, "unknown"


def from_openlibrary(isbn):
    try:
        resp = requests.get("https://openlibrary.org/api/books",
                            params={"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"}, timeout=10)
        if resp.ok:
            w = ((resp.json() or {}).get(f"ISBN:{isbn}") or {}).get("weight")
            return parse_weight_to_grams(w) if w else None
    except (requests.RequestException, ValueError):
        pass
    return None


def from_isbndb(isbn, key):
    try:
        resp = requests.get(f"https://api2.isbndb.com/book/{isbn}",
                            headers={"Authorization": key, "Accept": "application/json"}, timeout=15)
    except requests.RequestException:
        return None
    if not resp.ok:
        return None
    try:
        book = (resp.json() or {}).get("book") or {}
    except ValueError:
        return None
    ds = book.get("dimensions_structured")
    w = ds.get("weight") if isinstance(ds, dict) else None
    g = parse_weight_to_grams(w.get("value"), w.get("unit")) if isinstance(w, dict) else None
    if g is None and book.get("dimensions") and "weight" in str(book["dimensions"]).lower():
        g = parse_weight_to_grams(book["dimensions"])
    if g is None and book.get("weight"):
        g = parse_weight_to_grams(book["weight"])
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--isbndb-max", type=int, default=0, help="maximaal aantal ISBNdb-opzoekingen (0 = ISBNdb niet gebruiken)")
    args = ap.parse_args()
    isbndb_key = os.environ.get("ISBNDB_API_KEY") if args.isbndb_max else None

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_g INTEGER")
        conn.commit()
        cur.execute("""SELECT id, ean FROM books
                       WHERE COALESCE(amount, 0) > 0 AND weight_g IS NULL AND ean ~ '^[0-9]{13}$' ORDER BY id""")
        todo = list(cur.fetchall())
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(todo)} boeken te controleren" + (" (proef, er wordt niets opgeslagen)" if args.dry_run else ""))

    stats = {"bol": 0, "openlibrary": 0, "isbndb": 0, "onbekend": 0}
    isbndb_used = errors = 0
    for n, r in enumerate(todo, 1):
        grams, source = None, None
        g, status = from_bol(r["ean"])
        if status == "error":
            errors += 1
            time.sleep(5)
            if errors >= 10:
                print("Te veel fouten achter elkaar; gestopt. Later opnieuw draaien.")
                break
            continue
        errors = 0
        if g:
            grams, source = g, "bol"
        if grams is None:
            g = from_openlibrary(r["ean"])
            if g:
                grams, source = g, "openlibrary"
        if grams is None and isbndb_key and isbndb_used < args.isbndb_max:
            isbndb_used += 1
            g = from_isbndb(r["ean"], isbndb_key)
            if g:
                grams, source = g, "isbndb"
        stats[source or "onbekend"] += 1
        if not args.dry_run:
            with conn.cursor() as cur:
                cur.execute("UPDATE books SET weight_g = %s WHERE id = %s", (grams or 0, r["id"]))
            if n % 25 == 0:
                conn.commit()
        elif n <= 20:
            print(r["id"], r["ean"], grams, source)
        if n % 100 == 0:
            print(f"  {n}/{len(todo)}: {stats}")
        time.sleep(0.4)
    if not args.dry_run:
        conn.commit()
    conn.close()
    print(f"Klaar: {stats} (ISBNdb-opzoekingen: {isbndb_used}).")


if __name__ == "__main__":
    main()
