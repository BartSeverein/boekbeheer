"""
webshop/publish.py — het hele traject in één commando: orders overnemen → site bouwen → naar de server zetten.

Volgorde is belangrijk: eerst de betaalde webshop-bestellingen verwerken in de voorraad, dan pas bouwen, zodat de nieuwe
catalogus (voorraad) en de lijst 'al verwerkte bestellingen' bij elkaar passen. Zie ook de uitleg in de README.
"""
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from pathlib import Path

from .authors import known_page_slugs, remember_pages
from .build import build_site, load_author_texts, load_category_terms, load_from_postgres
from .common import shop_config
from .deploy import (DeployError, connect_from_env, deploy, manifest_views, read_manifest)
from .orders import import_shop_orders, sync_intime_status



def _purge_personal_data(shop_db, cfg, log):
    """Laat de server de persoonsgegevens wissen van bestellingen die veilig in de eigen administratie staan (zie php/purge.php)."""
    import hashlib
    import sqlite3
    import requests
    try:
        con = sqlite3.connect(shop_db)
        ids = [str(r[0]) for r in con.execute("SELECT id FROM orders WHERE status = 'paid' AND COALESCE(email, '') <> '' AND id IN (SELECT order_id FROM order_lines)")]
        con.close()
        token = hashlib.sha256(("purge|" + cfg["data_key"]).encode()).hexdigest()
        r = requests.post(cfg["base_url"].rstrip("/") + "/purge.php", data={"t": token, "ids": ",".join(ids)}, timeout=30)
        if r.ok:
            d = r.json()
            log(f"Persoonsgegevens op de server gewist: {d.get('paid', 0)} betaalde, {d.get('unpaid', 0)} niet-betaalde bestelling(en).")
            if d.get("wait_mail") or d.get("wait_intime") or d.get("left_unpaid"):
                log(f"Nog met gegevens op de server: {d.get('wait_mail', 0)} betaald zonder verzonden mails, {d.get('wait_intime', 0)} betaald zonder Intime-zending, {d.get('left_unpaid', 0)} niet-betaald (jonger dan 7 dagen).")
        else:
            log(f"Persoonsgegevens wissen: server antwoordde HTTP {r.status_code} (purge.php staat er misschien nog niet; volgende run opnieuw).")
    except Exception as exc:  # nooit de run laten mislukken
        log(f"Persoonsgegevens wissen overgeslagen: {exc}")

def _download_shop_db(remote, cfg, log):
    rel = f"d-{cfg['data_key']}/shop.sqlite"
    for attempt in range(3):
        raw = remote.read_bytes(rel)
        if raw is None:
            return None
        fd, path = tempfile.mkstemp(suffix=".sqlite")
        os.close(fd)
        Path(path).write_bytes(raw)
        try:
            con = sqlite3.connect(path)
            ok = con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            con.close()
        except sqlite3.Error:
            ok = False
        if ok:
            return path
        os.unlink(path)
        time.sleep(2)   # mogelijk midden in een schrijfactie gelezen: opnieuw
    raise DeployError("shop.sqlite op de server is niet te lezen (corrupt of steeds in gebruik); er is niets gewijzigd.")


