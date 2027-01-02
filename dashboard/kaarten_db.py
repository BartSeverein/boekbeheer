"""
kaarten_db.py — Alles voor de ansichtkaarten (de pagina's Nieuwe kaart, Kaartdetails, Kaartplaatsbeheer en het
kaarten-deel van Uitgeversbeheer). Staat apart van common.py, zodat de boeken er niets van merken.

Tabellen: zie kaarten_1_tabellen.sql (kaarten, kaart_plaatsen, kaart_uitgevers, kaart_themas, kaart_perioden, ...).
Kleur van de kaarten in grafieken en op de kaartenshop: groen, #6fc16f.
"""

import io
import re

import streamlit as st

KAART_GROEN = "#6fc16f"
KLEUREN = ["Zwart/wit", "Ingekleurd", "Kleur"]


def _connect():
    from common import _dict_connect   # pas hier geïmporteerd: common.py is groot en heeft zelf Streamlit nodig
    return _dict_connect()


def _gedeelde_conn():
    """
    Eén verbinding per browsersessie, die tussen de herlaadrondes van Streamlit open blijft. Elke vraag met een nieuwe verbinding
    kost een kwart tot een halve seconde (opbouw, TLS); met zes of acht vragen per klik is dat wat je als traagheid merkt.
    Autocommit: elke opdracht staat op zichzelf. Meerdelige wijzigingen (opslaan van een kaart) gebruiken een eigen verbinding.
    """
    conn = st.session_state.get("_kaarten_conn")
    if conn is None or conn.closed:
        conn = _connect()
        conn.autocommit = True
        st.session_state["_kaarten_conn"] = conn
    return conn


def _met_gedeelde_conn(actie):
    """Voert actie(cursor) uit op de gedeelde verbinding; is die intussen verbroken (stil gelegen), dan eenmaal opnieuw verbinden."""
    import time
    import psycopg2
    for poging in (1, 2):
        conn = _gedeelde_conn()
        t0 = time.perf_counter()
        try:
            with conn.cursor() as cur:
                return actie(cur)
        except (psycopg2.OperationalError, psycopg2.InterfaceError):
            st.session_state.pop("_kaarten_conn", None)
            try:
                conn.close()
            except Exception:
                pass
            if poging == 2:
                raise
        finally:
            n, ms = st.session_state.get("_db_stat", (0, 0.0))   # meting voor het regeltje op Kaartdetails
            st.session_state["_db_stat"] = (n + 1, ms + (time.perf_counter() - t0) * 1000)


def _query(sql, params=None):
    def actie(cur):
        cur.execute(sql, params or {})
        return cur.fetchall()
    return _met_gedeelde_conn(actie)


def _execute(sql, params=None):
    """Voert één schrijfopdracht uit. Geeft het aantal geraakte rijen terug."""
    def actie(cur):
        cur.execute(sql, params or {})
        return cur.rowcount
    return _met_gedeelde_conn(actie)


def tabellen_aanwezig():
    """False zolang kaarten_1_tabellen.sql nog niet is uitgevoerd."""
    if st.session_state.get("_kaarten_tabellen_ok"):
        return True
    try:
        ok = bool(_query("SELECT to_regclass('public.kaarten') AS t")[0]["t"])
    except Exception:
        return False
    if ok:
        st.session_state["_kaarten_tabellen_ok"] = True
    return ok


def toon_tabellen_melding():
    if not tabellen_aanwezig():
        st.error("De tabellen voor de kaarten bestaan nog niet. Voer kaarten_1_tabellen.sql, kaarten_2_plaatsen_themas.sql en kaarten_3_uitgevers.sql uit in Supabase.")
        st.stop()


# ---------- Keuzelijsten ----------

@st.cache_data(ttl=300, show_spinner=False, max_entries=5)
def get_provincies():
    return [r["naam"] for r in _query("SELECT naam FROM kaart_provincies ORDER BY volgorde, naam")]


@st.cache_data(ttl=300, show_spinner=False, max_entries=30)
def get_plaatsen(provincie):
    """[(id, naam)] van een provincie, alfabetisch."""
    rows = _query("SELECT id, naam FROM kaart_plaatsen WHERE provincie = %(p)s ORDER BY lower(naam)", {"p": provincie})
    return [(r["id"], r["naam"]) for r in rows]


@st.cache_data(ttl=300, show_spinner=False, max_entries=2)
def alle_plaatsen():
    """[(provincie, naam)] van alle plaatsen in je lijst; Claude kiest uit deze lijst."""
    rows = _query("SELECT provincie, naam FROM kaart_plaatsen ORDER BY provincie, lower(naam)")
    return [(r["provincie"], r["naam"]) for r in rows]


