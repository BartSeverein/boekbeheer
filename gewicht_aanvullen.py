"""
gewicht_aanvullen.py — vult het gewicht (books.weight_g, in gram) aan voor bestaande boeken.

Bronnen, in deze volgorde: Bol-catalogus, Open Library. ISBNdb en AbeBooks doen niet mee (het Commissariaat voor de Media
geeft geen gewicht). Lukt het zo niet, dan wordt het gewicht geschat uit pagina's en vorm (zie schat_gewicht), en
books.weight_estimated = TRUE gezet. Het schrijft ALLEEN naar books.weight_g en books.weight_estimated (draai eerst
boeken_gewicht.sql). Verzendkosten en klasse worden hier NIET aangepast: boeken waarvan de klasse te laag is voor het
gewicht vind je op Boekdetails met het filter "Verzendkosten te laag voor het gewicht".

Boeken zonder gevonden gewicht krijgen eerst 0. Boeken zonder geldig 13-cijferig ISBN worden niet opgezocht, alleen geschat. Boeken met gewicht 0 en nog zonder schatting worden bij elke run opnieuw
bekeken voor een schatting (zonder aanroepen naar Bol of Open Library), zodat ze ook worden geschat als de pagina's later
bekend worden.

Gebruik:
    python gewicht_aanvullen.py --dry-run --limit 20
    python gewicht_aanvullen.py --limit 500
    python gewicht_aanvullen.py                     # alle boeken met voorraad
Opnieuw draaien is veilig: het gaat verder waar het gebleven was.
"""
import argparse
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


_PAGES_RE = re.compile(r"(\d{1,5})\s*(?:pp|pag|pagina'?s|blz)\b\.?", re.I)
_HARD_RE = re.compile(r"\b(gebonden|hardcover|hardback)\b", re.I)
_SOFT_RE = re.compile(r"\b(paperback|softcover|pocket)\b", re.I)
_SHEET_M2 = {"A5": 0.148 * 0.210, "A4": 0.210 * 0.297}
_COVER_G_A5 = {"paperback": 40, "gebonden": 225}


def schat_gewicht(short_description, pages_col, big):
    """Papier 90 g/m², een blad = 2 pagina's, A5 (busstuk) of A4 (groter), plus omslag: paperback 40 g, gebonden 225 g (A5; A4 naar
    verhouding van de oppervlakte). None als pagina's of vorm ontbreken. Zelfde regels als estimate_weight_g in dashboard/common.py."""
    text = short_description or ""
    pages = pages_col if pages_col and pages_col > 0 else None
    if pages is None:
        m = _PAGES_RE.search(text)
        pages = int(m.group(1)) if m else None
    kind = "gebonden" if _HARD_RE.search(text) else ("paperback" if _SOFT_RE.search(text) else None)
    if not pages or kind is None or pages > 5000:
        return None
    area = _SHEET_M2["A4" if big else "A5"]
    grams = int(round((pages / 2.0) * area * 90 + _COVER_G_A5[kind] * (area / _SHEET_M2["A5"])))
    return grams if WEIGHT_PLAUSIBLE_G[0] <= grams <= WEIGHT_PLAUSIBLE_G[1] else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_g INTEGER")
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_estimated BOOLEAN")
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS pages INTEGER")
        conn.commit()
        cur.execute("SELECT value FROM app_settings WHERE key = 'bw_shipping_briefpost'")
        row = cur.fetchone()
        try:
            briefpost = float(str((row["value"] if row else "")).replace(",", "."))
            if not 0 < briefpost < 1000:
                raise ValueError
        except (ValueError, TypeError):
            briefpost = 3.95
        # Nieuw: weight_g IS NULL (opzoeken, daarna zo nodig schatten). Eerder niets gevonden: weight_g = 0 zonder schatting
        # (alleen opnieuw schatten, geen aanroepen naar Bol of Open Library).
        cur.execute("""SELECT id, ean, short_description, pages, shipping_cost, weight_g FROM books
                       WHERE COALESCE(amount, 0) > 0
                         AND (weight_g IS NULL OR (weight_g = 0 AND weight_estimated IS NULL)) ORDER BY id""")
        todo = list(cur.fetchall())
    if args.limit:
        todo = todo[:args.limit]
    print(f"{len(todo)} boeken te controleren" + (" (proef, er wordt niets opgeslagen)" if args.dry_run else ""))

    stats = {"bol": 0, "openlibrary": 0, "geschat": 0, "onbekend": 0}
    errors = 0
    for n, r in enumerate(todo, 1):
        grams, source = None, None
        has_isbn = bool(re.fullmatch(r"[0-9]{13}", str(r["ean"] or "")))
        if r["weight_g"] is None and has_isbn:    # nog niet opgezocht: Bol, dan Open Library (zonder geldig ISBN alleen schatten)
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
            else:
                g = from_openlibrary(r["ean"])
                if g:
                    grams, source = g, "openlibrary"
            time.sleep(0.4)   # rustig aan richting Bol
        estimated = False
        if grams is None:
            big = float(r["shipping_cost"] or 0) > briefpost + 0.005   # groter dan een busstuk: A4, anders A5
            grams = schat_gewicht(r["short_description"], r["pages"], big)
            if grams:
                source, estimated = "geschat", True
        stats[source or "onbekend"] += 1
        if not args.dry_run:
            if grams or r["weight_g"] is None:
                with conn.cursor() as cur:
                    cur.execute("UPDATE books SET weight_g = %s, weight_estimated = %s WHERE id = %s",
                                (grams or 0, True if estimated else (False if grams else None), r["id"]))
            if n % 25 == 0:
                conn.commit()
        elif n <= 20:
            print(r["id"], r["ean"], grams, source)
        if n % 100 == 0:
            print(f"  {n}/{len(todo)}: {stats}")
    if not args.dry_run:
        conn.commit()
    conn.close()
    print(f"Klaar: {stats}.")


if __name__ == "__main__":
    main()
