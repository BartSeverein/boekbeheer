"""
verzendklasse_bepalen.py — deelt alle bestaande boeken in een van de drie verzendklassen in, op basis van het gewicht plus verpakking.

Klassen (opgeslagen als books.shipping_format, het Boekwinkeltjes-verzendformaat):
    1 = kan door de brievenbus (boek tot 600 g en gewicht + envelop <= 1 kg)
    3 = kan niet door de brievenbus, onder 2 kg
    4 = kan niet door de brievenbus, zwaarder (gewicht + verpakking >= 2 kg)
De verpakkingsgewichten en verzendbedragen komen uit de instellingen op 'Hulp en instellingen'.

Regels
- Boek met gevonden of zelf ingevuld gewicht (books.weight_g > 0): de klasse volgt het gewicht, omhoog en omlaag. Naar de
  brievenbus gaat een boek op grond van het gewicht alleen tot 600 g (dikte, max 3,2 cm). Tussen 600 g en het gewicht waarbij
  boek + envelop boven 1 kg komt, beslist het gewicht niets: de klasse blijft zoals hij is (een boek in de brievenbus blijft dus
  daar, een boek in klasse 3 gaat er niet naartoe).
- Boek met geschat gewicht (books.weight_estimated): de klasse gaat alleen omhoog, nooit omlaag; een schatting is te onzeker
  om een boek naar de brievenbus te verlagen.
- Boek zonder gewicht: de klasse blijft zoals hij is. Heeft het nog geen verzendformaat, dan volgt dat uit het verzendbedrag
  (anders klasse 3).
- Verandert de klasse, dan krijgt het boek ook het verzendbedrag van die klasse en gaat het (als het op Boekwinkeltjes staat,
  niet in de wachtrij) via pending_push bij de eerstvolgende sync naar Boekwinkeltjes. Boeken waarvan de klasse gelijk blijft
  worden niet aangeraakt.

Gebruik:
    python verzendklasse_bepalen.py --dry-run          # alleen tellen en voorbeelden tonen
    python verzendklasse_bepalen.py                    # echt doorvoeren
    python verzendklasse_bepalen.py --limit 200        # echt, de eerste 200 wijzigingen
Opnieuw draaien is veilig.
"""
import argparse

from db import get_connection

MAX_BOEK_BRIEVENBUS_G = 600   # alleen boeken tot dit gewicht gaan op grond van het gewicht naar de brievenbus (dikte: max 3,2 cm)
LABEL = {1: "brievenbus", 3: "pakket <2kg", 4: "zwaar"}


def _setting(cur, key):
    cur.execute("SELECT value FROM app_settings WHERE key = %s", (key,))
    row = cur.fetchone()
    return (row["value"] if row else None)


def _amount(value, default, lo=0, hi=1000):
    try:
        v = float(str(value).replace(",", "."))
        return round(v, 2) if lo < v < hi else default
    except (TypeError, ValueError):
        return default


def _grams(value, default):
    try:
        v = int(float(str(value).replace(",", ".")))
        return v if 0 <= v < 5000 else default
    except (TypeError, ValueError):
        return default


def class_of(fmt, cost, brief, pakket, heavy):
    try:
        if fmt is not None:
            f = int(fmt)
            if f == 1:
                return 1, False
            if f in (2, 3):
                return 3, False
            if f == 4:
                return 4, False
    except (TypeError, ValueError):
        pass
    if cost is None:
        return 3, True
    c = round(float(cost), 2)
    if heavy and c == heavy and heavy != pakket:
        return 4, True
    if c == pakket:
        return 3, True
    if c <= brief:
        return 1, True
    return 3, True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    conn = get_connection()
    with conn.cursor() as cur:
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_g INTEGER")
        cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS shipping_format INTEGER")
        conn.commit()
        brief = _amount(_setting(cur, "bw_shipping_briefpost"), 3.95)
        pakket = _amount(_setting(cur, "bw_shipping_pakketpost"), 7.25)
        heavy = None   # in Nederland kost een zwaar pakket hetzelfde als een pakket
        pack_mail = _grams(_setting(cur, "weight_pack_mail_g"), 70)
        pack_parcel = _grams(_setting(cur, "weight_pack_parcel_g"), 150)
        cost_of = {1: brief, 3: pakket, 4: heavy or pakket}
        print(f"Bedragen: brief {brief}, pakket (ook voor zwaar) {pakket}; verpakking: envelop {pack_mail} g, pakje {pack_parcel} g")

        cur.execute("""SELECT id, title, weight_g, shipping_format, shipping_cost, COALESCE(queued, FALSE) AS queued, weight_estimated,
                              COALESCE(push_enabled, TRUE) AS push_enabled FROM books ORDER BY id""")
        books = list(cur.fetchall())

    changes = []
    stats = {"gelijk": 0, "omhoog": 0, "omlaag": 0, "formaat ingevuld": 0, "zonder gewicht": 0, "geschat, niet verlaagd": 0}
    for b in books:
        cur_class, derived = class_of(b["shipping_format"], b["shipping_cost"], brief, pakket, heavy)
        w = b["weight_g"] or 0
        if w > 0:
            if w + pack_parcel >= 2000:
                new = 4
            elif w + pack_mail > 1000:
                new = 3
            elif w > MAX_BOEK_BRIEVENBUS_G:   # 600 g tot net onder 1 kg: het gewicht beslist niets, de klasse blijft (4 wordt 3)
                new = 3 if cur_class == 4 else cur_class
            else:
                new = 1
            if b["weight_estimated"] and new < cur_class:
                new = cur_class   # geschat gewicht verlaagt nooit
                stats["geschat, niet verlaagd"] += 1
        else:
            new = cur_class
            stats["zonder gewicht"] += 1
        if new != cur_class:
            stats["omhoog" if new > cur_class else "omlaag"] += 1
            changes.append((b, new, True))
        elif b["shipping_format"] is None:
            stats["formaat ingevuld"] += 1
            changes.append((b, new, False))
        else:
            stats["gelijk"] += 1

    print(f"{len(books)} boeken bekeken: {stats}")
    for b, new, _ in changes[:20]:
        print(f"  {b['id']} {str(b['title'])[:40]!r}: {b['shipping_format']} -> {new} ({LABEL[new]}), gewicht {b['weight_g']}")
    if args.dry_run:
        print("Proef: er is niets opgeslagen.")
        conn.close()
        return

    todo = changes[:args.limit] if args.limit else changes
    with conn.cursor() as cur:
        for n, (b, new, class_changed) in enumerate(todo, 1):
            push = b["id"] > 0 and not b["queued"] and b["push_enabled"]
            if class_changed:
                cur.execute(
                    "UPDATE books SET shipping_format = %s, shipping_cost = %s" + (", pending_push = TRUE" if push else "") + " WHERE id = %s",
                    (new, cost_of[new], b["id"]),
                )
            else:   # alleen het ontbrekende formaat invullen; het bedrag blijft
                cur.execute(
                    "UPDATE books SET shipping_format = %s" + (", pending_push = TRUE" if push else "") + " WHERE id = %s",
                    (new, b["id"]),
                )
            if n % 200 == 0:
                conn.commit()
        conn.commit()
    conn.close()
    print(f"Klaar: {len(todo)} boeken bijgewerkt.")


if __name__ == "__main__":
    main()