@st.cache_data(ttl=300, show_spinner=False, max_entries=5)
def get_themas():
    return [r["naam"] for r in _query("SELECT naam FROM kaart_themas ORDER BY naam")]


@st.cache_data(ttl=300, show_spinner=False, max_entries=5)
def get_perioden():
    return [r["naam"] for r in _query("SELECT naam FROM kaart_perioden ORDER BY volgorde, naam")]


def uitgever_label(naam, plaats):
    return f"{naam}; {plaats}" if plaats else naam


@st.cache_data(ttl=300, show_spinner=False, max_entries=5)
def get_uitgevers():
    """[(id, label)] alfabetisch, label = 'Naam; Plaats' (zoals in je eigen lijst)."""
    rows = _query("SELECT id, naam, plaats FROM kaart_uitgevers ORDER BY lower(naam), lower(plaats)")
    return [(r["id"], uitgever_label(r["naam"], r["plaats"])) for r in rows]


def _wis_kaartcache():
    """Na elke wijziging aan kaarten: de getoonde scans en het aantal kaarten opnieuw ophalen."""
    get_scans.clear()
    aantal_kaarten.clear()
    zoek_kaarten.clear()


def clear_lijsten():
    for f in (get_provincies, get_plaatsen, get_themas, get_perioden, get_uitgevers):
        f.clear()


def periode_voor_jaar(jaar):
    """Welke periode hoort bij een jaartal? None als het jaartal leeg is of in geen enkele periode past."""
    if not jaar:
        return None
    namen = get_perioden()
    for naam in namen:
        m = re.match(r"^Voor (\d{4})$", naam)
        if m and jaar < int(m.group(1)):
            return naam
        m = re.match(r"^(\d{4})-(\d{4})$", naam)
        if m and int(m.group(1)) <= jaar <= int(m.group(2)):
            return naam
        m = re.match(r"^(\d{4}) en later$", naam)
        if m and jaar >= int(m.group(1)):
            return naam
    return None


# ---------- Foto's ----------

KAART_MAX_PX = 1600   # langste zijde van de opgeslagen scan


def verklein_scan(data, max_px=KAART_MAX_PX):
    """Maakt van een scan een JPEG met hoogstens max_px op de langste zijde. Geeft bytes terug."""
    from PIL import Image, ImageOps
    img = Image.open(io.BytesIO(data))
    img = ImageOps.exif_transpose(img).convert("RGB")
    img.thumbnail((max_px, max_px))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=82, optimize=True)
    return buf.getvalue()


def kaartnummer_uit_bestandsnaam(naam):
    """'260112_01v.jpg' -> ('260112_01', 'v'). Geeft (None, None) als de naam niet op v of a eindigt."""
    stam = re.sub(r"\.[A-Za-z0-9]+$", "", naam or "").strip()
    m = re.match(r"^(.+?)([vaVA])$", stam)
    if not m:
        return None, None
    return m.group(1), m.group(2).lower()


def kaartnummer_uit_volgnummer(naam):
    """
    Voor scans die gewoon doorgenummerd zijn, zonder v en a: oneven = voorkant, even = achterkant, twee opeenvolgende scans zijn één kaart.
    '260130_001.jpg' -> ('260130_01', 'v'); '260130_002.jpg' -> ('260130_01', 'a'); '260130_003.jpg' -> ('260130_02', 'v').
    Geeft (None, None) als de naam niet op een volgnummer eindigt.
    """
    stam = re.sub(r"\.[A-Za-z0-9]+$", "", naam or "").strip()
    m = re.match(r"^(.+?)[_ -]?(\d+)$", stam)
    if not m or int(m.group(2)) < 1:
        return None, None
    n = int(m.group(2))
    kaart = (n + 1) // 2
    return f"{m.group(1).rstrip('_ -')}_{kaart:0{3 if kaart > 99 else 2}d}", ("v" if n % 2 else "a")


# ---------- Kaarten ----------

KAART_VELDEN = ["titel", "provincie", "plaats_id", "uitgever_id", "periode", "jaar_uitgave", "beschreven", "gelopen",
                "stempeldoordruk", "kleur", "prijs", "amount", "locatie", "opmerking"]


def kaart_bestaat(kaartnummer):
    return bool(_query("SELECT 1 AS x FROM kaarten WHERE kaartnummer = %(n)s", {"n": kaartnummer}))


