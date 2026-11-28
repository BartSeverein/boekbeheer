"""
zoekdienst_vergelijken.py — vergelijkt de lijst 'Gezochte boeken' van boekenzoekdienst.nl met onze voorraad.

Alleen lezen: er wordt niets in de database of op de site gewijzigd. Het haalt de lijst pagina voor pagina op
(rustig, 1 seconde tussen pagina's), vergelijkt op titel en auteur (spelfouten en andere schrijfwijzen worden
tot op zekere hoogte opgevangen) en toont de treffers met een link om te reageren.

Gebruik:  python zoekdienst_vergelijken.py [--paginas 40] [--min-titel 0.82] [--alles]
          --alles toont ook zwakkere treffers (titel lijkt, auteur niet).
"""
import argparse
import re
import time
import unicodedata
from difflib import SequenceMatcher
from html.parser import HTMLParser

import requests

from db import get_connection

BASE = "https://www.boekenzoekdienst.nl"


class _Rows(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell, self._href = [], None, None, None

    def handle_starttag(self, tag, attrs):
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
            self._href = None
        elif tag == "a" and self._cell is not None:
            self._href = dict(attrs).get("href") or self._href

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append((" ".join("".join(self._cell).split()), self._href))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None


def _norm(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def haal_lijst(max_paginas):
    wensen = []
    for n in range(1, max_paginas + 1):
        resp = requests.get(f"{BASE}/searchedbooks/{n}", timeout=30,
                            headers={"User-Agent": "Mozilla/5.0 (boekenzoekdienst-vergelijker)"})
        if not resp.ok:
            break
        p = _Rows()
        p.feed(resp.text)
        pagina = []
        for row in p.rows:
            cells = [c[0] for c in row]
            if len(cells) >= 5 and re.fullmatch(r"\d{2}-\d{2}-\d{4}", cells[3]):
                link = row[4][1] or ""
                pagina.append({"auteur": cells[0], "titel": cells[1], "uitgever": cells[2], "datum": cells[3],
                               "door": cells[4], "link": link if link.startswith("http") else BASE + link if link else ""})
        if not pagina:
            break
        wensen += pagina
        time.sleep(1)
    return wensen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=40)
    ap.add_argument("--min-titel", type=float, default=0.82)
    ap.add_argument("--alles", action="store_true")
    args = ap.parse_args()

    wensen = haal_lijst(args.paginas)
    print(f"{len(wensen)} gezochte boeken opgehaald")
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("""SELECT id, title, author, price, location, amount FROM books
                       WHERE COALESCE(amount, 0) > 0 AND COALESCE(pending_create, FALSE) = FALSE
                         AND COALESCE(queued, FALSE) = FALSE AND COALESCE(title, '') <> ''""")
        boeken = cur.fetchall()
    conn.close()
    voorraad = [(b, _norm(b["title"]), set(_norm(b["author"]).split())) for b in boeken]
    print(f"{len(voorraad)} boeken in voorraad\n")

    treffers = 0
    for w in wensen:
        wt = _norm(w["titel"])
        wa = [t for t in _norm(w["auteur"]).split() if len(t) > 1]
        if len(wt) < 4:
            continue
        gevonden = []
        for b, bt, ba in voorraad:
            sm = SequenceMatcher(None, wt, bt)
            if sm.real_quick_ratio() < args.min_titel or sm.quick_ratio() < args.min_titel:
                continue
            r = sm.ratio()
            if r < args.min_titel:
                continue
            achternaam = wa[-1] if wa else ""
            auteur_ok = bool(achternaam) and (achternaam in ba or any(SequenceMatcher(None, achternaam, x).ratio() >= 0.85 for x in ba))
            if auteur_ok or args.alles:
                gevonden.append((r, auteur_ok, b))
        for r, auteur_ok, b in sorted(gevonden, key=lambda x: -x[0])[:3]:
            treffers += 1
            print(f"{'✅' if auteur_ok else '❓'} Gezocht door {w['door']} ({w['datum']}): {w['auteur']} — {w['titel']}"
                  + (f" ({w['uitgever']})" if w['uitgever'] != 'n.v.t.' else ""))
            print(f"    Wij hebben: {b['author']} — {b['title']}  €{float(b['price']):.2f}  boek {b['id']}  locatie {b['location'] or '-'}  (titel {r:.0%})")
            print(f"    Reageren: {w['link']}\n")
    print(f"Klaar: {treffers} treffer(s) bij {len(wensen)} zoekopdrachten.")


if __name__ == "__main__":
    main()
