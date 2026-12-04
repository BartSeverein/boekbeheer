"""
lange_beschrijving_vertalen.py — vertaalt Engelstalige lange beschrijvingen (books.long_description) via DeepL naar het Nederlands.

Welke boeken: lange beschrijving met minstens 3 Engelse en meer Engelse dan Nederlandse standaardwoorden (zelfde telling als de
query in het dashboard-gesprek). De Engelse originele tekst blijft bewaard in shop_translations (lang 'en'), zodat de webshop hem
als Engelse versie kan gebruiken en de vertaling altijd terug te draaien is.

Veiligheid:
  - Eerst telt het script het aantal tekens; boven --max-tekens (standaard 200000) stopt het zonder iets te doen.
  - Bij DeepL-fout 456 (tegoed op) of 429 stopt het netjes; opnieuw draaien gaat verder waar het bleef (vertaalde boeken
    zijn Nederlands en komen niet meer in de selectie).
  - Boeken die al bij Boekwinkeltjes staan krijgen pending_push, tenzij push_enabled uit staat of het boek in de wachtrij zit.

Gebruik:
    python lange_beschrijving_vertalen.py --dry-run --limit 10     # toont voorbeelden, schrijft niets
    python lange_beschrijving_vertalen.py --limit 50
    python lange_beschrijving_vertalen.py                           # alles (binnen --max-tekens)
Sleutel: DEEPL_API_KEY of WEBSHOP_DEEPL_KEY (een sleutel op ':fx' gebruikt de gratis API).
"""
import argparse
import hashlib
import os
import time

import requests

from db import get_connection

EN_WORDS = r"\y(the|and|of|with|this|that|for|was|are|his|her|from|which|by|as|an|has|have|it|in|to)\y"
NL_WORDS = r"\y(de|het|een|van|en|met|voor|dat|niet|zijn|op|ook|aan|door|naar|bij|uit|over|deze|wordt)\y"

SELECT_SQL = f"""
SELECT b.id, b.book_number, b.title, b.long_description
FROM books b
CROSS JOIN LATERAL (SELECT count(*) AS n FROM regexp_matches(b.long_description, %(en)s, 'gi')) en
CROSS JOIN LATERAL (SELECT count(*) AS n FROM regexp_matches(b.long_description, %(nl)s, 'gi')) nl
WHERE b.id > 0 AND COALESCE(btrim(b.long_description), '') <> '' AND en.n >= 3 AND en.n > nl.n
ORDER BY b.id
"""


def deepl_en_to_nl(text, key):
    host = "api-free.deepl.com" if key.endswith(":fx") else "api.deepl.com"
    resp = requests.post(f"https://{host}/v2/translate", headers={"Authorization": f"DeepL-Auth-Key {key}"},
                         data={"text": text, "source_lang": "EN", "target_lang": "NL", "preserve_formatting": "1"}, timeout=60)
    if resp.status_code in (429, 456):
        raise RuntimeError(f"DeepL meldt HTTP {resp.status_code} (tegoed op of te veel aanvragen)")
    resp.raise_for_status()
    return resp.json()["translations"][0]["text"]


def store_english(cur, nl_text, en_text):
    cur.execute("""CREATE TABLE IF NOT EXISTS shop_translations (
                       lang TEXT NOT NULL, src_hash TEXT NOT NULL, src TEXT NOT NULL, tgt TEXT NOT NULL,
                       created_at TIMESTAMPTZ NOT NULL DEFAULT now(), PRIMARY KEY (lang, src_hash))""")
    cur.execute("INSERT INTO shop_translations (lang, src_hash, src, tgt) VALUES ('en', %s, %s, %s) ON CONFLICT DO NOTHING",
                (hashlib.sha1(nl_text.encode("utf-8")).hexdigest(), nl_text, en_text))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-tekens", type=int, default=200000)
    args = ap.parse_args()

    key = os.environ.get("DEEPL_API_KEY") or os.environ.get("WEBSHOP_DEEPL_KEY") or ""
    if not key and not args.dry_run:
        raise SystemExit("Geen DeepL-sleutel (DEEPL_API_KEY of WEBSHOP_DEEPL_KEY) gevonden.")

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute(SELECT_SQL, {"en": EN_WORDS, "nl": NL_WORDS})
        books = cur.fetchall()
    total_chars = sum(len(b["long_description"]) for b in books)
    print(f"{len(books)} boeken met een Engelse lange beschrijving, samen {total_chars} tekens.")
    if args.limit:
        books = books[: args.limit]
    chars = sum(len(b["long_description"]) for b in books)
    print(f"In deze run: {len(books)} boeken, {chars} tekens.")
    if chars > args.max_tekens:
        raise SystemExit(f"Dat is meer dan --max-tekens ({args.max_tekens}); er is niets vertaald. Gebruik --limit of een hogere grens.")

    done = 0
    for b in books:
        en_text = b["long_description"].strip()
        if args.dry_run:
            print(f"\n[{b['book_number']}] {b['title']}\n  EN: {en_text[:160]}")
            if key:
                try:
                    print(f"  NL: {deepl_en_to_nl(en_text[:400], key)[:160]}")
                except Exception as exc:
                    print(f"  (proefvertaling mislukt: {exc})")
            continue
        try:
            nl_text = deepl_en_to_nl(en_text, key)
        except RuntimeError as exc:
            print(f"Gestopt: {exc}. {done} boeken vertaald; draai opnieuw om verder te gaan.")
            break
        except requests.RequestException as exc:
            print(f"Boek {b['book_number']} overgeslagen (DeepL-fout: {exc})")
            continue
        with conn.cursor() as cur:
            store_english(cur, nl_text, en_text)
            cur.execute(
                "UPDATE books SET long_description = %(t)s, pending_push = CASE WHEN id > 0 AND COALESCE(push_enabled, TRUE) "
                "AND NOT COALESCE(queued, FALSE) THEN TRUE ELSE pending_push END WHERE id = %(id)s",
                {"t": nl_text, "id": b["id"]})
        conn.commit()
        done += 1
        time.sleep(0.2)
    print(f"Klaar: {done} lange beschrijvingen vertaald." if not args.dry_run else "\nProefrun: niets opgeslagen.")


if __name__ == "__main__":
    main()