def _zet_themas(cur, kaartnummer, themas):
    cur.execute("DELETE FROM kaart_thema_koppeling WHERE kaartnummer = %(n)s", {"n": kaartnummer})
    for i, t in enumerate(themas or []):
        cur.execute(
            "INSERT INTO kaart_thema_koppeling (kaartnummer, thema, is_hoofd) VALUES (%(n)s, %(t)s, %(h)s)",
            {"n": kaartnummer, "t": t, "h": i == 0},
        )


def provincies_voor_plaats(naam):
    """Alle provincies waarin al een plaats met deze naam (of een bekende schrijfwijze) staat."""
    naam = re.sub(r"\s+", " ", (naam or "")).strip()
    if not naam:
        return []
    rows = _query(
        """
        SELECT provincie FROM kaart_plaatsen WHERE lower(naam) = lower(%(n)s)
        UNION
        SELECT provincie FROM kaart_plaats_alias WHERE lower(alias) = lower(%(n)s)
        ORDER BY 1
        """,
        {"n": naam},
    )
    return [r["provincie"] for r in rows]


def plaats_id_voor(provincie, naam):
    """
    Het id van een plaats bij een provincie, op naam (hoofdletters maken niet uit; een bekende afwijkende schrijfwijze telt ook).
    Staat de plaats niet in de lijst, dan volgt een ValueError: nieuwe plaatsen voeg je toe bij Kaartplaatsbeheer. Geeft None bij een lege naam of provincie.
    """
    naam = re.sub(r"\s+", " ", (naam or "")).strip()
    if not naam or not provincie:
        return None
    rows = _query("SELECT id FROM kaart_plaatsen WHERE provincie = %(p)s AND lower(naam) = lower(%(n)s)", {"p": provincie, "n": naam})
    if not rows:
        rows = _query(
            """
            SELECT p.id FROM kaart_plaats_alias a JOIN kaart_plaatsen p ON p.provincie = a.provincie AND p.naam = a.plaats
            WHERE a.provincie = %(p)s AND lower(a.alias) = lower(%(n)s)
            """,
            {"p": provincie, "n": naam},
        )
    if rows:
        return rows[0]["id"]
    raise ValueError(f"'{naam}' staat niet in de lijst met plaatsen van {provincie}. Kies een plaats uit de lijst, of voeg de plaats eerst toe bij Kaartplaatsbeheer.")


def _los_plaats_op(velden):
    """Een getypte plaatsnaam ('_plaats_naam') wordt een plaats_id en een getypte uitgever ('_uitgever_nieuw') een uitgever_id; nieuwe worden daarbij toegevoegd."""
    velden = dict(velden)
    naam = velden.pop("_plaats_naam", None)
    if naam:
        velden["plaats_id"] = plaats_id_voor(velden.get("provincie"), naam)
    nieuwe_uitgever = velden.pop("_uitgever_nieuw", None)   # getypt in het vrije veld: 'naam ; plaats'; wint van de keuze in de lijst
    if nieuwe_uitgever:
        velden["uitgever_id"] = uitgever_id_voor(nieuwe_uitgever)
    return velden


def uitgever_id_voor(tekst):
    """
    Het id van een uitgever uit een getypte tekst in de vorm 'naam ; plaats' (de plaats mag ontbreken). Bestaat de uitgever nog niet
    (hoofdletters maken niet uit), dan wordt hij toegevoegd. Geeft None bij een lege tekst.
    """
    naam, _, plaats = (tekst or "").partition(";")
    naam, plaats = re.sub(r"\s+", " ", naam).strip(), re.sub(r"\s+", " ", plaats).strip()
    if not naam:
        return None
    rows = _query("SELECT id FROM kaart_uitgevers WHERE lower(naam) = lower(%(n)s) AND lower(plaats) = lower(%(p)s)", {"n": naam, "p": plaats})
    if rows:
        return rows[0]["id"]
    _execute("INSERT INTO kaart_uitgevers (naam, plaats) VALUES (%(n)s, %(p)s) ON CONFLICT (naam, plaats) DO NOTHING", {"n": naam, "p": plaats})
    clear_lijsten()
    return _query("SELECT id FROM kaart_uitgevers WHERE lower(naam) = lower(%(n)s) AND lower(plaats) = lower(%(p)s)", {"n": naam, "p": plaats})[0]["id"]