def load_cards(conn, cfg):
    """Kaarten die te koop staan (titel, prijs, voorraad, beide scans), als regels voor de tabel 'cards' van de catalogus."""
    from .common import kaart_id, kaart_thumb_rel
    base = (cfg.get("cards_base") or "").rstrip("/")
    nl_ship = int(cfg["postcard_shipping_cents"][0])
    rows = None
    for hv in ("COALESCE(k.voorkant_md5, md5(k.voorkant))", "md5(k.voorkant)"):   # opgeslagen controlegetal (kaarten_hash.sql), anders uitrekenen
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT k.kaartnummer, btrim(k.titel) AS titel, k.prijs, k.amount, __HV__ AS hv, pl.naam AS plaats
                    FROM kaarten k LEFT JOIN kaart_plaatsen pl ON pl.id = k.plaats_id
                    WHERE COALESCE(btrim(k.titel), '') <> '' AND k.prijs IS NOT NULL AND COALESCE(k.amount, 0) > 0
                      AND k.voorkant IS NOT NULL AND k.achterkant IS NOT NULL
                    """.replace("__HV__", hv)
                )
                rows = cur.fetchall()
            break
        except Exception:
            conn.rollback()
    if rows is None:
        raise RuntimeError("kaarten lezen mislukt")
    cards = []
    for r in rows:
        cid = kaart_id(r["kaartnummer"])
        if cid is None:
            continue
        cards.append({"id": cid, "kaartnummer": r["kaartnummer"], "title": r["titel"], "price_cents": int(round(float(r["prijs"]) * 100)),
                      "ship_cents": nl_ship, "amount": int(r["amount"]), "plaats": r["plaats"],
                      "img": f"{base}/{kaart_thumb_rel(r['kaartnummer'], r['hv'])}" if base else ""})
    return cards


def publish(mode="full", execute=False, max_minutes=120, allow_overwrite=False, out_dir="webshop_dist", remote=None, conn=None,
            update_book=None, log=print):
    t0 = time.time()
    cfg = shop_config()
    own_conn = conn is None
    if conn is None:
        from db import get_connection
        conn = get_connection()
    remote = remote or connect_from_env()
    summary = {}
    try:
        manifest = read_manifest(remote)
        images, pages = manifest_views(manifest)

        # 1. betaalde bestellingen overnemen
        shop_db = _download_shop_db(remote, cfg, log)
        if shop_db:
            new, done, attention = import_shop_orders(conn, shop_db, execute=execute, update_book=update_book, log=log)
            log(f"Webshop-bestellingen: {new} nieuw{' (proefrun, niets verwerkt)' if not execute else ''}, voorraad aangepast voor {done} eenheden.")
            summary.update(new_orders=new, stock_updates=done)
            if execute and attention:
                import sync
                sync._log(conn, "pull", "orders", "error", "\n".join(attention), platform="Webshop")
                conn.commit()
            if cfg.get("intime_key"):
                try:
                    from . import webwinkelkeur
                    _inv = (lambda email, name, order_no: webwinkelkeur.send_invitation(cfg, email, name, order_no, log=log)) \
                        if (execute and webwinkelkeur.configured(cfg)) else None
                    n_ship = sync_intime_status(conn, shop_db, cfg["intime_key"], execute=execute, log=log, invite=_inv)
                    log(f"Intime: {n_ship} webshop-bestelling(en) op 'verstuurd' gezet.")
                except Exception as exc:  # een storing bij Intime mag het bijwerken van de webshop nooit tegenhouden
                    log(f"Intime-terugkoppeling overgeslagen: {exc}")
            if execute:
                _purge_personal_data(shop_db, cfg, log)
            os.unlink(shop_db)
        else:
            log("Nog geen shop.sqlite op de server (nog geen bestellingen).")

        # 2. bouwen
        books, imported, fetch_image = load_from_postgres(conn)
        author_texts = load_author_texts(conn)
        with conn.cursor() as _cur:
            known_authors = known_page_slugs(_cur)
        category_terms = load_category_terms(conn)
        try:   # kortingscodes uit de dashboard-instellingen mee de catalogus in
            import sync
            from .common import DISCOUNT_SETTING, parse_discount_codes
            cfg["discount_codes"] = parse_discount_codes(sync._get_setting(conn, DISCOUNT_SETTING, "[]"))
            log(f"Kortingscodes: {len(cfg['discount_codes'])} actief.")
            from .common import DAILY_SETTING, parse_daily_setting
            cfg["daily_code"] = parse_daily_setting(sync._get_setting(conn, DAILY_SETTING, "{}"))
            log(f"Dagcode: {'aan, ' + str(cfg['daily_code']['pct']) + '% korting' if cfg['daily_code']['active'] else 'uit'}.")
        except Exception as exc:   # codes zijn een extraatje: een fout hier mag het publiceren niet stoppen
            cfg["discount_codes"] = []
            log(f"Kortingscodes overgeslagen: {exc}")
        try:   # ansichtkaarten mee de catalogus in (winkelwagen en afrekenen op severein.nl)
            cfg["cards"] = load_cards(conn, cfg)
            # Per plaats: hoeveel kaarten er te koop zijn (voor de verwijzing op boekpagina's over die plaats).
            from .common import kaarten_slug, norm
            places = {}
            for c in cfg["cards"]:
                if c.get("plaats"):
                    e = places.setdefault(norm(c["plaats"]), {"name": c["plaats"], "n": 0, "slug": kaarten_slug(c["plaats"])})
                    e["n"] += 1
            cfg["card_places"] = places
            log(f"Ansichtkaarten in de catalogus: {len(cfg['cards'])}.")
        except Exception as exc:   # een fout hier (bijvoorbeeld nog geen kaartentabel) mag het publiceren van de boeken niet stoppen
            conn.rollback()
            cfg["cards"] = []
            cfg["card_places"] = {}
            log(f"Ansichtkaarten overgeslagen: {exc}")
        image_deadline = time.time() + max_minutes * 60 * 0.4
        translator = None
        if mode == "full" and len(cfg["langs"]) > 1:
            from .translate import PgStore, Translator
            # Zonder sleutel of in een proefrun wordt er niets naar DeepL gestuurd; bewaarde vertalingen worden wel gebruikt.
            translator = Translator(cfg["deepl_key"], PgStore(conn), cfg["deepl_max_chars"], readonly=not execute, log=log,
                                    total_cap=cfg["deepl_total_chars"])
            if not cfg["deepl_key"]:
                log("Geen WEBSHOP_DEEPL_KEY: beschrijvingen blijven Nederlands op de andere talen.")
        stats = build_site(books, out_dir, cfg, mode=mode, imported_order_ids=imported, known_images=images,
                           known_pages=pages, fetch_image=fetch_image, process_images=execute,
                           image_deadline=image_deadline, translator=translator, author_texts=author_texts,
                           category_terms=category_terms, log=log, known_author_slugs=known_authors)
        log(f"Gebouwd: {stats.get('books')} boeken, {stats.get('pages', 0)} pagina's in {stats.get('seconds')} s.")
        if stats.get("author_pages") is not None:
            log(f"Auteurspagina's: {stats['author_pages']} per taal (auteurs met 3 of meer boeken, en wie al een pagina had zolang er nog 2 zijn).")
            if execute:
                try:
                    remember_pages(conn, stats.get("author_slugs") or [])
                except Exception as exc:   # het geheugen is een extraatje: een fout mag het publiceren niet stoppen
                    conn.rollback()
                    log(f"Auteurspagina's onthouden overgeslagen: {exc}")

        # 3. uploaden
        remaining = max(60, max_minutes * 60 - (time.time() - t0))
        result = deploy(remote, out_dir, mode=mode, execute=execute, keep=stats.get("keep", []), time_budget=remaining,
                        allow_overwrite=allow_overwrite or os.environ.get("WEBSHOP_ALLOW_OVERWRITE") == "1", log=log)
        changed = result.pop("changed_rels", [])
        summary.update(result)
        if execute and mode == "full" and changed:
            try:
                from .indexnow import notify
                notify(cfg, changed, log=log)
            except Exception as exc:   # een melding aan zoekmachines mag het publiceren nooit tegenhouden
                log(f"IndexNow overgeslagen: {exc}")
        if execute and mode == "full":
            try:   # controle van de foutpagina: staat de .htaccess goed en bestaat 404.html op de server?
                local_ht = (Path(out_dir) / ".htaccess").read_bytes()
                remote_ht = remote.read_bytes(".htaccess") or b""
                if remote_ht != local_ht:
                    remote.put(".htaccess", data=local_ht)
                    log(".htaccess op de server week af van de nieuwe en is vervangen.")
                has_err = b"ErrorDocument 404 /404.html" in remote_ht
                log(f"Foutpagina: .htaccess bevat ErrorDocument = {'ja' if has_err else 'nee (nu hersteld)'}; "
                    f"404.html op de server = {'ja' if remote.exists('404.html') else 'NEE'}.")
            except Exception as exc:
                log(f"Foutpagina-controle overgeslagen: {exc}")
            try:   # live controle vanaf de GitHub-server: toont de site de eigen 404-pagina, en is de datamap afgesloten?
                import secrets
                import urllib.error
                import urllib.request

                def _probe(url):
                    req = urllib.request.Request(url, headers={"User-Agent": "severein-controle"})
                    try:
                        with urllib.request.urlopen(req, timeout=20) as r:
                            return r.status, r.read(30000).decode("utf-8", "replace"), dict(r.headers)
                    except urllib.error.HTTPError as e:
                        return e.code, e.read(30000).decode("utf-8", "replace"), dict(e.headers)

                base = cfg["base_url"].rstrip("/")
                code, body, hdr = _probe(f"{base}/bestaat-niet-{secrets.token_hex(4)}")
                own = "Pagina niet gevonden" in body
                heads = {k.lower(): v for k, v in hdr.items()}
                log(f"Live controle onbekend adres: HTTP {code}; eigen foutpagina = {'ja' if own else 'NEE (standaard serverpagina)'}; "
                    f"server = {heads.get('server', '?')}; .htaccess-header (nosniff) = {'ja' if 'x-content-type-options' in heads else 'NEE'}.")
                for name in ("catalog.sqlite", "shop.sqlite"):
                    c2, _b, _h = _probe(f"{base}/d-{cfg['data_key']}/{name}")
                    log(f"Live controle datamap ({name}): HTTP {c2} " + ("— GOED, afgesloten." if c2 in (401, 403, 404) else "— LET OP: bereikbaar vanaf internet!"))
            except Exception as exc:
                log(f"Live controle overgeslagen: {exc}")
        if execute:
            import sync
            status = "ok" if result["complete"] else "error"
            detail = (f"webshop {mode}: {result['uploaded']} geüpload, {result['deleted']} verwijderd, {result['failed']} mislukt"
                      + ("" if result["complete"] else " (niet compleet; volgende run gaat verder)"))
            # Een niet-complete run is bij de eerste grote upload normaal; alleen echte mislukkingen geven een foutmelding.
            sync._log(conn, "push", "webshop", "error" if result["failed"] else "ok", detail, platform="Webshop")
            conn.commit()
        return summary
    finally:
        if own_conn:
            conn.close()
