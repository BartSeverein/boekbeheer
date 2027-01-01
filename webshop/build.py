"""
webshop/build.py — maakt van de boekendatabase een complete statische webshop in een map (standaard webshop_dist/).

Wat eruit komt:
  - HTML voor home, categorieën (met paginering), een pagina per boek, zoeken, winkelwagen, afrekenen, bedankt, 404
  - afbeeldingen als WebP (alleen de nieuwe; reeds geüploade worden herkend aan hun bestandsnaam)
  - d-<sleutel>/catalog.sqlite: de boekenlijst voor search.php en checkout.php
  - PHP-scripts, config.php (met geheimen uit de omgeving), norm.php, .htaccess, robots.txt, sitemap.xml

Twee modi:
  - "full"    : alles hierboven.
  - "catalog" : alleen catalog.sqlite (voorraad/prijzen actueel houden, snel en goedkoop), beperkt tot boeken
                waarvan de pagina al online staat.
"""
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import categorie_oud, i18n
from .authors import build_authors
from .common import NORM_MAP, address_for, eur, norm, phone_for, shop_config, slugify
from .pages import Site, esc

HERE = Path(__file__).parent
PER_PAGE = 48
MAX_IMAGES = 3


def web_images(images):
    """
    Welke foto's gaan naar de webshop? Heeft het boek foto's die als 'ook op de webshop' zijn aangewezen, dan: de voorkant
    (eerste foto) plus die foto's (hoogstens twee). Anders de oude regel: de eerste drie.
    """
    images = list(images or [])
    extra = [im for im in images[1:] if im.get("web_extra")][:MAX_IMAGES - 1]
    if extra:
        return images[:1] + extra
    return images[:MAX_IMAGES]
DETAIL_PX = 640    # foto op de boekpagina (klein en snel)
THUMB_PX = 240
FEED_MIN_SIDE = 500  # Google Merchant Center: minimaal 500 px aan elke kant (afgedwongen vanaf 31 januari 2027)
FEED_MAX_UPSCALE = 2.0  # een kleinere foto wordt voor de feed hooguit twee keer vergroot; daaronder blijft het boek buiten de feed
FEED_PX = 1000     # grotere versie alleen voor de Google-feed (Merchant Center wil minimaal 500 px; een staande omslag is op 640 px hoog te smal)
LANG_CODES = {
    "nederlands": "nl", "engels": "en", "duits": "de", "frans": "fr", "spaans": "es", "italiaans": "it",
    "latijn": "la", "fries": "fy", "portugees": "pt", "zweeds": "sv", "deens": "da", "noors": "no",
}


# ---------------------------------------------------------------- gegevens laden

def _categories_module():
    path = HERE.parent / "dashboard" / "categories.py"
    if not path.exists():
        return None
    spec = importlib.util.spec_from_file_location("shop_categories", path)
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except Exception:
        return None
    return mod


def category_labels():
    """({c1_value: label}, {c1_value: {c2_value: label}}) uit het dashboard (zelfde indeling als bij Boekwinkeltjes)."""
    mod = _categories_module()
    if not mod:
        return {}, {}
    c1 = {v: l for v, l in getattr(mod, "CATEGORY1_OPTIONS", [])}
    c2 = {k: {v: l for v, l in opts} for k, opts in getattr(mod, "CATEGORY2_OPTIONS", {}).items()}
    return c1, c2


def load_author_texts(conn):
    """{slug: tekst} uit de tabel author_texts (dashboard, pagina Auteursbeheer). Zonder tabel of bij een fout: leeg."""
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT slug, text FROM author_texts WHERE COALESCE(text, '') <> ''")
            return {r["slug"]: " ".join((r["text"] or "").split()) for r in cur.fetchall()}
    except Exception:
        conn.rollback()
        return {}


def load_category_terms(conn):
    """
    {(categorie1, categorie2 of ''): [term, ...]} uit de tabel category_subject_mapping (dashboard, pagina Categoriebeheer).
    De zoekfunctie gebruikt ze om bij 'niets gevonden' een categorie voor te stellen. Zonder tabel of bij een fout: leeg.
    """
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT boekwinkeltjes_category1 AS c1, boekwinkeltjes_category2 AS c2, subjects FROM category_subject_mapping")
            return {(r["c1"], r["c2"] or ""): [t.strip() for t in (r["subjects"] or "").split("|") if t.strip()] for r in cur.fetchall()}
    except Exception:
        conn.rollback()
        return {}