def maak_kaart(kaartnummer, velden, themas, voorkant, achterkant, door):
    """Slaat een nieuwe kaart op, met altijd twee scans. Gooit ValueError bij een fout die de gebruiker kan oplossen."""
    velden = _los_plaats_op(velden)
    kaartnummer = (kaartnummer or "").strip()
    if not kaartnummer:
        raise ValueError("Vul een kaartnummer in.")
    if not voorkant or not achterkant:
        raise ValueError("Een kaart heeft altijd twee scans: voorkant én achterkant.")
    if kaart_bestaat(kaartnummer):
        raise ValueError(f"Kaartnummer {kaartnummer} bestaat al.")
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO kaarten (kaartnummer, titel, provincie, plaats_id, uitgever_id, periode, jaar_uitgave, beschreven,
                                     gelopen, stempeldoordruk, kleur, prijs, amount, locatie, opmerking, voorkant, achterkant, created_by)
                VALUES (%(kaartnummer)s, %(titel)s, %(provincie)s, %(plaats_id)s, %(uitgever_id)s, %(periode)s, %(jaar_uitgave)s,
                        %(beschreven)s, %(gelopen)s, %(stempeldoordruk)s, %(kleur)s, %(prijs)s, %(amount)s, %(locatie)s, %(opmerking)s,
                        %(voorkant)s, %(achterkant)s, %(door)s)
                """,
                {**{v: velden.get(v) for v in KAART_VELDEN}, "kaartnummer": kaartnummer,
                 "voorkant": voorkant, "achterkant": achterkant, "door": door},
            )
            _zet_themas(cur, kaartnummer, themas)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _wis_kaartcache()


def wijzig_kaart(kaartnummer, velden, themas, voorkant=None, achterkant=None):
    """Past een kaart aan. Een scan die None is blijft zoals hij was."""
    velden = _los_plaats_op(velden)
    bewerkbaar = [v for v in KAART_VELDEN if v != "locatie"]   # de locatie wordt niet meer gebruikt; een oude waarde blijft staan
    sets = [f"{v} = %({v})s" for v in bewerkbaar]
    params = {v: velden.get(v) for v in bewerkbaar}
    params["n"] = kaartnummer
    if voorkant:
        sets.append("voorkant = %(voorkant)s"); params["voorkant"] = voorkant
    if achterkant:
        sets.append("achterkant = %(achterkant)s"); params["achterkant"] = achterkant
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE kaarten SET {', '.join(sets)} WHERE kaartnummer = %(n)s", params)
            _zet_themas(cur, kaartnummer, themas)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    _wis_kaartcache()


def verwijder_kaart(kaartnummer):
    n = _execute("DELETE FROM kaarten WHERE kaartnummer = %(n)s", {"n": kaartnummer})
    _wis_kaartcache()
    return n


@st.cache_data(ttl=30, show_spinner=False, max_entries=40)
def zoek_kaarten(tekst="", provincie=None, plaats_id=None, thema=None, alleen_voorraad=False, limiet=200):
    """Zoekt op kaartnummer, titel of plaatsnaam. Geeft lichte rijen (zonder scans) terug, nieuwste eerst."""
    where, p = ["TRUE"], {"lim": limiet}
    tekst = (tekst or "").strip()
    if tekst:
        where.append("(k.kaartnummer ILIKE %(t)s OR k.titel ILIKE %(t)s OR pl.naam ILIKE %(t)s OR k.opmerking ILIKE %(t)s)")
        p["t"] = f"%{tekst}%"
    if provincie:
        where.append("k.provincie = %(prov)s"); p["prov"] = provincie
    if plaats_id:
        where.append("k.plaats_id = %(plaats)s"); p["plaats"] = plaats_id
    if thema:
        where.append("EXISTS (SELECT 1 FROM kaart_thema_koppeling t WHERE t.kaartnummer = k.kaartnummer AND t.thema = %(thema)s)")
        p["thema"] = thema
    if alleen_voorraad:
        where.append("k.amount > 0")
    return _query(
        f"""
        SELECT k.kaartnummer, k.titel, k.provincie, pl.naam AS plaats, k.prijs, k.amount, k.locatie, k.created_at
        FROM kaarten k LEFT JOIN kaart_plaatsen pl ON pl.id = k.plaats_id
        WHERE {' AND '.join(where)}
        ORDER BY k.created_at DESC, k.kaartnummer DESC
        LIMIT %(lim)s
        """,
        p,
    )


@st.cache_data(ttl=900, show_spinner=False, max_entries=12)
def get_scans(kaartnummer):
    """(voorkant, achterkant) als bytes. In de cache: de scans zijn ongeveer 0,5 MB, die haal je niet bij elke klik opnieuw op."""
    rows = _query("SELECT voorkant, achterkant FROM kaarten WHERE kaartnummer = %(n)s", {"n": kaartnummer})
    if not rows:
        return None, None
    return (bytes(rows[0]["voorkant"]) if rows[0]["voorkant"] is not None else None,
            bytes(rows[0]["achterkant"]) if rows[0]["achterkant"] is not None else None)


def get_kaart(kaartnummer, met_scans=True):
    rows = _query(
        """
        SELECT k.kaartnummer, k.titel, k.provincie, k.plaats_id, k.uitgever_id, k.periode, k.jaar_uitgave, k.beschreven, k.gelopen,
               k.stempeldoordruk, k.kleur, k.prijs, k.amount, k.locatie, k.opmerking, k.created_by, k.created_at,
               (SELECT CASE WHEN COALESCE(u.plaats, '') <> '' THEN u.naam || '; ' || u.plaats ELSE u.naam END
                FROM kaart_uitgevers u WHERE u.id = k.uitgever_id) AS uitgever_tekst,
               COALESCE((SELECT array_agg(t.thema ORDER BY t.is_hoofd DESC, t.thema) FROM kaart_thema_koppeling t
                         WHERE t.kaartnummer = k.kaartnummer), ARRAY[]::text[]) AS themas
        FROM kaarten k WHERE k.kaartnummer = %(n)s
        """,
        {"n": kaartnummer},
    )
    if not rows:
        return None
    kaart = dict(rows[0])
    kaart["themas"] = list(kaart["themas"] or [])
    if met_scans:
        kaart["voorkant"], kaart["achterkant"] = get_scans(kaartnummer)
    return kaart


@st.cache_data(ttl=60, show_spinner=False)
def aantal_kaarten():
    return _query("SELECT count(*) AS n, COALESCE(sum(amount), 0) AS voorraad FROM kaarten")[0]


@st.cache_data(ttl=60, show_spinner=False)
def kaarten_tellingen():
    """Voor de startpagina: kaarten die te koop staan (titel en voorraad), en kaarten zonder titel (de bulkwachtrij)."""
    return _query("""SELECT count(*) FILTER (WHERE COALESCE(btrim(titel), '') <> '' AND COALESCE(amount, 0) > 0) AS met_titel,
                            count(*) FILTER (WHERE COALESCE(btrim(titel), '') = '') AS zonder_titel
                     FROM kaarten""")[0]


@st.cache_data(ttl=600, show_spinner=False)
def kaarten_voorraad_metingen(max_maanden=60):
    """De maandelijkse metingen (oudste eerst) als lijst van dicts: measured_on, titles, value. Lege lijst als er nog geen zijn."""
    if not _query("SELECT to_regclass('kaarten_stock_snapshots') AS t")[0]["t"]:
        return []
    rows = _query("SELECT measured_on, titles, value FROM kaarten_stock_snapshots ORDER BY measured_on DESC LIMIT %(n)s",
                  {"n": int(max_maanden)})
    return [{"measured_on": r["measured_on"], "titles": int(r["titles"]), "value": float(r["value"] or 0)} for r in reversed(rows)]


@st.cache_data(ttl=300, show_spinner=False)
def kaarten_voorraad_nu():
    """De stand van nu, geteld zoals de maandmeting."""
    r = _query("""SELECT count(*) AS titles, COALESCE(sum(COALESCE(prijs, 0) * amount), 0) AS value FROM kaarten
                  WHERE COALESCE(btrim(titel), '') <> '' AND COALESCE(amount, 0) > 0""")[0]
    return {"titles": int(r["titles"]), "value": float(r["value"] or 0)}


# ---------- Plaatsbeheer ----------

def plaatsen_met_aantal(provincie):
    return _query(
        """
        SELECT p.id, p.naam, p.eiland, (SELECT count(*) FROM kaarten k WHERE k.plaats_id = p.id) AS kaarten
        FROM kaart_plaatsen p WHERE p.provincie = %(p)s ORDER BY lower(p.naam)
        """,
        {"p": provincie},
    )


def voeg_plaats_toe(provincie, naam):
    naam = (naam or "").strip()
    if not naam:
        raise ValueError("Vul een plaatsnaam in.")
    n = _execute("INSERT INTO kaart_plaatsen (provincie, naam) VALUES (%(p)s, %(n)s) ON CONFLICT (provincie, naam) DO NOTHING",
                 {"p": provincie, "n": naam})
    clear_lijsten()
    if not n:
        raise ValueError(f"{naam} staat al bij {provincie}.")


def hernoem_plaats(plaats_id, nieuwe_naam):
    nieuwe_naam = (nieuwe_naam or "").strip()
    if not nieuwe_naam:
        raise ValueError("De naam mag niet leeg zijn.")
    try:
        _execute("UPDATE kaart_plaatsen SET naam = %(n)s WHERE id = %(i)s", {"n": nieuwe_naam, "i": plaats_id})
    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            raise ValueError(f"{nieuwe_naam} bestaat al in deze provincie. Gebruik 'Samenvoegen'.")
        raise
    clear_lijsten()


def verwijder_plaats(plaats_id):
    gebruikt = _query("SELECT count(*) AS n FROM kaarten WHERE plaats_id = %(i)s", {"i": plaats_id})[0]["n"]
    if gebruikt:
        raise ValueError(f"Er hangen nog {gebruikt} kaarten aan deze plaats. Voeg haar eerst samen met een andere plaats.")
    _execute("DELETE FROM kaart_plaatsen WHERE id = %(i)s", {"i": plaats_id})
    clear_lijsten()


def voeg_plaatsen_samen(van_id, naar_id):
    """Alle kaarten van 'van' gaan naar 'naar'; de oude naam wordt een afwijkende schrijfwijze van 'naar'."""
    if van_id == naar_id:
        raise ValueError("Kies twee verschillende plaatsen.")
    conn = _connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT provincie, naam FROM kaart_plaatsen WHERE id = %(i)s", {"i": van_id}); van = cur.fetchone()
            cur.execute("SELECT provincie, naam FROM kaart_plaatsen WHERE id = %(i)s", {"i": naar_id}); naar = cur.fetchone()
            if not van or not naar:
                raise ValueError("Plaats niet gevonden.")
            cur.execute("UPDATE kaarten SET plaats_id = %(n)s, provincie = %(p)s WHERE plaats_id = %(v)s",
                        {"n": naar_id, "p": naar["provincie"], "v": van_id})
            cur.execute("UPDATE kaart_plaats_alias SET plaats = %(np)s, provincie = %(pp)s WHERE provincie = %(vp)s AND plaats = %(vn)s",
                        {"np": naar["naam"], "pp": naar["provincie"], "vp": van["provincie"], "vn": van["naam"]})
            cur.execute("DELETE FROM kaart_plaatsen WHERE id = %(v)s", {"v": van_id})
            if van["provincie"] == naar["provincie"]:
                cur.execute(
                    "INSERT INTO kaart_plaats_alias (provincie, alias, plaats) VALUES (%(p)s, %(a)s, %(n)s) ON CONFLICT DO NOTHING",
                    {"p": naar["provincie"], "a": van["naam"], "n": naar["naam"]},
                )
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    clear_lijsten()


# ---------- Buurplaatsen ----------

def buren_tabel_aanwezig():
    """False zolang kaart_plaats_buren.sql nog niet is uitgevoerd."""
    try:
        return bool(_query("SELECT to_regclass('public.kaart_plaats_buren') AS t")[0]["t"])
    except Exception:
        return False


def buren_per_plaats(provincie=None):
    """{plaats_id: [buurnaam, ...]} (dichtstbijzijnde eerst), eventueel alleen voor de plaatsen van één provincie."""
    if not buren_tabel_aanwezig():
        return {}
    rows = _query(
        """
        SELECT b.plaats_id, bp.naam AS buur FROM kaart_plaats_buren b
        JOIN kaart_plaatsen p ON p.id = b.plaats_id JOIN kaart_plaatsen bp ON bp.id = b.buur_id
        WHERE (%(p)s::text IS NULL OR p.provincie = %(p)s) ORDER BY b.plaats_id, b.volgorde, lower(bp.naam)
        """,
        {"p": provincie},
    )
    out = {}
    for r in rows:
        out.setdefault(r["plaats_id"], []).append(r["buur"])
    return out


def plaatsen_export():
    """Rijen voor het exportbestand: Plaats, Buurplaatsen, Provincie, Kaarten (alle provincies)."""
    rows = _query(
        """
        SELECT p.id, p.provincie, p.naam, (SELECT count(*) FROM kaarten k WHERE k.plaats_id = p.id) AS kaarten
        FROM kaart_plaatsen p ORDER BY p.provincie, lower(p.naam)
        """
    )
    buren = buren_per_plaats()
    return [{"Plaats": r["naam"], "Buurplaatsen": "; ".join(buren.get(r["id"], [])), "Provincie": r["provincie"], "Kaarten": int(r["kaarten"])}
            for r in rows]


def buren_importeren(regels):
    """
    regels: [(plaats, buren_tekst, provincie of None)]. Buren gescheiden door ; , of | (dichtstbijzijnde eerst). De buren van elke plaats
    in de lijst worden vervangen door wat erin staat; plaatsen die niet in de lijst staan blijven ongemoeid.
    Geeft {'plaatsen': n, 'koppelingen': n, 'onbekend': [...], 'dubbelzinnig': [...]}; alles of niets (bij een fout verandert er niets).
    """
    import re
    if not buren_tabel_aanwezig():
        raise ValueError("De tabel voor buurplaatsen bestaat nog niet. Voer kaart_plaats_buren.sql uit in Supabase.")
    alle = _query("SELECT id, provincie, naam FROM kaart_plaatsen")
    alias = _query("SELECT a.alias, p.id, p.provincie, p.naam FROM kaart_plaats_alias a JOIN kaart_plaatsen p ON p.provincie = a.provincie AND p.naam = a.plaats")
    per_naam = {}
    for r in alle:
        per_naam.setdefault(r["naam"].strip().lower(), {})[r["id"]] = r
    for r in alias:
        per_naam.setdefault((r["alias"] or "").strip().lower(), {})[r["id"]] = r

    def zoek(naam, voorkeur_prov=None):
        kand = list(per_naam.get((naam or "").strip().lower(), {}).values())
        if voorkeur_prov:
            eigen = [k for k in kand if k["provincie"].lower() == voorkeur_prov.strip().lower()]
            if len(eigen) == 1:
                return eigen[0], None
        if len(kand) == 1:
            return kand[0], None
        return None, ("onbekend" if not kand else "dubbelzinnig")

    onbekend, dubbelzinnig, koppelingen, plaatsen, bijgewerkt = [], [], [], 0, set()
    for plaats, tekst, prov in regels:
        if not (plaats or "").strip():
            continue
        p, fout = zoek(plaats, prov)
        if not p:
            (onbekend if fout == "onbekend" else dubbelzinnig).append(plaats.strip())
            continue
        plaatsen += 1
        bijgewerkt.add(p["id"])
        gezien = set()
        for volgorde, naam in enumerate(x.strip() for x in re.split(r"[;|\n]+|,(?![^(]*\))", tekst or "") if x.strip()):
            m = re.match(r"^(.*?)\s*\(([^)]+)\)$", naam)   # 'Laren (Noord Holland)': buur uit een andere provincie
            if m:
                naam, prov_buur = m.group(1).strip(), m.group(2).strip()
            else:
                prov_buur = p["provincie"]
            b, fout = zoek(naam, prov_buur)
            if not b:
                (onbekend if fout == "onbekend" else dubbelzinnig).append(f"{naam} (buur van {p['naam']})")
                continue
            if b["id"] == p["id"] or b["id"] in gezien:
                continue
            gezien.add(b["id"])
            koppelingen.append((p["id"], b["id"], len(gezien)))
    conn = _connect()
    try:
        with conn.cursor() as cur:
            ids = sorted(bijgewerkt)
            if ids:
                cur.execute("DELETE FROM kaart_plaats_buren WHERE plaats_id = ANY(%(i)s)", {"i": ids})
            for a, b, v in koppelingen:
                cur.execute("INSERT INTO kaart_plaats_buren (plaats_id, buur_id, volgorde) VALUES (%(a)s, %(b)s, %(v)s) ON CONFLICT DO NOTHING",
                            {"a": a, "b": b, "v": v})
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"plaatsen": plaatsen, "koppelingen": len(koppelingen), "onbekend": onbekend, "dubbelzinnig": dubbelzinnig}


def voeg_provincie_toe(naam):
    naam = (naam or "").strip()
    if not naam:
        raise ValueError("Vul een naam in.")
    volgorde = _query("SELECT COALESCE(max(volgorde), 0) + 1 AS v FROM kaart_provincies")[0]["v"]
    _execute("INSERT INTO kaart_provincies (naam, volgorde) VALUES (%(n)s, %(v)s) ON CONFLICT (naam) DO NOTHING",
             {"n": naam, "v": volgorde})
    clear_lijsten()


# ---------- Thema's ----------

def voeg_thema_toe(naam):
    naam = (naam or "").strip()
    if not naam:
        raise ValueError("Vul een thema in.")
    _execute("INSERT INTO kaart_themas (naam) VALUES (%(n)s) ON CONFLICT (naam) DO NOTHING", {"n": naam})
    clear_lijsten()


# ---------- Uitgevers van ansichtkaarten ----------

def zoek_uitgevers(tekst, limiet=200):
    tekst = (tekst or "").strip()
    return _query(
        """
        SELECT u.id, u.naam, u.plaats, (SELECT count(*) FROM kaarten k WHERE k.uitgever_id = u.id) AS kaarten
        FROM kaart_uitgevers u
        WHERE %(t)s = '' OR u.naam ILIKE %(l)s OR u.plaats ILIKE %(l)s
        ORDER BY lower(u.naam), lower(u.plaats) LIMIT %(lim)s
        """,
        {"t": tekst, "l": f"%{tekst}%", "lim": limiet},
    )


def aantal_uitgevers():
    return _query("SELECT count(*) AS n FROM kaart_uitgevers")[0]["n"]


def voeg_uitgever_toe(naam, plaats=""):
    naam = (naam or "").strip()
    if not naam:
        raise ValueError("Vul een naam in.")
    n = _execute("INSERT INTO kaart_uitgevers (naam, plaats) VALUES (%(n)s, %(p)s) ON CONFLICT (naam, plaats) DO NOTHING",
                 {"n": naam, "p": (plaats or "").strip()})
    clear_lijsten()
    if not n:
        raise ValueError("Deze uitgever staat er al.")


def wijzig_uitgever(uitgever_id, naam, plaats):
    naam = (naam or "").strip()
    if not naam:
        raise ValueError("De naam mag niet leeg zijn.")
    try:
        _execute("UPDATE kaart_uitgevers SET naam = %(n)s, plaats = %(p)s WHERE id = %(i)s",
                 {"n": naam, "p": (plaats or "").strip(), "i": uitgever_id})
    except Exception as exc:
        if "unique" in str(exc).lower() or "duplicate" in str(exc).lower():
            raise ValueError(f"{uitgever_label(naam, plaats)} bestaat al.")
        raise
    clear_lijsten()


def verwijder_uitgever(uitgever_id):
    gebruikt = _query("SELECT count(*) AS n FROM kaarten WHERE uitgever_id = %(i)s", {"i": uitgever_id})[0]["n"]
    if gebruikt:
        raise ValueError(f"Er hangen nog {gebruikt} kaarten aan deze uitgever.")
    _execute("DELETE FROM kaart_uitgevers WHERE id = %(i)s", {"i": uitgever_id})
    clear_lijsten()


# ---------- Bulk: scans inlezen en daarna kaart voor kaart invullen ----------

def bestaande_nummers(nummers):
    """Welke van deze kaartnummers staan al in het systeem?"""
    nummers = list(nummers)
    if not nummers:
        return set()
    rows = _query("SELECT kaartnummer FROM kaarten WHERE kaartnummer = ANY(%(n)s)", {"n": nummers})
    return {r["kaartnummer"] for r in rows}


def maak_kaart_concept(kaartnummer, voorkant, achterkant, door):
    """
    Slaat een kaart op met alleen de twee scans; de rest (en vooral de prijs) komt later bij 'Invullen'.
    Een kaart zonder prijs telt als 'nog in te vullen'. Zwart/wit, beschreven, gelopen en voorraad 1 zijn de standaard.
    """
    n = _execute(
        """
        INSERT INTO kaarten (kaartnummer, kleur, amount, voorkant, achterkant, created_by)
        VALUES (%(n)s, 'Zwart/wit', 1, %(v)s, %(a)s, %(d)s)
        ON CONFLICT (kaartnummer) DO NOTHING
        """,
        {"n": kaartnummer, "v": voorkant, "a": achterkant, "d": door},
    )
    aantal_kaarten.clear()
    return bool(n)


def aantal_onvolledig():
    return _query("SELECT count(*) AS n FROM kaarten WHERE prijs IS NULL")[0]["n"]


def volgende_onvolledige(overslaan=()):
    """Het eerstvolgende kaartnummer zonder prijs (op volgorde), behalve de kaarten die je net hebt overgeslagen."""
    rows = _query(
        "SELECT kaartnummer FROM kaarten WHERE prijs IS NULL AND NOT (kaartnummer = ANY(%(s)s)) ORDER BY kaartnummer LIMIT 1",
        {"s": list(overslaan)},
    )
    return rows[0]["kaartnummer"] if rows else None


def kaarten_voor_vergelijking():
    """Alle kaarten zonder scans, met grootte en controlegetal van de scans: voor het vergelijken met een back-up (pagina Back-up bekijken)."""
    return _query(
        """
        SELECT kaartnummer, titel, provincie, plaats_id, periode, prijs, amount, locatie, opmerking,
               octet_length(voorkant) AS voorkant_scan_bytes, md5(voorkant) AS voorkant_scan_md5,
               octet_length(achterkant) AS achterkant_scan_bytes, md5(achterkant) AS achterkant_scan_md5
        FROM kaarten ORDER BY kaartnummer
        """
    )
