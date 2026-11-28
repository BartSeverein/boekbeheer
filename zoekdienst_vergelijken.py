"""
zoekdienst_vergelijken.py — vergelijkt de lijst 'Gezochte boeken' van boekenzoekdienst.nl met onze voorraad.

Alleen lezen: er wordt niets in de database of op de site gewijzigd. Het haalt de lijst pagina voor pagina op
(rustig, 1 seconde tussen pagina's), vergelijkt op titel en auteur (spelfouten en andere schrijfwijzen worden
tot op zekere hoogte opgevangen) en toont de treffers met een link om te reageren.

Gebruik:  python zoekdienst_vergelijken.py [--paginas 40] [--min-titel 0.82] [--alles] [--melden]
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


def _ad_id(w):
    m = re.search(r"/(\d+)\s*$", w.get("link") or "")
    return int(m.group(1)) if m else None


def haal_lijst(max_paginas, gezien=None):
    """Haalt pagina's op. Met 'gezien' (verzameling advertentie-id's) stopt het zodra een hele pagina al bekend is."""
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
        if gezien is not None and all(_ad_id(w) in gezien for w in pagina):
            break
        time.sleep(1)
    return wensen


def zoek_treffers(wensen, voorraad, min_titel, alles):
    """Geeft een lijst (wens, [(ratio, auteur_ok, boek), ...]) voor wensen met minstens één treffer."""
    uit = []
    for w in wensen:
        wt = _norm(re.sub(r"\([^)]*\)", " ", w["titel"]))   # '(Luzac)' e.d. is uitgever/druk, niet de titel
        wt_vol = _norm(w["auteur"] + " " + w["titel"])        # soms staat de titel bij de auteur ingevuld
        wa = [t for t in _norm(w["auteur"]).split() if len(t) > 1]
        if len(wt) < 4:
            continue
        achternaam = wa[-1] if wa else ""
        gevonden = []
        for b, bt, ba in voorraad:
            auteur_ok = bool(achternaam) and (achternaam in ba or any(SequenceMatcher(None, achternaam, x).ratio() >= 0.85 for x in ba))
            if len(bt) >= 10 and auteur_ok and (f" {bt} " in f" {wt} " or f" {bt} " in f" {wt_vol} "):
                gevonden.append((1.0, True, b))
                continue
            sm = SequenceMatcher(None, wt, bt)
            if sm.real_quick_ratio() < min_titel or sm.quick_ratio() < min_titel:
                continue
            r = sm.ratio()
            if r < min_titel:
                continue
            if auteur_ok or alles:
                gevonden.append((r, auteur_ok, b))
        if gevonden:
            uit.append((w, sorted(gevonden, key=lambda x: -x[0])[:3]))
    return uit


def opmaak(w, gevonden):
    regels = []
    for r, auteur_ok, b in gevonden:
        regels.append(f"{'✅' if auteur_ok else '❓'} Gezocht door {w['door']} ({w['datum']}): {w['auteur']} — {w['titel']}"
                      + (f" ({w['uitgever']})" if w['uitgever'] != 'n.v.t.' else ""))
        regels.append(f"    Wij hebben: {b['author']} — {b['title']}  €{float(b['price']):.2f}  boek {b['id']}  locatie {b['location'] or '-'}  (titel {r:.0%})")
        regels.append(f"    Reageren: {w['link']}\n")
    return "\n".join(regels)


def laad_voorraad():
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("""SELECT id, title, author, price, location, amount FROM books
                       WHERE COALESCE(amount, 0) > 0 AND COALESCE(pending_create, FALSE) = FALSE
                         AND COALESCE(queued, FALSE) = FALSE AND COALESCE(title, '') <> ''""")
        boeken = cur.fetchall()
    conn.close()
    return [(b, _norm(b["title"]), set(_norm(b["author"]).split())) for b in boeken]


def melden():
    """Uurlijkse controle: alleen NIEUWE zoekopdrachten bekijken; bij een treffer meteen een e-mail.
    Eerste keer (lege tabel): alles als 'gezien' vastleggen zonder mail, zodat je niet 951 oude meldingen krijgt."""
    from notifications import send_email
    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("CREATE TABLE IF NOT EXISTS zoekdienst_gezien (ad_id BIGINT PRIMARY KEY, gezien_op TIMESTAMPTZ DEFAULT now())")
        conn.commit()
        cur.execute("SELECT ad_id FROM zoekdienst_gezien")
        gezien = {int(r["ad_id"]) for r in cur.fetchall()}
    eerste = not gezien
    wensen = haal_lijst(40 if eerste else 6, None if eerste else gezien)
    nieuw = [w for w in wensen if _ad_id(w) is not None and _ad_id(w) not in gezien]
    print(f"{len(wensen)} opgehaald, {len(nieuw)} nieuw" + (" (eerste keer: alles vastleggen, geen mail)" if eerste else ""))
    if nieuw and not eerste:
        treffers = [(w, [g for g in gs if g[1]]) for w, gs in zoek_treffers(nieuw, laad_voorraad(), 0.82, False)]
        treffers = [(w, gs) for w, gs in treffers if gs]
        if treffers:
            body = "Er is een nieuwe zoekopdracht op boekenzoekdienst.nl waar we misschien een boek voor hebben. Snel reageren loont!\n\n"
            body += "\n".join(opmaak(w, gs) for w, gs in treffers)
            send_email("📚 Boekwinkel: iemand zoekt een boek dat we misschien hebben!", body)
            print(f"Mail verstuurd met {len(treffers)} treffer(s).")
        else:
            print("Geen treffers.")
    with conn.cursor() as cur:
        for w in nieuw:
            cur.execute("INSERT INTO zoekdienst_gezien (ad_id) VALUES (%s) ON CONFLICT DO NOTHING", (_ad_id(w),))
    conn.commit()
    conn.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--paginas", type=int, default=40)
    ap.add_argument("--min-titel", type=float, default=0.82)
    ap.add_argument("--alles", action="store_true")
    ap.add_argument("--melden", action="store_true", help="uurlijkse modus: alleen nieuwe zoekopdrachten, mail bij treffer")
    ap.add_argument("--test-mail", action="store_true", help="stuurt één nepmelding om te controleren dat de mail aankomt")
    args = ap.parse_args()
    if args.test_mail:
        from notifications import send_email
        proef = {"auteur": "Voorbeeld Auteur", "titel": "Voorbeeldboek", "uitgever": "n.v.t.", "datum": "01-01-2026",
                 "door": "Proefzoeker", "link": BASE + "/reagereradvertentie/0"}
        boek = {"author": "Auteur, Voorbeeld", "title": "Voorbeeldboek", "price": 9.95, "location": "0000A", "id": 0}
        body = ("DIT IS EEN PROEFMAIL: er is geen echte zoekopdracht.\n\n"
                "Er is een nieuwe zoekopdracht op boekenzoekdienst.nl waar we misschien een boek voor hebben. Snel reageren loont!\n\n"
                + opmaak(proef, [(1.0, True, boek)]))
        send_email("[PROEF] 📚 Boekwinkel: iemand zoekt een boek dat we misschien hebben!", body)
        print("Proefmail verstuurd.")
        return
    if args.melden:
        return melden()

    wensen = haal_lijst(args.paginas)
    print(f"{len(wensen)} gezochte boeken opgehaald")
    voorraad = laad_voorraad()
    print(f"{len(voorraad)} boeken in voorraad\n")
    treffers = zoek_treffers(wensen, voorraad, args.min_titel, args.alles)
    for w, gs in treffers:
        print(opmaak(w, gs))
    print(f"Klaar: {sum(len(g) for _, g in treffers)} treffer(s) bij {len(wensen)} zoekopdrachten.")


if __name__ == "__main__":
    main()