def load_from_postgres(conn):
    """
    Leest alle boeken die te koop zijn plus hun afbeeldingen (zonder de bytes) en de al verwerkte webshop-orders.
    Geeft (books, imported_order_ids, fetch_image) terug.
    """
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT id, title, author, COALESCE(NULLIF(publisher_name, ''), publisher) AS publisher, ean, language,
                   short_description, long_description, price, shipping_cost, amount, category1, category2, category3, listing_date, location, shipping_format
            FROM books
            WHERE COALESCE(amount, 0) > 0 AND COALESCE(pending_create, FALSE) = FALSE AND COALESCE(queued, FALSE) = FALSE
              AND price IS NOT NULL AND price > 0 AND COALESCE(title, '') <> ''
            """
        )
        rows = cur.fetchall()
        # Boeken die de laatste 90 dagen verkocht zijn (op welk platform ook) houden hun pagina, met "verkocht" erop,
        # zodat het adres bij Google blijft bestaan en bezoekers vergelijkbare boeken zien.
        try:
            cur.execute(
                """
                SELECT id, title, author, COALESCE(NULLIF(publisher_name, ''), publisher) AS publisher, ean, language,
                       short_description, long_description, price, shipping_cost, amount, category1, category2, category3, listing_date, location, shipping_format
                FROM books
                WHERE COALESCE(amount, 0) <= 0 AND COALESCE(pending_create, FALSE) = FALSE AND COALESCE(queued, FALSE) = FALSE
                  AND price IS NOT NULL AND price > 0 AND COALESCE(title, '') <> ''
                  AND id IN (SELECT book_id FROM orders WHERE book_id IS NOT NULL AND order_date::timestamp >= now() - interval '90 days')
                """
            )
            sold_rows = cur.fetchall()
        except Exception:   # verkochte boeken zijn een extraatje: een fout hier mag de bouw nooit stoppen
            conn.rollback()
            sold_rows = []
        try:
            cur.execute(
                """
                SELECT book_id, image_id, position, url_large, url_medium, (image_large_data IS NOT NULL) AS has_data,
                       web_extra
                FROM book_images WHERE image_id <> -1 ORDER BY book_id, position, image_id
                """
            )
        except Exception:   # kolom web_extra bestaat nog niet (foto_webshop.sql): dan de oude regel (eerste drie foto's)
            conn.rollback()
            cur.execute(
                """
                SELECT book_id, image_id, position, url_large, url_medium, (image_large_data IS NOT NULL) AS has_data,
                       FALSE AS web_extra
                FROM book_images WHERE image_id <> -1 ORDER BY book_id, position, image_id
                """
            )
        images = {}
        for r in cur.fetchall():
            images.setdefault(r["book_id"], []).append(r)
        # Eigen keuze van de voorkant (pagina 'Voorkanten' / Boekdetails): die foto komt vooraan, de rest houdt zijn volgorde.
        try:
            cur.execute("SELECT book_id, image_id FROM book_images WHERE is_front AND image_id <> -1")
            for r in cur.fetchall():
                imgs = images.get(r["book_id"]) or []
                imgs.sort(key=lambda i, front=r["image_id"]: i["image_id"] != front)   # stabiel: alleen de voorkant verhuist
        except Exception:   # kolom is_front bestaat nog niet (voorkant_keuze.sql): dan de eerste foto, zoals altijd
            conn.rollback()
        # Aantal pagina's dat apart is aangevuld (bol_paginas_aanvullen.py); bestaat de kolom nog niet, dan gewoon overslaan
        db_pages = {}
        try:
            cur.execute("SELECT id, pages FROM books WHERE pages IS NOT NULL AND pages > 0")
            db_pages = {int(r["id"]): int(r["pages"]) for r in cur.fetchall()}
        except Exception:
            conn.rollback()
        cur.execute("SELECT id FROM orders WHERE platform = 'Webshop' AND COALESCE(stock_adjusted, FALSE) = TRUE")
        imported = {(-int(r["id"]) - 3_000_000_000) // 1000 for r in cur.fetchall()}
    books = []
    for r, is_sold in [(r, False) for r in rows] + [(r, True) for r in sold_rows]:
        books.append({"sold": is_sold, **{
            "id": int(r["id"]), "title": r["title"], "author": r["author"], "publisher": r["publisher"], "isbn": r["ean"],
            "language": r["language"], "short": r["short_description"], "long": r["long_description"],
            "price": float(r["price"]), "shipping": float(r["shipping_cost"]) if r["shipping_cost"] is not None else None,
            "amount": int(r["amount"]), "category1": r["category1"], "category2": r["category2"], "category3": r.get("category3"),
            "listing_date": r["listing_date"], "shipping_format": r.get("shipping_format"), "china_loc": "C" in (r.get("location") or "").upper(), "db_pages": db_pages.get(int(r["id"])),
            "images": [{"image_id": i["image_id"], "url_large": i["url_large"], "url_medium": i["url_medium"],
                        "has_data": bool(i["has_data"]), "web_extra": bool(i.get("web_extra"))} for i in images.get(int(r["id"]), [])],
        }})

    import threading
    lock = threading.Lock()

    def fetch_image(book, img):
        if img.get("has_data"):
            with lock, conn.cursor() as cur:
                cur.execute("SELECT image_large_data FROM book_images WHERE book_id = %s AND image_id = %s",
                            (book["id"], img["image_id"]))
                row = cur.fetchone()
            if row and row["image_large_data"]:
                return bytes(row["image_large_data"])
        for key in ("url_large", "url_medium"):
            url = img.get(key)
            if not url:
                continue
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "boekbeheer-webshop-build"})
                with urllib.request.urlopen(req, timeout=30) as resp:
                    return resp.read(15_000_000)
            except Exception:
                continue
        return None

    return books, imported, fetch_image


# ---------------------------------------------------------------- afbeeldingen

def _hash8(book_id, img):
    return hashlib.sha1(f"{book_id}|{img.get('image_id')}|{img.get('url_large') or ''}".encode()).hexdigest()[:8]


def _index_known(known_images):
    """'i/12-0-abcd1234-d-480x640.webp' -> {(12, 0, 'abcd1234'): {'d': (pad, w, h), 't': (pad, w, h)}}"""
    index = {}
    for p in known_images:
        name = str(p).strip("/").split("/")[-1]
        if not name.endswith(".webp"):
            continue
        try:
            book, n, h8, kind, dims = name[:-5].split("-")
            w, h = dims.split("x")
            index.setdefault((int(book), int(n), h8), {})[kind] = ("/i/" + name, int(w), int(h))
        except ValueError:
            continue
    return index


def _make_webp(raw, max_px, quality, min_side=0, max_upscale=1.0):
    """Verkleint tot max_px (langste zijde). Met min_side blijft de kortste zijde minimaal min_side als het origineel dat heeft; is het
    origineel daar te klein voor, dan wordt hij hooguit max_upscale keer vergroot om min_side te halen (anders blijft hij zoals hij is)."""
    from PIL import Image, ImageOps
    im = Image.open(io.BytesIO(raw))
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[-1])
        im = bg
    else:
        im = im.convert("RGB")
    if not min_side:
        im.thumbnail((max_px, max_px), Image.LANCZOS)
    else:
        w, h = im.size
        scale = min(1.0, max(max_px / max(w, h), min_side / min(w, h)))
        if min(w, h) * scale < min_side and min_side / (min(w, h) * scale) <= max_upscale:
            scale = min_side / min(w, h)
        if scale != 1.0:
            im = im.resize((max(1, round(w * scale)), max(1, round(h * scale))), Image.LANCZOS)
    out = io.BytesIO()
    im.save(out, "WEBP", quality=quality, method=4)
    return out.getvalue(), im.width, im.height


def prepare_images(books, out_dir, known_images, fetch_image, process, log, deadline=None):
    """Zet b['images'] en b['thumb'] per boek. Geeft (aantal nieuw, aantal mislukt, set van alle gebruikte paden)."""
    index = _index_known(known_images)
    used, new, failed = set(), [0], [0]
    (out_dir / "i").mkdir(parents=True, exist_ok=True)

    def work(b):
        result = []
        for n, img in enumerate(web_images(b["images"])):
            key = (b["id"], n, _hash8(b["id"], img))
            have = index.get(key, {})
            d = have.get("d")
            t = have.get("t") if n == 0 else True
            f = have.get("f")
            if d and t and f:
                result.append((d, have.get("t") if n == 0 else None, [], f))
                continue
            if d and t and (not process or (deadline and time.time() > deadline)):
                # de feedversie volgt in een latere run; tot dan gebruikt de feed de paginafoto
                result.append((d, have.get("t") if n == 0 else None, [], None))
                continue
            if not process or (deadline and time.time() > deadline):
                continue
            raw = fetch_image(b, img)
            if not raw:
                failed[0] += 1
                if d and t:
                    result.append((d, have.get("t") if n == 0 else None, [], None))
                continue
            try:
                files = []
                if not (d and t):
                    data, w, h = _make_webp(raw, DETAIL_PX, 72)
                    d = (f"/i/{b['id']}-{n}-{key[2]}-d-{w}x{h}.webp", w, h)
                    files.append((d[0], data))
                    t = None
                    if n == 0:
                        data, w, h = _make_webp(raw, THUMB_PX, 70)
                        t = (f"/i/{b['id']}-{n}-{key[2]}-t-{w}x{h}.webp", w, h)
                        files.append((t[0], data))
                else:
                    t = have.get("t") if n == 0 else None
                # Feedversie (alleen voor Google): groter dan de paginafoto, nooit vergroot boven het origineel
                data, w, h = _make_webp(raw, FEED_PX, 80, FEED_MIN_SIDE, FEED_MAX_UPSCALE)
                f = (f"/i/{b['id']}-{n}-{key[2]}-f-{w}x{h}.webp", w, h)
                files.append((f[0], data))
                for rel, blob in files:
                    (out_dir / rel.lstrip("/")).write_bytes(blob)
                result.append((d, t, [x[0] for x in files], f))
            except Exception:
                failed[0] += 1
                if d and t:
                    result.append((d, have.get("t") if n == 0 else None, [], None))
        return b, result

    with ThreadPoolExecutor(max_workers=6) as pool:
        for b, result in pool.map(work, books):
            imgs = []
            for d, t, created, f in result:
                used.add(d[0])
                if t:
                    used.add(t[0])
                if f:
                    used.add(f[0])
                new[0] += len(created)
                imgs.append({"detail": d, "thumb": t, "feed": f or d, "feed_ok": bool(f)})
            b["imgs"] = imgs
            b["thumb"] = imgs[0]["thumb"] if imgs and imgs[0]["thumb"] else None
            b["images_final"] = [
                {"detail": i["detail"], "feed": i["feed"], "feed_ok": i["feed_ok"], "thumb": i["thumb"] or (i["detail"][0], 120, max(1, round(120 * i["detail"][2] / i["detail"][1])))}
                for i in imgs
            ]
            # Voor extra foto's is een kleine weergave van de detailfoto genoeg (geen aparte thumbnail-bestanden).
            for i in b["images_final"][1:]:
                i["thumb"] = (i["detail"][0], 120, max(1, round(120 * i["detail"][2] / i["detail"][1])))
    return new[0], failed[0], used


# ---------------------------------------------------------------- hoofdfunctie

def _prepare_books(raw_books, cfg, c1_labels, c2_labels):
    books = []
    for r in raw_books:
        price = int(round(r["price"] * 100))
        own = int(round(r["shipping"] * 100)) if r.get("shipping") and r["shipping"] > 0 else cfg["default_shipping_cents"]
        # Verzendklasse: 0 = brievenbus, 1 = pakje (tot 2 kg), 2 = zwaar (2 tot 5 kg). Het verzendformaat van het boek (zoals bij
        # Boekwinkeltjes) bepaalt het: 1 = brievenbuspakje, 4 = 'groot of zwaar pakket', 2/3 = pakje. Zonder formaat beslist de eigen
        # verzendprijs van het boek: boven de grens is het een pakje.
        _fmt = r.get("shipping_format")
        if _fmt == 4:
            big = 2
        elif _fmt == 1:
            big = 0
        elif _fmt in (2, 3):
            big = 1
        else:
            big = 1 if own > cfg["small_max_cents"] else 0
        ship = cfg["shipping_rates"]["NL"][big]           # getoonde prijs = tarief voor Nederland
        title = " ".join((r.get("title") or "").split())
        if not title or price <= 0 or (r["amount"] <= 0 and not r.get("sold")):
            continue
        c1 = r.get("category1") or "21"   # Overig en non-boek
        c1_label = c1_labels.get(c1, c1)
        c2 = r.get("category2") or None
        c2_label = c2_labels.get(c1, {}).get(c2, c2) if c2 else None
        if c1 not in c1_labels:
            # Nog een oude (tekst)waarde: tijdelijk onder de bijpassende nieuwe categorie, tot de sync het boek heeft omgezet.
            _nieuw = categorie_oud.nieuw_label_paar(c1, c2)
            if _nieuw:
                c1_label, c2_label = _nieuw
        # Samengevoegde categorieën (alleen voor de webshop): een groep wordt de hoofdcategorie, de oude subcategorieën blijven sub.
        _hit = CAT_MERGE_C2.get(((c1 or "").lower(), (c2 or "").lower())) if c2 else None
        if _hit is None:
            _hit = CAT_MERGE_C1.get((c1 or "").lower())
        if _hit:
            _old1, _old2 = c1_label, c2_label
            _group, _sub = _hit
            c1_label = _group
            if _sub is not None:
                c2_label = _sub or None
            _old_path = f"/categorie/{slugify(_old1)}/" + (f"{slugify(_old2)}/" if _old2 else "")
            _new_path = f"/categorie/{slugify(c1_label)}/" + (f"{slugify(c2_label)}/" if c2_label else "")
            if _old_path != _new_path:
                CAT_REDIRECTS[_old_path] = f"/categorie/{slugify(c1_label)}/" if _old_path.count("/") == 3 else _new_path
        isbn = "".join(ch for ch in (r.get("isbn") or "") if ch.isdigit() or ch in "xX")
        lang = (r.get("language") or "").strip()
        b = dict(r)
        b.update({
            "title": title, "author": " ".join((r.get("author") or "").split()), "price_cents": price, "ship_cents": ship, "big": big,
            "isbn": isbn, "language": lang, "lang_code": LANG_CODES.get(lang.lower()) or (lang.lower() if len(lang) in (2, 3) and lang.isalpha() else None),
            "path": f"/boek/{slugify(title)}-{r['id']}/",
            "c1": c1, "c1_label": c1_label, "c1_slug": slugify(c1_label), "c2": c2, "c2_label": c2_label,
            "c2_slug": slugify(c2_label) if c2_label else None,
            "category_label": c1_label + (f" › {c2_label}" if c2_label else ""),
        })
        books.append(b)
    # Nieuwste eerst: op id (hoogste bovenaan), zoals ook het dashboard doet. Het id verandert na aanmaak nooit meer;
    # de listing_date ontbreekt juist bij net ingevoerde boeken en kan bij bewerken verschuiven.
    books.sort(key=lambda x: x["id"], reverse=True)
    for i, b in enumerate(books):
        b["seq"] = i
    return books


def _write(out_dir, rel, content):
    p = out_dir / rel.lstrip("/")
    p.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")


def _page_dir(path):
    return path.strip("/") + "/index.html" if path != "/" else "index.html"


_FILL_TEXT = {  # per taal: (KvK, btw, telefoon, gratis, extra per boek, tarieven-zin, klein, groot, overige landen)
    "nl": ("KvK: {}", "btw-nummer: {}", "Telefoon: {}", "Vanaf {} bestelwaarde is de verzending binnen Nederland gratis. ",
           ", plus {} per extra boek", "Verzendkosten per bestelling ({klein} / {groot} / {zwaar}): {lijst}. ", "klein pakje", "groot pakje", "overige landen"),
    "en": ("Chamber of Commerce (KvK): {}", "VAT no.: {}", "Phone: {}", "From {} order value, shipping within the Netherlands is free. ",
           ", plus {} per additional book", "Shipping costs per order ({klein} / {groot} / {zwaar}): {lijst}. ", "small parcel", "large parcel", "other countries"),
    "de": ("Handelsregister (KvK): {}", "USt-IdNr.: {}", "Telefon: {}", "Ab {} Bestellwert ist der Versand innerhalb der Niederlande kostenlos. ",
           ", zuzüglich {} je weiterem Buch", "Versandkosten pro Bestellung ({klein} / {groot} / {zwaar}): {lijst}. ", "kleines Paket", "großes Paket", "übrige Länder"),
    "fr": ("Chambre de commerce (KvK) : {}", "N° de TVA : {}", "Téléphone : {}", "À partir de {} d'achats, l'envoi aux Pays-Bas est gratuit. ",
           ", plus {} par livre supplémentaire", "Frais de port par commande ({klein} / {groot} / {zwaar}) : {lijst}. ", "petit colis", "grand colis", "autres pays"),
}


_TABLE_TEXT = {  # per taal: land, brievenbus, pakje, zwaar, ansichtkaarten, Nederland, andere landen
    "nl": ("Land", "Brievenbuspakje (tot 1 kg)", "Pakje (tot 2 kg)", "Zwaar pakket (2 tot 5 kg)", "Ansichtkaarten", "Nederland", "Andere landen"),
    "en": ("Country", "Mailbox parcel (up to 1 kg)", "Parcel (up to 2 kg)", "Heavy parcel (2 to 5 kg)", "Postcards", "Netherlands", "Other countries"),
    "de": ("Land", "Briefkastenpäckchen (bis 1 kg)", "Paket (bis 2 kg)", "Schweres Paket (2 bis 5 kg)", "Ansichtskarten", "Niederlande", "Andere Länder"),
    "fr": ("Pays", "Petit colis boîte aux lettres (jusqu'à 1 kg)", "Colis (jusqu'à 2 kg)", "Colis lourd (2 à 5 kg)", "Cartes postales", "Pays-Bas", "Autres pays"),
}


def _shipping_table(cfg, lang):
    """HTML-tabel met de verzendkosten voor boeken per land en klasse (zelfde tarieven als bij het afrekenen)."""
    land, brief, pakje, zwaar, *_ = _TABLE_TEXT.get(lang) or _TABLE_TEXT["nl"]
    rates = cfg["shipping_rates"]
    rows = []
    for cc in cfg["countries"]:
        rate = rates.get(cc) or rates.get("OTHER") or rates.get("NL")
        if not rate:
            continue
        rate = list(rate) + [rate[-1]] * (3 - len(rate))
        cells = "".join(f'<td class="n">{esc(eur(x, lang))}</td>' for x in rate[:3])
        rows.append(f"<tr><td>{esc(i18n.country_name(cc, lang))}</td>{cells}</tr>")
    head = f'<tr><th>{esc(land)}</th><th class="n">{esc(brief)}</th><th class="n">{esc(pakje)}</th><th class="n">{esc(zwaar)}</th></tr>'
    return f'<table class="rates"><thead>{head}</thead><tbody>{"".join(rows)}</tbody></table>'


def _postcard_table(cfg, lang):
    """HTML-tabel met de verzendkosten voor ansichtkaarten: Nederland en andere landen."""
    _l, _b, _p, _z, kaart, nl_name, other = _TABLE_TEXT.get(lang) or _TABLE_TEXT["nl"]
    nl_c, abroad_c = cfg["postcard_shipping_cents"]
    rows = f'<tr><td>{esc(nl_name)}</td><td class="n">{esc(eur(nl_c, lang))}</td></tr><tr><td>{esc(other)}</td><td class="n">{esc(eur(abroad_c, lang))}</td></tr>'
    return f'<table class="rates"><thead><tr><th>{esc(land_label(lang))}</th><th class="n">{esc(kaart)}</th></tr></thead><tbody>{rows}</tbody></table>'


def land_label(lang):
    return (_TABLE_TEXT.get(lang) or _TABLE_TEXT["nl"])[0]


def _fill(template, cfg, lang="nl"):
    kvk_t, vat_t, tel_t, free_t, extra_t, abroad_t, small_t, large_t, other_t = _FILL_TEXT[lang]

    def line(text):
        return text + "<br>" if text else ""
    free = free_t.format(eur(cfg["free_shipping_from_cents"], lang)) if cfg["free_shipping_from_cents"] else ""
    extra = extra_t.format(eur(cfg["extra_per_additional_book_cents"], lang)) if cfg["extra_per_additional_book_cents"] else ""
    rates = cfg["shipping_rates"]
    items = []
    for c in cfg["countries"]:
        if c in rates:
            items.append(f"{i18n.country_name(c, lang)}: " + " / ".join(eur(x, lang) for x in rates[c]))
    if "OTHER" in rates and any(c not in rates for c in cfg["countries"]):
        others = ", ".join(i18n.country_name(c, lang) for c in cfg["countries"] if c not in rates)
        items.append(f"{other_t} ({others}): " + " / ".join(eur(x, lang) for x in rates['OTHER']))
    heavy_t = {"nl": "zwaar pakket (2-5 kg)", "en": "heavy parcel (2-5 kg)", "de": "schweres Paket (2-5 kg)", "fr": "colis lourd (2-5 kg)"}.get(lang, "zwaar pakket (2-5 kg)")
    abroad = abroad_t.replace("{klein}", small_t).replace("{groot}", large_t).replace("{zwaar}", heavy_t).replace("{lijst}", "; ".join(items)) if items else ""
    values = {
        "naam": cfg["name"] + "<br>", "eigenaar": line(cfg["owner_name"] or cfg["name"]),   # eenmanszaak: alleen de naam van de eigenaar
        "iban": line("IBAN: " + cfg["iban"]) if cfg["iban"] else "", "adres": line(address_for(cfg, lang)),
        "kvk": line(kvk_t.format(cfg["kvk"])) if cfg["kvk"] else "", "btw": line(vat_t.format(cfg["vat"])) if cfg["vat"] else "",
        "telefoon": line(tel_t.format(phone_for(cfg, lang))) if phone_for(cfg, lang) else "", "email": cfg["contact_email"] or "info@example.invalid",
        "landen": ", ".join(i18n.country_name(c, lang) for c in cfg["countries"]), "toeslag": extra, "gratis": free,
        "buitenland": abroad, "tarieventabel": _shipping_table(cfg, lang), "kaartentabel": _postcard_table(cfg, lang), "gratisbedrag": eur(cfg["free_shipping_from_cents"], lang) if cfg["free_shipping_from_cents"] else "het gratis-bedrag", "contact": i18n.localize("/contact/", lang),
    }
    for k, v in values.items():
        template = template.replace("{{" + k + "}}", v)
    return template


def _content_template(slug, lang):
    name = f"{slug}.html" if lang == "nl" else f"{slug}.{lang}.html"
    path = HERE / "content" / name
    if not path.exists():
        path = HERE / "content" / f"{slug}.html"
    return path.read_text(encoding="utf-8")


def _book_loc(b, lang, tr, cat_label):
    """De teksten van een boek in `lang`; ontbreekt de vertaling, dan blijft het Nederlands (fb = terugval)."""
    if lang == "nl":
        cat = cat_label(b["c1_label"], "nl") + ((" › " + cat_label(b["c2_label"], "nl")) if b["c2_label"] else "")
        return {"short": b.get("short"), "long": b.get("long"), "short_fb": False, "long_fb": False,
                "category_label": cat, "language": i18n.book_language(b.get("language"), "nl")}
    out = {"short_fb": False, "long_fb": False}
    for key in ("short", "long"):
        src = b.get(key) or ""
        got = tr.get(src, lang) if (tr and src.strip()) else None
        out[key] = got or src
        out[key + "_fb"] = bool(src.strip()) and got is None
    cat = cat_label(b["c1_label"], lang)
    if b["c2_label"]:
        cat += " › " + cat_label(b["c2_label"], lang)
    out["category_label"] = cat
    out["language"] = i18n.book_language(b.get("language"), lang)
    return out


def norm_php():
    items = ",".join(f"'{k}'=>'{v}'" for k, v in sorted(NORM_MAP.items()) if k != "'" and k != "\\")
    return ("<?php\n// Gegenereerd door build.py — niet handmatig wijzigen.\nfunction norm($s){\n"
            f"  static $m=[{items}];\n"
            "  $s=strtr((string)$s,$m);\n  $s=strtolower($s);\n"
            "  return trim(preg_replace('/[^a-z0-9]+/',' ',$s));\n}\n")


def config_php(cfg):
    data = {
        "base_url": cfg["base_url"], "webhook_base": cfg["webhook_base"], "name": cfg["name"], "owner": cfg["owner_name"], "email": cfg["contact_email"],
        "data_dir": "d-" + cfg["data_key"], "mollie_key": cfg["mollie_key"], "mollie_api_base": cfg["mollie_api_base"],
        "default_shipping_cents": cfg["default_shipping_cents"], "extra_cents": cfg["extra_per_additional_book_cents"],
        "free_from_cents": cfg["free_shipping_from_cents"], "countries": cfg["countries"], "reserve_seconds": 1800,
        "rates": cfg["shipping_rates"], "postcard_cents": list(cfg["postcard_shipping_cents"]),
        "smtp": {"host": cfg["smtp_host"], "port": cfg["smtp_port"], "user": cfg["smtp_user"], "pass": cfg["smtp_pass"], "from": cfg["smtp_from"]},
        "intime_key": cfg["intime_key"], "cards_base": cfg.get("cards_base") or "",
    }
    text = json.dumps(data, ensure_ascii=False)
    return "<?php\n// Gegenereerd door build.py (bevat geheimen: niet delen).\nreturn json_decode(<<<'JSON'\n" + text + "\nJSON\n, true);\n"


def i18n_php(cfg):
    text = json.dumps(i18n.php_data(cfg["langs"], cfg), ensure_ascii=False)
    return "<?php\n// Gegenereerd door build.py uit webshop/i18n.py — niet handmatig wijzigen.\nreturn json_decode(<<<'JSON'\n" + text + "\nJSON\n, true);\n"


_FEED_BINDING = re.compile(r"(gebonden|hardcover|paperback|softcover|pocket|ringband|spiraalgebonden|luxe editie)", re.I)


def _feed_specs(short):
    """Haalt jaar, aantal pagina's en vorm uit Bijzonderheden ('2019, 393pp, paperback, lichte slijtage').
    Geeft (jaar, pagina's, vorm, overige opmerkingen); wat niet gevonden wordt is None."""
    year = pages = binding = None
    rest = []
    for part in [p.strip() for p in (short or "").split(",") if p.strip()]:
        if year is None and re.fullmatch(r"(1[5-9]\d\d|20\d\d)", part):
            year = int(part)
        elif pages is None and re.fullmatch(r"\d{1,5}\s*(?:pp|pag|pagina'?s|pagina|p|blz)\.?", part, re.I):
            pages = int(re.match(r"\d+", part).group())
        elif binding is None and _FEED_BINDING.fullmatch(part):
            binding = part.lower()
        else:
            rest.append(part)
    return year, pages, binding, ", ".join(rest)


_FEED_TEXT = {  # per taal: tweedehands, 'van', uitgegeven in, pagina's (zelfstandig), aantal pagina's, genre, uitgever, woorden voor 'pagina', woord voor 'genre', sectie, kenmerk
    "nl": ("Tweedehands boek: ", " van ", "Uitgegeven in {}", "{} pagina's", "Aantal pagina's: {}.", "Genre: {}.", "Uitgever: {}.",
           ("pagina",), "genre", "Boekgegevens", "Aantal pagina's", "Genre"),
    "en": ("Second-hand book: ", " by ", "Published in {}", "{} pages", "Number of pages: {}.", "Genre: {}.", "Publisher: {}.",
           ("page",), "genre", "Book details", "Number of pages", "Genre"),
    "de": ("Gebrauchtes Buch: ", " von ", "Erschienen {}", "{} Seiten", "Seitenzahl: {}.", "Genre: {}.", "Verlag: {}.",
           ("seite",), "genre", "Buchdaten", "Seitenzahl", "Genre"),
    "fr": ("Livre d'occasion : ", " de ", "Publié en {}", "{} pages", "Nombre de pages : {}.", "Genre : {}.", "Éditeur : {}.",
           ("page",), "genre", "Données du livre", "Nombre de pages", "Genre"),
}
_FEED_BINDING_TR = {  # vorm uit de Nederlandse Bijzonderheden
    "en": {"gebonden": "hardcover", "paperback": "paperback", "softcover": "softcover", "pocket": "pocket", "hardcover": "hardcover",
           "ringband": "ring binder", "spiraalgebonden": "spiral-bound", "luxe editie": "deluxe edition"},
    "de": {"gebonden": "gebunden", "hardcover": "Hardcover", "paperback": "Taschenbuch", "pocket": "Taschenbuch", "softcover": "Softcover",
           "ringband": "Ringbuch", "spiraalgebonden": "Spiralbindung", "luxe editie": "Luxusausgabe"},
    "fr": {"gebonden": "relié", "hardcover": "relié", "paperback": "broché", "pocket": "poche", "softcover": "broché",
           "ringband": "reliure à anneaux", "spiraalgebonden": "reliure spirale", "luxe editie": "édition de luxe"},
}


def _feed_description(b, loc, year, pages, binding, notes, lang="nl"):
    """Beschrijving voor de feed (in de taal van de feed): de lange tekst als die er is, anders een zin uit de bekende gegevens."""
    tx = _FEED_TEXT.get(lang) or _FEED_TEXT["nl"]
    kop_t, van_t, jaar_t, pag_t, aantal_t, genre_t, uitg_t, pag_woorden, genre_woord, _sec, _kenm, _gen = tx
    long_text = re.sub(r"\s+", " ", loc.get("long") or "").strip()
    genre = (loc.get("category_label") or b.get("category_label") or "").split(" › ")[0].strip()
    # Google (Merchant Center-advies) wil aantal pagina's en genre in de beschrijvingstekst zelf zien staan
    tail = ""
    if pages and not any(w in long_text.lower() for w in pag_woorden):
        tail += " " + aantal_t.format(pages)
    if genre and genre_woord not in long_text.lower():
        tail += " " + genre_t.format(genre)
    if long_text:
        return (long_text[:4900 - len(tail)] + tail).strip()
    kop = kop_t + b["title"] + ((van_t + b["author"]) if b.get("author") else "") + "."
    if binding and lang in _FEED_BINDING_TR:
        binding = _FEED_BINDING_TR[lang].get(binding.lower(), binding)
    feiten = [x for x in (
        jaar_t.format(year) if year else "",
        pag_t.format(pages) if pages else "",
        binding or "",
    ) if x]
    zin = (" " + ", ".join(feiten) + ".") if feiten else ""
    if genre:
        zin += " " + genre_t.format(genre)
    if b.get("publisher"):
        zin += " " + uitg_t.format(b["publisher"])
    extra = (" " + notes[0].upper() + notes[1:] + ".") if notes and not notes.endswith(".") else (" " + notes if notes else "")
    return re.sub(r"\s+", " ", kop + zin + extra).strip()[:4900]


def _feed_shipping(b, cfg, countries=None):
    """Verzendregels per land voor de feed ('NL:::4.55 EUR'): zelfde tarieven als op de boekpagina en bij het afrekenen
    (eigen tarief van het land, anders OTHER; klein of groot pakje naar het formaat van het boek)."""
    rates = cfg.get("shipping_rates") or {}
    out = []
    for cc in (countries or cfg.get("countries") or ["NL"]):
        if cc == "NL":
            cents = b["ship_cents"]
        else:
            rate = rates.get(cc) or rates.get("OTHER") or rates.get("NL")
            cents = rate[min(int(b["big"]), len(rate) - 1)] if rate else b["ship_cents"]
        out.append(f"{cc}:::{cents / 100:.2f} EUR")
    return out


def _feed_country_langs(cfg):
    """Welke feedtaal bij welk land hoort: {taal: [landen]}. Standaard NL en BE Nederlands, DE en AT Duits, FR en LU Frans, de rest
    Engels; WEBSHOP_FEED_LANGS="BE=fr,LU=de" past dat aan. Een taal die de webshop niet heeft, valt terug op Engels (of Nederlands)."""
    default = {"NL": "nl", "BE": "nl", "DE": "de", "AT": "de", "FR": "fr", "LU": "fr"}
    for part in (os.environ.get("WEBSHOP_FEED_LANGS") or "").replace(";", ",").split(","):
        if "=" in part:
            code, lang = part.split("=", 1)
            default[code.strip().upper()] = lang.strip().lower()
    have = set(cfg.get("langs") or ["nl"])
    out = {}
    for cc in cfg.get("countries") or ["NL"]:
        lang = default.get(cc, "en")
        if lang not in have:
            lang = "en" if "en" in have else "nl"
        out.setdefault(lang, []).append(cc)
    return out


def _merchant_feed(books, cfg, book_tr, cat_label, lang="nl", countries=None, report=True):
    """Tab-gescheiden bestand voor Google Merchant Center (alleen boeken met foto; Google eist die), in één taal en voor de landen
    van die taal (titel, beschrijving, categorie en link in die taal)."""
    tx = _FEED_TEXT.get(lang) or _FEED_TEXT["nl"]
    cols = ["id", "title", "description", "link", "image_link", "additional_image_link", "availability", "price", "condition",
            "gtin", "identifier_exists", "author", "product_type", "google_product_category", "shipping", "shipping_weight", "product_detail"]

    def cell(v):
        return re.sub(r"[\t\r\n]+", " ", str(v if v is not None else "")).strip()
    base = cfg["base_url"]
    lines = ["\t".join(cols)]
    small_main, small_extra, pending = [], 0, 0   # foto's onder 500x500 (Google eist dat na 31 januari 2027)
    for b in books:
        imgs = b.get("images") or []
        if not imgs:
            continue
        # Alleen foto's met een klare feedversie worden getoetst; de rest (nog niet verwerkt) gaat zoals voorheen mee.
        def _dims(i):
            f = i.get("feed") or i["detail"]
            return f[1], f[2], bool(i.get("feed_ok"))
        w0, h0, ok0 = _dims(imgs[0])
        if not ok0:
            pending += 1
        elif min(w0, h0) < FEED_MIN_SIDE:
            small_main.append((min(w0, h0), b["id"], b["title"][:50], w0, h0))
            continue   # hoofdfoto te klein, ook na vergroten: het boek blijft buiten de feed
        extras = []
        for i in imgs[1:10]:
            w, h, ok = _dims(i)
            if ok and min(w, h) < FEED_MIN_SIDE:
                small_extra += 1
            else:
                extras.append(i)
        loc = _book_loc(b, lang, book_tr, cat_label)
        # jaar, pagina's en vorm staan in de Nederlandse Bijzonderheden; die vertaling kan ze onleesbaar maken
        year, pages, binding, notes = _feed_specs(b.get("short"))
        if lang != "nl":
            notes = "" if loc.get("short_fb") else (loc.get("short") or "").strip()
            if loc.get("long_fb"):   # lange tekst niet vertaald: liever een zin in de taal van de feed dan Nederlandse tekst
                loc = dict(loc, long="")
        pages = pages or b.get("db_pages")
        desc = _feed_description(b, loc, year, pages, binding, notes, lang)
        cat_text = loc.get("category_label") or b["category_label"]
        genre = (cat_text.split(" › ")[0]).replace(",", ";")
        details = ([f"{tx[9]}:{tx[10]}:{pages}"] if pages else []) + ([f"{tx[9]}:{tx[11]}:{genre}"] if genre else [])
        isbn = re.sub(r"\D", "", b.get("isbn") or "")
        gtin = isbn if len(isbn) == 13 else ""
        row = {
            "id": b["id"], "title": b["title"][:150], "description": desc, "link": base + i18n.localize(b["path"], lang),
            "image_link": base + (imgs[0].get("feed") or imgs[0]["detail"])[0],
            "additional_image_link": ",".join(base + (i.get("feed") or i["detail"])[0] for i in extras),
            "availability": "in_stock", "price": f"{b['price_cents'] / 100:.2f} EUR", "condition": "used",
            "gtin": gtin, "identifier_exists": "yes" if gtin else "no", "author": b.get("author") or "",
            "product_type": cat_text.replace(" › ", " > "), "google_product_category": "784",
            "shipping": ",".join(_feed_shipping(b, cfg, countries)),
            "shipping_weight": "500 g" if int(b["big"]) == 0 else "1500 g",   # vaste waarde per klasse (niet het echte gewicht): grens 1000 g in Merchant Center
            "product_detail": ",".join(details),
        }
        lines.append("\t".join(cell(row[c]) for c in cols))
    if report and (small_main or small_extra or pending):
        print(f"Feed: {len(small_main)} boeken staan niet in de feed omdat de hoofdfoto ook na vergroten (hooguit {FEED_MAX_UPSCALE:g}x) onder "
              f"{FEED_MIN_SIDE} px ligt; {small_extra} extra foto's zijn weggelaten; {pending} boeken hebben nog geen feedfoto (die gebruiken "
              f"tijdelijk de paginafoto). Google eist {FEED_MIN_SIDE}x{FEED_MIN_SIDE} vanaf 31 januari 2027.")
        for _m, bid, title, w, h in sorted(small_main):   # kleinste eerst; volledige lijst, zodat je hem kunt kopieren
            print(f"  boek {bid}: {w}x{h}  {title}")
    return "\n".join(lines) + "\n"


def _load_cat_intros():
    path = HERE / "content" / "categorie_teksten.json"
    try:
        return {k.strip().lower(): v for k, v in json.loads(path.read_text(encoding="utf-8")).items() if v}
    except Exception:
        return {}


CAT_INTROS = _load_cat_intros()


def _load_cat_refs():
    """Handmatige verwijzingen tussen categorieën (content/categorie_verwijzingen.json): 'Kijk ook in …'."""
    path = HERE / "content" / "categorie_verwijzingen.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return {k.strip().lower(): [x.strip().lower() for x in v] for k, v in raw.items() if isinstance(v, list)}
    except Exception:
        return {}


CAT_REFS = _load_cat_refs()


def _load_cat_merge():
    """Samengevoegde categorieën voor de webshop (content/categorie_samenvoegen.json); alleen de webshop, niet Boekwinkeltjes/Bol.
    Geeft ({(c1, c2 of None): (groep, subcategorie-regel)}, {c1: (groep, sub)} voor hele hoofdcategorieën, {groepnamen})."""
    path = HERE / "content" / "categorie_samenvoegen.json"
    by_c2, by_c1, labels = {}, {}, set()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return by_c2, by_c1, labels
    for g in raw.get("groepen", []):
        label = (g.get("label") or "").strip()
        if not label:
            continue
        labels.add(label)
        for m in g.get("leden", []):
            c1 = (m[0] if m else "").strip().lower()
            c2 = (m[1] if len(m) > 1 else "").strip().lower()
            sub = m[2] if len(m) > 2 else None   # None: behoud de eigen subcategorie; '': geen subcategorie; tekst: die subcategorie
            if c2:
                by_c2[(c1, c2)] = (label, sub)
            elif c1:
                by_c1[c1] = (label, sub)
    return by_c2, by_c1, labels


CAT_MERGE_C2, CAT_MERGE_C1, CAT_MERGED_LABELS = _load_cat_merge()


def _remap_cat_refs(refs):
    """De handmatige 'Kijk ook in'-verwijzingen gebruiken de oorspronkelijke categorienamen; zet ze om naar de samengevoegde
    categorieën (bron en doel), laat verwijzingen naar zichzelf vallen en voeg verwijzingen die samenvallen samen."""
    def new_key(key):
        parts = [p.strip() for p in key.split(" > ")]
        c1 = parts[0]
        c2 = parts[1] if len(parts) > 1 else ""
        hit = CAT_MERGE_C2.get((c1, c2)) if c2 else None
        if hit:
            group, sub = hit
            sub = c2 if sub is None else sub.strip().lower()
            return group.lower() + (f" > {sub}" if sub else "")
        hit = CAT_MERGE_C1.get(c1)
        if hit:
            group, sub = hit
            if c2:
                return f"{group.lower()} > {c2}"
            return group.lower()
        return key
    out = {}
    for key, targets in refs.items():
        nk = new_key(key)
        for t in targets:
            nt = new_key(t)
            if nt != nk and nt not in out.setdefault(nk, []):
                out[nk].append(nt)
    return out


CAT_REFS = _remap_cat_refs(CAT_REFS)
CAT_REDIRECTS = {}   # oud Nederlands categoriepad -> nieuw pad, voor .htaccess

HTACCESS = """\
# Gegenereerd door build.py
DirectoryIndex index.html
ErrorDocument 404 /404.html
ErrorDocument 403 /403.html
ErrorDocument 500 /500.html
ErrorDocument 503 /500.html
Options -Indexes
# Een map zonder pagina erin (bijvoorbeeld een oude categorie die is opgeruimd) is "niet gevonden" (404) en niet "verboden" (403)
<IfModule mod_rewrite.c>
  RewriteEngine On
  # Het oude adres boeken.severein.nl (en www.) gaat met behoud van pad en zoekopdracht naar severein.nl
  RewriteCond %{HTTP_HOST} ^(boeken|www)\\.severein\\.nl$ [NC]
  RewriteRule ^(.*)$ https://severein.nl/$1 [R=301,L]
  RewriteCond %{REQUEST_FILENAME} -d
  RewriteCond %{REQUEST_FILENAME}/index.html !-f
  RewriteCond %{REQUEST_FILENAME}/index.php !-f
  RewriteRule ^ - [R=404,L]
</IfModule>
AddDefaultCharset UTF-8
<FilesMatch "^\\.">
  Require all denied
</FilesMatch>
<FilesMatch "^(config|lib|norm|i18n)\\.php$">
  Require all denied
</FilesMatch>
<IfModule mod_deflate.c>
  AddOutputFilterByType DEFLATE text/html text/css application/javascript application/json application/xml image/svg+xml
</IfModule>
<IfModule mod_expires.c>
  ExpiresActive On
  ExpiresByType image/webp "access plus 1 year"
  ExpiresByType text/css "access plus 10 minutes"
  ExpiresByType application/javascript "access plus 10 minutes"
  ExpiresByType text/html "access plus 10 minutes"
</IfModule>
<IfModule mod_headers.c>
  Header always set X-Content-Type-Options "nosniff"
  Header always set Referrer-Policy "strict-origin-when-cross-origin"
  Header always set X-Frame-Options "SAMEORIGIN"
  <FilesMatch "\\.webp$">
    Header set Cache-Control "public, max-age=31536000, immutable"
  </FilesMatch>
  <FilesMatch "^[sc]\\.(css|js)$">
    Header set Cache-Control "public, max-age=600, must-revalidate"
  </FilesMatch>
</IfModule>
"""

DATA_HTACCESS = """\
Require all denied
<IfModule mod_authz_compat.c>
  Deny from all
</IfModule>
"""


def book_places(category3):
    """Plaatsen uit categorie 3 van een boek (kommagescheiden), genormaliseerd, als '|alkmaar|ede|' (voor zoeken op plaats); leeg als er geen zijn."""
    names = [norm(x) for x in (category3 or "").split(",")]
    names = [x for x in names if x]
    return "|" + "|".join(names) + "|" if names else ""


def write_catalog(path, books, imported_ids, cfg, built_at, category_terms=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        path.unlink()
    con = sqlite3.connect(path)
    try:
        con.executescript(
            """
            CREATE TABLE books (id INTEGER PRIMARY KEY, title TEXT, author TEXT, isbn TEXT, price_cents INTEGER,
                ship_cents INTEGER, big INTEGER, amount INTEGER, path TEXT, img TEXT, iw INTEGER, ih INTEGER, hay TEXT, tnorm TEXT, seq INTEGER, location TEXT, cat TEXT, places TEXT);
            CREATE INDEX books_seq ON books(seq);
            CREATE TABLE cards (id INTEGER PRIMARY KEY, kaartnummer TEXT UNIQUE, title TEXT, price_cents INTEGER, ship_cents INTEGER,
                amount INTEGER, img TEXT);
            CREATE TABLE cats (cat TEXT PRIMARY KEY, label TEXT);
            CREATE TABLE cat_terms (term TEXT, cat TEXT);
            CREATE TABLE imported_orders (id INTEGER PRIMARY KEY);
            CREATE TABLE meta (k TEXT PRIMARY KEY, v TEXT);
            CREATE TABLE discount_codes (code TEXT PRIMARY KEY, kind TEXT NOT NULL, pct INTEGER NOT NULL DEFAULT 0, until TEXT NOT NULL DEFAULT '');
            """
        )
        # Ansichtkaarten (kaarten.severein.nl): alleen voor winkelwagen, voorraadcontrole en bestellen; ze staan niet in het zoeken.
        con.executemany("INSERT OR REPLACE INTO cards VALUES (?,?,?,?,?,?,?)",
                        [(c["id"], c["kaartnummer"], c["title"], c["price_cents"], c["ship_cents"], c["amount"], c["img"])
                         for c in (cfg.get("cards") or [])])
        con.executemany("INSERT INTO discount_codes VALUES (?,?,?,?)",
                        [(d["code"], d["kind"], d["pct"], d["until"]) for d in (cfg.get("discount_codes") or [])])
        daily = cfg.get("daily_code") or {"active": True, "pct": 15}   # instelling voor de dagcode (zie common.daily_code)
        con.executemany("INSERT OR REPLACE INTO meta VALUES (?,?)",
                        [("daily_active", "1" if daily.get("active") else "0"), ("daily_pct", str(int(daily.get("pct") or 15)))])
        rows = []
        for b in books:
            th = b.get("thumb")
            hay = " " + norm(" ".join(filter(None, [b["title"], b["author"], b.get("publisher"), b.get("c1_label"), b.get("c2_label")]))) + " " + (b["isbn"] or "").lower() + " "
            # cat: het (Nederlandse) pad van de meest specifieke categorie van het boek; search.php toont daarmee een categorie.
            cat = f"/categorie/{b['c1_slug']}/" + (f"{b['c2_slug']}/" if b.get("c2_slug") else "")
            rows.append((b["id"], b["title"], b["author"], b["isbn"], b["price_cents"], b["ship_cents"], b["big"], b["amount"], b["path"],
                         th[0] if th else None, th[1] if th else None, th[2] if th else None, hay, norm(b["title"]), b["seq"], b.get("location"), cat,
                         book_places(b.get("category3"))))
        con.executemany("INSERT INTO books VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", rows)
        # Termen per categorie (Categoriebeheer), alleen voor categorieën waar nu boeken in staan: 'niets gevonden' op de
        # zoekpagina stelt daarmee een categorie voor. De naam van de categorie zelf telt ook als term.
        cats, by_key = {}, {}
        for b in books:
            main = f"/categorie/{b['c1_slug']}/"
            cats[main] = b["c1_label"]
            by_key[(b["c1"], "")] = main
            if b.get("c2_slug"):
                cats[main + f"{b['c2_slug']}/"] = b["c2_label"]
                by_key[(b["c1"], b["c2"])] = main + f"{b['c2_slug']}/"
        con.executemany("INSERT INTO cats VALUES (?,?)", sorted((c, (l or "").strip()[:1].upper() + (l or "").strip()[1:]) for c, l in cats.items()))
        terms = {(norm(label), cat) for cat, label in cats.items()}
        for key, words in (category_terms or {}).items():
            if key in by_key:
                terms.update((norm(w), by_key[key]) for w in words)
        con.executemany("INSERT INTO cat_terms VALUES (?,?)", sorted(t for t in terms if len(t[0]) >= 3))
        con.executemany("INSERT INTO imported_orders VALUES (?)", [(int(i),) for i in sorted(imported_ids)])
        con.executemany("INSERT INTO meta VALUES (?,?)", [("built_at", built_at), ("count", str(len(rows)))])
        con.commit()
    finally:
        con.close()


def _write_assets(out_dir, cfg):
    """s.css en c.js (met de teksten per taal erin) onder vaste namen: een wijziging raakt zo alleen deze twee bestanden en niet elke pagina.
    Geeft (css_naam, js_naam) terug."""
    css_src = (HERE / "assets" / "s.css").read_bytes()
    js_text = (HERE / "assets" / "c.js").read_text(encoding="utf-8")
    if "/*I18N*/{}" not in js_text:
        raise RuntimeError("c.js mist de plaats voor de teksten (/*I18N*/{}).")
    js_src = js_text.replace("/*I18N*/{}", json.dumps({l: i18n.js_strings(l) for l in cfg["langs"]}, ensure_ascii=False,
                                                       separators=(",", ":"))).encode("utf-8")
    _write(out_dir, "s.css", css_src)
    _write(out_dir, "c.js", js_src)
    return "s.css", "c.js"


def _write_server_files(out_dir, cfg, data_dir):
    """Wat op de server draait en snel kan wijzigen: .htaccess, de PHP-scripts en hun instellingen. Gaat ook mee in een catalogusrun."""
    _redir = ""
    if CAT_REDIRECTS:
        _lines = ["", "# Oude categoriepaden (vóór de nieuwe indeling) -> nieuwe pagina"]
        for _old, _new in sorted(CAT_REDIRECTS.items(), key=lambda kv: (-len(kv[0]), kv[0])):   # langste eerst: een hoofdpad vangt anders de subpaden
            for _l in ["nl"] + [x for x in cfg["langs"] if x != "nl"]:
                _o, _n = i18n.localize(_old, _l), i18n.localize(_new, _l)
                if _o != _n:
                    if _o.strip("/").count("/") == (1 if _l == "nl" else 2):
                        # oude hoofdcategorie: ook alles eronder (onbekende subpaden) gaat naar de nieuwe pagina, zonder het restpad erachter te plakken
                        _lines.append(f"RedirectMatch 301 ^{_o.rstrip('/')}/ {_n}")
                    else:
                        _lines.append(f"Redirect 301 {_o.rstrip('/')}/ {_n}")
        _redir = "\n".join(_lines) + "\n"
    _write(out_dir, ".htaccess", HTACCESS + _redir)
    for name in ("lib.php", "checkout.php", "code.php", "search.php", "stock.php", "kaart.php", "melding.php", "purge.php", "webhook.php", "status.php", "mailtest.php"):
        src = HERE / "php" / name
        if not src.exists():
            raise RuntimeError(f"PHP-bestand ontbreekt: {src}")
        _write(out_dir, name, src.read_bytes())
    _write(out_dir, "norm.php", norm_php())
    _write(out_dir, "i18n.php", i18n_php(cfg))
    _write(out_dir, "config.php", config_php(cfg))
    _write(out_dir, f"{data_dir}/.htaccess", DATA_HTACCESS)


def build_site(raw_books, out_dir, cfg=None, *, mode="full", imported_order_ids=(), known_images=(), known_pages=None,
               fetch_image=None, process_images=True, image_deadline=None, translator=None, author_texts=None, category_terms=None, log=print,
               known_author_slugs=None):
    cfg = cfg or shop_config()
    if not cfg["data_key"] or len(cfg["data_key"]) < 12 or not all(c.isalnum() for c in cfg["data_key"]):
        raise RuntimeError("WEBSHOP_DATA_KEY ontbreekt of is te kort (minimaal 12 letters/cijfers, geen andere tekens).")
    out_dir = Path(out_dir)
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    t0 = time.time()
    c1_labels, c2_labels = category_labels()
    books = _prepare_books(raw_books, cfg, c1_labels, c2_labels)
    sold = [b for b in books if b.get("sold")]      # recent verkocht: eigen pagina met "verkocht", verder nergens in de winkel
    books = [b for b in books if not b.get("sold")]
    for i, b in enumerate(books):
        b["seq"] = i
    built_at = time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime())
    data_dir = "d-" + cfg["data_key"]
    stats = {"mode": mode, "books": len(books)}
    if cfg.get("countries_skipped"):
        log("Let op: geen verzending naar " + ", ".join(cfg["countries_skipped"]) +
            " (zet in WEBSHOP_COUNTRY_SURCHARGE een toeslag per land, bijvoorbeeld BE=3.00,DE=4.00,FR=5.00).")

    if mode == "catalog":
        pages = set(known_pages or [])
        books = [b for b in books if b["path"] in pages]
        index = _index_known(known_images)
        for b in books:
            b["thumb"] = None
            for n, img in enumerate(b["images"][:1]):
                have = index.get((b["id"], n, _hash8(b["id"], img)), {})
                b["thumb"] = have.get("t")
        write_catalog(out_dir / data_dir / "catalog.sqlite", books, imported_order_ids, cfg, built_at, category_terms)
        _write_assets(out_dir, cfg)   # ook het script, de stijl en de PHP-bestanden: die wijzigen vaak en zijn klein (alleen gewijzigde gaan mee)
        _write_server_files(out_dir, cfg, data_dir)
        stats.update(books=len(books), keep=[], seconds=round(time.time() - t0, 1))
        return stats

    # ---- afbeeldingen
    new_imgs, failed_imgs, used_images = prepare_images(books + sold, out_dir, known_images, fetch_image, process_images, log, image_deadline)
    for b in books + sold:
        b["images"] = b.pop("images_final")
    log(f"Afbeeldingen: {new_imgs} nieuw gemaakt, {failed_imgs} mislukt, {len(used_images)} in gebruik.")

    # ---- statische bestanden
    langs = cfg["langs"]
    foreign = [l for l in langs if l != "nl"]
    css_name, js_name = _write_assets(out_dir, cfg)
    # Uitleg over het herroepingsrecht (pdf): staat als vast bestand in de hoofdmap, de voorwaarden linken ernaar.
    herroeping_file = HERE / "assets" / "herroeping_severein.pdf"
    if herroeping_file.exists():
        _write(out_dir, "herroeping_severein.pdf", herroeping_file.read_bytes())
    # favicon (Google toont dit icoon naast de zoekresultaten): vaste adressen in de hoofdmap
    icon_file = HERE / "assets" / "icon.png"
    if icon_file.exists():
        import io
        from PIL import Image
        with Image.open(icon_file) as _im:
            _im = _im.convert("RGBA")
            for _size, _name in ((48, "icon-48.png"), (192, "icon-192.png"), (180, "apple-touch-icon.png")):
                _buf = io.BytesIO()
                _im.resize((_size, _size), Image.LANCZOS).save(_buf, "PNG", optimize=True)
                _write(out_dir, _name, _buf.getvalue())
            _buf = io.BytesIO()
            _im.save(_buf, "ICO", sizes=[(16, 16), (32, 32), (48, 48)])
            _write(out_dir, "favicon.ico", _buf.getvalue())
    err_img = None   # foto voor de 404-pagina
    err_imgs = {}    # foto's voor de foutpagina's: {404: (naam, breedte, hoogte), 403: ..., 500: ...}
    import io
    from PIL import Image
    for _code in (404, 403, 500):
        err_file = HERE / "assets" / f"{_code}.jpg"
        if not err_file.exists():
            continue
        with Image.open(err_file) as _im:
            _im = _im.convert("RGB")
            if _im.size[0] > 1200:
                _im = _im.resize((1200, round(_im.size[1] * 1200 / _im.size[0])), Image.LANCZOS)
            _buf = io.BytesIO()
            _im.save(_buf, "WEBP", quality=80, method=6)
            _data = _buf.getvalue()
            _name = f"{_code}.{hashlib.sha1(_data).hexdigest()[:8]}.webp"
            _write(out_dir, _name, _data)
            err_imgs[_code] = (_name, _im.size[0], _im.size[1])
    err_img = err_imgs.get(404)
    logo = None
    logo_file = HERE / "assets" / "logo.png"
    if logo_file.exists():
        from PIL import Image
        lsrc = logo_file.read_bytes()
        lname = f"logo.{hashlib.sha1(lsrc).hexdigest()[:8]}.png"
        _write(out_dir, lname, lsrc)
        with Image.open(logo_file) as im:
            logo = (lname, im.size[0], im.size[1])

    _wwk_summary = None   # beoordelingen van WebwinkelKeur (footer, alleen Nederlands); zonder instellingen of bij een storing niets tonen
    try:
        from . import webwinkelkeur as _wwk
        _wwk_summary = _wwk.fetch_summary(cfg, log=log)
        if _wwk_summary:
            log(f"WebwinkelKeur: {_wwk_summary['avg']:.1f} gemiddeld uit {_wwk_summary['amount']} beoordelingen.")
    except Exception as _exc:
        log(f"WebwinkelKeur: beoordelingen overgeslagen ({_exc}).")
    keur = None   # keurmerk WebwinkelKeur (alleen op de Nederlandse pagina's; voor de andere talen geldt ValuedShops)
    _kf, _ki = HERE / "assets" / "webkeur.png", HERE / "assets" / "webkeur-icon.png"
    if _kf.exists() and _ki.exists():
        from PIL import Image
        keur = {}
        for _key, _file, _stem in (("full", _kf, "webkeur"), ("icon", _ki, "webkeur-icon")):
            _src = _file.read_bytes()
            _name = f"{_stem}.{hashlib.sha1(_src).hexdigest()[:8]}.png"
            _write(out_dir, _name, _src)
            with Image.open(_file) as _im:
                keur[_key] = (_name, _im.size[0], _im.size[1])

    # 'Meer van deze auteur' + auteurspagina's (>= 3 boeken; wie al een pagina had houdt die tot er nog maar 1 boek is), een keer berekend voor alle talen
    author_more, author_pages = build_authors(books, known=known_author_slugs)
    author_texts = {ap["slug"]: author_texts[ap["slug"]] for ap in author_pages if (author_texts or {}).get(ap["slug"])}

    # ---- vertalen (DeepL, met geheugen); nieuwste boeken eerst, zodat een beperkt budget daar het meest oplevert
    tr = translator
    if tr and foreign:
        labels = sorted({b["c1_label"] for b in books + sold} | {b["c2_label"] for b in books + sold if b["c2_label"]})
        _lab = {x.strip().lower() for x in labels}
        intros = sorted({v for k, v in CAT_INTROS.items() if k.split(" > ")[-1] in _lab})
        tr.ensure(labels + intros + sorted(set(author_texts.values())) + ([cfg["tagline"]] if cfg["tagline_custom"] else []), foreign)
        keys = (("short",) if cfg["translate_short"] else ()) + (("long",) if cfg["translate_books"] else ())
        if keys:
            _tb = books + sold
            for i in range(0, len(_tb), 40):
                if tr.stopped:
                    rest = list(dict.fromkeys(b.get(k) for b in _tb[i:] for k in keys if (b.get(k) or "").strip()))
                    for _l in foreign:   # alleen wat echt nog ontbreekt (wat al vertaald is, telt niet mee)
                        _todo = [x for x in rest if tr.get(x, _l) is None]
                        tr.missing += len(_todo)
                        tr.missing_chars += sum(len(x) for x in _todo)
                    break
                tr.ensure([x for b in _tb[i:i + 40] for x in (b.get(k) for k in keys) if x and x.strip()], foreign)
        if not cfg["translate_books"]:
            log("Alleen de Bijzonderheden en de categorienamen gaan via DeepL; de lange beschrijvingen blijven Nederlands "
                "(WEBSHOP_TRANSLATE_BOOKS=ja om die ook te vertalen).")
        log(tr.summary())
        stats["translation"] = tr.summary()
    book_tr = tr if (cfg["translate_books"] or cfg["translate_short"]) else None

    def cat_label(label, lang):
        if lang != "nl" and tr:
            label = tr.get(label, lang) or label
        label = (label or "").strip()
        return label[:1].upper() + label[1:]   # altijd met hoofdletter, ook als de bron dat niet heeft

    # ---- categorieën
    tree = {}
    for b in books:
        c = tree.setdefault(b["c1_slug"], {"label": b["c1_label"], "slug": b["c1_slug"], "books": [], "subs": {}})
        c["books"].append(b)
        if b["c2_slug"]:
            s = c["subs"].setdefault(b["c2_slug"], {"label": b["c2_label"], "slug": b["c2_slug"], "books": []})
            s["books"].append(b)
    # Boeken met een C in de locatie staan óók onder Reizen en topografie > Landen en volken én onder China (een hoofdcategorie
    # die alleen de webshop kent), naast hun eigen categorie (Geschiedenis, Romans, ...).
    _t_label = next((l for l in c1_labels.values() if l.strip().lower() == "reizen en topografie"), "Reizen en topografie")
    _t_node = tree.setdefault(slugify(_t_label), {"label": _t_label, "slug": slugify(_t_label), "books": [], "subs": {}})
    _lv = "Landen en volken"
    _sub = _t_node["subs"].setdefault(slugify(_lv), {"label": _lv, "slug": slugify(_lv), "books": []})
    _ids = {b["id"] for b in _sub["books"]}
    _extra = [b for b in books if b.get("china_loc") and b["id"] not in _ids]
    _sub["books"].extend(_extra)
    _sub["books"].sort(key=lambda b: b["seq"])
    log(f"China-locatie (C): {len(_extra)} boeken staan ook onder {_t_label} > {_lv}.")
    if not _sub["books"]:
        del _t_node["subs"][slugify(_lv)]
    if not _t_node["subs"] and not _t_node["books"]:
        del tree[slugify(_t_label)]
    _china = sorted((b for b in books if b.get("china_loc")), key=lambda b: b["seq"])
    if _china:
        tree["china"] = {"label": "China", "slug": "china", "books": _china, "subs": {}}
    log(f"China (hoofdcategorie, alleen webshop): {len(_china)} boeken.")
    top = sorted(tree.values(), key=lambda c: c["label"].lower())
    # opzoektabel voor 'Kijk ook in': 'hoofd' of 'hoofd > sub' (kleine letters) -> (hoofdlabel, sublabel of None, pad)
    cat_ref = {}
    for c in top:
        ck = (c["label"] or "").strip().lower()
        cat_ref[ck] = (c["label"], None, f"/categorie/{c['slug']}/")
        for sc in c["subs"].values():
            cat_ref[f"{ck} > {(sc['label'] or '').strip().lower()}"] = (c["label"], sc["label"], f"/categorie/{c['slug']}/{sc['slug']}/")

    # Oude categoriepagina's (vóór de nieuwe indeling van december 2026) blijven bestaan als 301-doorverwijzing naar de nieuwe pagina.
    _bestaand = {f"/categorie/{c['slug']}/" for c in top} | {f"/categorie/{c['slug']}/{x['slug']}/" for c in top for x in c["subs"].values()}
    _main_by_label = {c["label"]: c for c in top}
    for _old, _pair in categorie_oud.oude_paden(slugify).items():
        if _old in _bestaand or not _pair:
            continue
        _c = _main_by_label.get(_pair[0])
        _target = f"/categorie/{slugify(_pair[0])}/" if _c else "/"
        if _c and _pair[1] and slugify(_pair[1]) in _c["subs"]:
            _target = f"/categorie/{_c['slug']}/{slugify(_pair[1])}/"
        CAT_REDIRECTS[_old] = _target

    urls = []
    count_pages = 0
    sites_by_lang = {}   # per taal de pagina-opbouwer: de 404-pagina toont de categorieën in alle talen
    for lang in langs:
        # Knoppen onder de zoekbalk: heeft een hoofdcategorie subcategorieën, dan tonen we die (bijv. Fotografie) en niet
        # de hoofdcategorie zelf (Hobby). Boeken zonder subcategorie houden een knop met de hoofdcategorie.
        buttons = []
        # Sinds de nieuwe indeling heeft elke hoofdcategorie subcategorieën: de knoppen zijn de 21 hoofdcategorieën.
        for c in top:
            buttons.append({"label": cat_label(c["label"], lang), "slug": c["slug"], "count": len(c["books"]),
                            "has_subs": bool(c["subs"]), "other": c["label"].strip().lower().startswith("overig")})
        # Alleen de 25 grootste (naar aantal boeken), grootste eerst.
        buttons.sort(key=lambda x: (-x["count"], x["label"].lower()))
        # "Overig" krijgt geen eigen knop: het zit in de knop "Overige categorieën" (en op die pagina, bovenaan).
        others = [x for x in buttons if x.get("other")]
        buttons = [x for x in buttons if not x.get("other")]
        rest_buttons = others + buttons[25:]
        buttons = buttons[:25]
        tagline = None
        if cfg["tagline_custom"]:
            tagline = cfg["tagline"] if lang == "nl" else ((tr.get(cfg["tagline"], lang) if tr else None) or cfg["tagline"])
        site = Site(cfg, css_name, js_name, buttons, logo, lang, tagline, more_cats=sum(x['count'] for x in rest_buttons))
        site.err_img = err_img
        site.err_imgs = err_imgs
        site.keur = keur if lang == "nl" else None
        site.wwk = _wwk_summary if lang == "nl" else None

        def emit(path, html, site=site):
            nonlocal count_pages
            _write(out_dir, _page_dir(site.L(path)), html)
            count_pages += 1

        emit("/", site.home(books[:24], len(books)))
        urls.append(site.L("/"))

        def intro_for(raw_label, label, parent_label, raw_parent=None, site=site, lang=lang):
            """Uitlegzin bovenaan een categorie: eigen tekst (content/categorie_teksten.json) voor hoofdcategorieën, anders een nette standaardzin."""
            key = (raw_label or "").strip().lower()
            if raw_parent:
                key = f"{raw_parent.strip().lower()} > {key}"
            text = CAT_INTROS.get(key)
            if text:
                if lang == "nl":
                    return text
                if tr and tr.get(text, lang):
                    return tr.get(text, lang)
            if parent_label:
                return i18n.t("p_cat_intro_sub", lang, label=label, parent=parent_label)
            return i18n.t("p_cat_intro_top", lang, label=label, shop=cfg["name"])

        def see_also_for(raw_label, raw_parent=None, lang=lang):
            key = (raw_label or "").strip().lower()
            if raw_parent:
                key = f"{raw_parent.strip().lower()} > {key}"
            out = []
            for target in CAT_REFS.get(key, []):
                hit = cat_ref.get(target)
                if not hit or target == key:
                    continue
                c1, c2, path = hit
                name = cat_label(c1, lang) if not c2 else f"{cat_label(c1, lang)} › {cat_label(c2, lang)}"
                out.append((name, path))
            return out

        def listing(label, parent, base, items, intro="", see_also=None, subs=None, all_total=None, site=site):
            pages = max(1, -(-len(items) // PER_PAGE))
            for page in range(1, pages + 1):
                chunk = items[(page - 1) * PER_PAGE: page * PER_PAGE]
                html = site.category(label=label, parent=parent, base=base, books=chunk, page=page, pages=pages, total=len(items), intro=intro,
                                     see_also=see_also, subs=subs, all_total=all_total)
                emit(base if page == 1 else f"{base}pagina/{page}/", html)
            urls.append(site.L(base))

        topo_order = {}   # alle subcategorieën staan op alfabet
        for c in top:
            base = f"/categorie/{c['slug']}/"
            if c["subs"]:
                # Knoppen voor alle subcategorieën (op alfabet) en daaronder alleen de boeken zonder subcategorie.
                sub_buttons = sorted(((cat_label(s["label"], lang), f"{base}{s['slug']}/", len(s["books"]), s["slug"]) for s in c["subs"].values()),
                                     key=lambda x: x[0].lower())
                # Uitzondering: Topografie staat niet op alfabet maar van klein naar groot (provincies, landen, werelddelen, wereld),
                # in de volgorde van het dashboard. Onbekende subcategorieën komen daarna, op alfabet.
                if c["slug"] in topo_order:
                    sub_buttons.sort(key=lambda x: topo_order[c["slug"]].get(x[3], 10 ** 6))
                sub_buttons = [x[:3] for x in sub_buttons]
                own_books = [b for b in c["books"] if not b["c2_slug"]]
                listing(cat_label(c["label"], lang), None, base, own_books, intro_for(c["label"], cat_label(c["label"], lang), None),
                        see_also=see_also_for(c["label"]), subs=sub_buttons, all_total=len(c["books"]))
            else:
                listing(cat_label(c["label"], lang), None, base, c["books"], intro_for(c["label"], cat_label(c["label"], lang), None),
                        see_also=see_also_for(c["label"]))
            for s in sorted(c["subs"].values(), key=lambda s: s["label"].lower()):
                listing(cat_label(s["label"], lang), {"label": cat_label(c["label"], lang), "slug": c["slug"]},
                        f"{base}{s['slug']}/", s["books"], intro_for(s["label"], cat_label(s["label"], lang), cat_label(c["label"], lang), c["label"]),
                        see_also=see_also_for(s["label"], c["label"]))

        for b in books:
            chain = [(cat_label(b["c1_label"], lang), f"/categorie/{b['c1_slug']}/")]
            if b["c2_slug"]:
                chain.append((cat_label(b["c2_label"], lang), f"/categorie/{b['c1_slug']}/{b['c2_slug']}/"))
            emit(b["path"], site.book(b, _book_loc(b, lang, book_tr, cat_label), chain, more_by=author_more.get(b["id"])))
            urls.append(site.L(b["path"]))

        def author_intro(slug, lang=lang):
            """Eigen tekst over de auteur (Auteursbeheer); in een andere taal alleen als de vertaling er is."""
            text = author_texts.get(slug)
            if not text or lang == "nl":
                return text or ""
            return (tr.get(text, lang) if tr else None) or ""

        for ap in author_pages:
            base = f"/auteur/{ap['slug']}/"
            n_pages = max(1, -(-len(ap["books"]) // PER_PAGE))
            for page in range(1, n_pages + 1):
                chunk = ap["books"][(page - 1) * PER_PAGE: page * PER_PAGE]
                emit(base if page == 1 else f"{base}pagina/{page}/",
                     site.author_page(name=ap["name"], slug=ap["slug"], books=chunk, page=page, pages=n_pages, total=len(ap["books"]),
                                      intro=author_intro(ap["slug"], lang)))
            urls.append(site.L(base))

        for b in sold:
            # Verwijs naar de categorie als die nog boeken heeft, anders naar de beginpagina; toon maximaal 4 vergelijkbare boeken.
            c1 = tree.get(b["c1_slug"])
            sub = c1["subs"].get(b["c2_slug"]) if c1 and b["c2_slug"] else None
            chain = []
            if c1:
                chain.append((cat_label(b["c1_label"], lang), f"/categorie/{b['c1_slug']}/"))
            if sub:
                chain.append((cat_label(b["c2_label"], lang), f"/categorie/{b['c1_slug']}/{b['c2_slug']}/"))
            pool = (sub or c1 or {"books": books})["books"][:4]
            emit(b["path"], site.book(b, _book_loc(b, lang, book_tr, cat_label), chain, sold=True, similar=pool))

        if rest_buttons:
            all_main = sorted(({"label": cat_label(c["label"], lang), "slug": c["slug"], "count": len(c["books"]),
                                "has_subs": bool(c["subs"])} for c in top),
                              key=lambda x: x["label"].lower())
            emit("/overige-categorieen/", site.more_categories_page(all_main))
            urls.append(site.L("/overige-categorieen/"))
        emit("/zoeken/", site.search_page())
        emit("/winkelwagen/", site.cart_page())
        emit("/afrekenen/", site.checkout_page())
        emit("/bedankt/", site.thanks_page())
        for slug, key in (("voorwaarden", "p_terms"), ("klachten", "p_complaints"), ("privacy", "p_privacy")):
            tpl = _content_template(slug, lang)
            emit(f"/{slug}/", site.content_page(i18n.t(key, lang), f"/{slug}/", _fill(tpl, cfg, lang)))
            urls.append(site.L(f"/{slug}/"))
        emit("/contact/", site.contact_page())
        urls.append(site.L("/contact/"))
        sites_by_lang[lang] = site
    if "nl" in sites_by_lang:
        _write(out_dir, "404.html", sites_by_lang["nl"].not_found(sites_by_lang))
        _write(out_dir, "403.html", sites_by_lang["nl"].error_page(403, sites_by_lang))
        _write(out_dir, "500.html", sites_by_lang["nl"].error_page(500, sites_by_lang))

    # ---- productfeed voor Google Merchant Center (Nederlandse pagina's, verzending naar Nederland)
    # Eén feed per taal: feed.txt (Nederlands), feed.de.txt, feed.fr.txt, feed.en.txt, elk met de landen die bij die taal horen.
    for _i, (_flang, _fcountries) in enumerate(sorted(_feed_country_langs(cfg).items(), key=lambda kv: (kv[0] != "nl", kv[0]))):
        _name = "feed.txt" if _flang == "nl" else f"feed.{_flang}.txt"
        _write(out_dir, _name, _merchant_feed(books, cfg, book_tr, cat_label, _flang, _fcountries, report=(_i == 0)))
        log(f"Productfeed {_name}: taal {_flang}, landen {', '.join(_fcountries)}.")

    # ---- sitemap, robots, htaccess
    base_url = cfg["base_url"]
    # Een sitemap mag maximaal 50.000 adressen bevatten: daarboven wordt het een index met deelbestanden.
    _hdr = '<?xml version="1.0" encoding="UTF-8"?>'
    _ns = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'
    _chunks = [urls[i:i + 45000] for i in range(0, len(urls), 45000)] or [[]]
    if len(_chunks) == 1:
        _write(out_dir, "sitemap.xml", f"{_hdr}<urlset {_ns}>" + "".join(f"<url><loc>{base_url}{u}</loc></url>" for u in urls) + "</urlset>")
    else:
        for n, ch in enumerate(_chunks, 1):
            _write(out_dir, f"sitemap-{n}.xml", f"{_hdr}<urlset {_ns}>" + "".join(f"<url><loc>{base_url}{u}</loc></url>" for u in ch) + "</urlset>")
        _write(out_dir, "sitemap.xml", f"{_hdr}<sitemapindex {_ns}>" + "".join(f"<sitemap><loc>{base_url}/sitemap-{n}.xml</loc></sitemap>" for n in range(1, len(_chunks) + 1)) + "</sitemapindex>")
    disallow = "".join(f"Disallow: {i18n.localize(p, l)}\n" for l in langs for p in ("/zoeken/", "/winkelwagen/", "/afrekenen/", "/bedankt/"))
    _write(out_dir, "robots.txt", "User-agent: *\n" + disallow + "Disallow: /*.php\n" + f"Sitemap: {base_url}/sitemap.xml\n")
    # llms.txt: korte samenvatting van de winkel voor AI-assistenten (Markdown, in de hoofdmap)
    _ll = [f"# {cfg['name']}", "",
           f"> Webshop met tweedehands en nieuwe boeken van {cfg['owner_name'] or cfg['name']}. Ruim {len(books)} boeken in {len(top)} categorieën, "
           f"persoonlijk verzonden. Prijzen in euro; bestellen kan direct in de webshop.", "",
           "## Categorieën", ""]
    for _c in sorted(top, key=lambda c: -len(c["books"])):
        _subs = ", ".join(s["label"] for s in sorted(_c["subs"].values(), key=lambda s: s["label"].lower())[:6])
        _ll.append(f"- [{_c['label']}]({base_url}/categorie/{_c['slug']}/): {len(_c['books'])} boeken" + (f"; onder meer {_subs}" if _subs else ""))
    _ll += ["", "## Informatie", ""]
    for _p, _n in (("/voorwaarden/", "Algemene voorwaarden en verzendkosten"), ("/klachten/", "Klachtenregeling"),
                   ("/privacy/", "Privacyverklaring"), ("/contact/", "Contact")):
        _ll.append(f"- [{_n}]({base_url}{_p})")
    _ll += ["", "## Overig", "", f"- [Sitemap]({base_url}/sitemap.xml)"]
    if len(langs) > 1:
        _ll.append("- Ook beschikbaar in het " + ", ".join({"en": "Engels", "de": "Duits", "fr": "Frans"}.get(x, x) for x in langs if x != "nl")
                   + f" (bijvoorbeeld {base_url}/{[x for x in langs if x != 'nl'][0]}/).")
    _write(out_dir, "llms.txt", "\n".join(_ll) + "\n")
    if cfg.get("indexnow") and cfg.get("indexnow_key"):
        _write(out_dir, f"{cfg['indexnow_key']}.txt", cfg["indexnow_key"])   # IndexNow: bewijs dat de site van ons is

    # ---- PHP en data
    _write_server_files(out_dir, cfg, data_dir)
    write_catalog(out_dir / data_dir / "catalog.sqlite", books, imported_order_ids, cfg, built_at, category_terms)

    stats.update(author_pages=len(author_pages), author_slugs=[ap["slug"] for ap in author_pages], pages=count_pages, new_images=new_imgs, failed_images=failed_imgs, keep=sorted(used_images),
                 seconds=round(time.time() - t0, 1))
    return stats


def main_build(out_dir="webshop_dist", mode="full", known_images=(), known_pages=None, process_images=True):
    """Bouwt vanuit Postgres. Wordt aangeroepen door main.py / publish."""
    from db import get_connection
    conn = get_connection()
    try:
        books, imported, fetch_image = load_from_postgres(conn)
        stats = build_site(books, out_dir, mode=mode, imported_order_ids=imported, known_images=known_images,
                           known_pages=known_pages, fetch_image=fetch_image, process_images=process_images,
                           category_terms=load_category_terms(conn))
    finally:
        conn.close()
    return stats


if __name__ == "__main__":
    print(main_build(*(sys.argv[1:2] or ["webshop_dist"])))
