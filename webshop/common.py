"""
webshop/common.py — kleine hulpfuncties die generator, deploy en orderimport delen.

De webshop is een statische site (gemaakt door build.py) plus een paar PHP-scripts. Alles hier is bewust
zonder externe bibliotheken, zodat het ook in een kale GitHub Actions-run werkt.
"""
import os
import re

# ---------- Ansichtkaarten in de winkelwagen van severein.nl ----------
# Een kaart krijgt een getal als id, zodat hij door dezelfde winkelwagen, reservering en bestelling kan als een boek.
# Boeken hebben id's onder deze grens; kaart 260112_01 wordt 1_000_000_000 + 260112 * 1000 + 1.
CARD_ID_BASE = 1_000_000_000
# 260112_01 of 260112_001, en de oudere schrijfwijze zonder streepje: 25123001 (6 cijfers datum + 2 cijfers volgnummer).
# Nieuwe schrijfwijze met 4 cijfers jaar: 20260112_01 (zelfde id als 260112_01: het jaartal '20' valt weg).
_KAARTNUMMER = re.compile(r"^(?:20)?(\d{6})_(\d{2,3})$|^(\d{6})(\d{2})$")


def kaart_id(kaartnummer):
    """Numeriek id van een kaartnummer (YYMMDD_NN of YYMMDD_NNN), of None als het nummer niet in dat patroon past."""
    m = _KAARTNUMMER.match((kaartnummer or "").strip())
    if not m:
        return None
    if m.group(1):
        return CARD_ID_BASE + int(m.group(1)) * 1000 + int(m.group(2))
    return CARD_ID_BASE + int(m.group(3)) * 1000 + int(m.group(4))


def kaartnummer_uit_id(card_id):
    """Omgekeerde van kaart_id (in de vorm 260112_01; een kaart met het oudere nummer 25123001 staat in de bestelling met zijn eigen nummer); None als het geen kaart-id is."""
    n = int(card_id) - CARD_ID_BASE
    if n < 0:
        return None
    return f"{n // 1000:06d}_{n % 1000:02d}"


def is_kaart_id(book_id):
    return book_id is not None and int(book_id) >= CARD_ID_BASE


def kaarten_slug(tekst):
    """Adresdeel voor plaats, provincie, thema en periode op kaarten.severein.nl (ook gebruikt voor de link vanuit de boekenshop)."""
    import unicodedata
    t = unicodedata.normalize("NFKD", (tekst or "").replace("–", "-").replace("—", "-")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "-", t).strip("-") or "x"


def kaart_thumb_rel(kaartnummer, md5_voorkant):
    """Pad van de miniatuur van een kaart op kaarten.severein.nl (zie kaarten_site.py: de hash zit in de bestandsnaam)."""
    return f"i/{kaartnummer}-v-{md5_voorkant[:8]}-t.webp"


# ---------- Zoektekst normaliseren ----------
# Dezelfde tabel wordt door build.py als PHP-bestand (norm.php) meegeleverd, zodat de zoekterm in search.php
# precies zo wordt genormaliseerd als de zoektekst in de catalogus. Pas je hier iets aan: opnieuw bouwen.
NORM_MAP = {}
for _chars, _to in (
    ("àáâãäåāăą", "a"), ("çćč", "c"), ("ďđ", "d"), ("èéêëēėęě", "e"), ("ìíîïīį", "i"), ("łĺľ", "l"),
    ("ñńň", "n"), ("òóôõöøōő", "o"), ("ŕř", "r"), ("śšş", "s"), ("ťţ", "t"), ("ùúûüūůűų", "u"),
    ("ýÿ", "y"), ("źżž", "z"),
):
    for _c in _chars:
        NORM_MAP[_c] = _to
NORM_MAP.update({"œ": "oe", "æ": "ae", "ß": "ss", "ĳ": "ij"})
# Ook de hoofdletter-varianten, zodat PHP (zonder intl/mbstring) hetzelfde resultaat geeft als Python.
for _c, _to in list(NORM_MAP.items()):
    if _c.upper() != _c and len(_c.upper()) == 1:
        NORM_MAP[_c.upper()] = _to


def norm(text):
    """Kleine letters, zonder accenten, alleen a-z, 0-9 en enkele spaties. Identiek aan norm() in lib.php."""
    text = "".join(NORM_MAP.get(ch, ch) for ch in (text or ""))
    text = text.lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def slugify(text, max_len=60):
    slug = norm(text).replace(" ", "-")
    slug = slug[:max_len].rstrip("-")
    return slug or "boek"


def eur(cents, lang="nl"):
    """Bedrag per taal: nl € 9,45 · en € 9.45 · de/fr 9,45 € (vanaf 10.000: duizendtallen met punt/komma/spatie)."""
    cents = int(cents)
    euros, rest = divmod(abs(cents), 100)
    sign = "-" if cents < 0 else ""
    if lang == "en":
        e = f"{euros:,}" if euros >= 10000 else str(euros)
        return f"{sign}€ {e}.{rest:02d}"
    if lang in ("de", "fr"):
        e = (f"{euros:,}".replace(",", "\u202f" if lang == "fr" else ".")) if euros >= 10000 else str(euros)
        return f"{sign}{e},{rest:02d}\u00a0€"
    e = f"{euros:,}".replace(",", ".") if euros >= 10000 else str(euros)
    return f"{sign}€ {e},{rest:02d}"


def to_cents(value):
    if value is None:
        return None
    return int(round(float(value) * 100))


# ---------- Adres en telefoon per taal ----------

# In het geheim WEBSHOP_ADDRESS staat alleen het Nederlandse adres ("Sportlaan 10A28 - 2995 VN - Heerjansdam"); de buitenlandse
# pagina's krijgen er het land achter. Het telefoonnummer voor EN, DE en FR staat in internationale schrijfwijze
# (WEBSHOP_PHONE_INTL overschrijft dit; de Nederlandse pagina's gebruiken WEBSHOP_PHONE).
ADDRESS_COUNTRY = {"nl": "", "en": "the Netherlands", "de": "Niederlande", "fr": "Pays-Bas"}
PHONE_INTL_DEFAULT = "+31-(0)620539792"


def strip_country(address):
    """Haalt een landaanduiding aan het eind van het adres weg (' - NL', ', Nederland', ' - The Netherlands'), want die komt per taal erbij."""
    return re.sub(r"[\s,;-]+(NL|Nederland|The Netherlands|Netherlands|Niederlande|Pays-Bas)\.?\s*$", "", (address or "").strip(), flags=re.IGNORECASE)


def address_for(cfg, lang="nl"):
    """Het adres zoals het in `lang` getoond wordt: de Nederlandse tekst, met voor andere talen " - <land>" erachter."""
    address = (cfg.get("address") or "").strip()
    country = ADDRESS_COUNTRY.get(lang, "")
    return f"{address} - {country}" if address and country else address


def phone_for(cfg, lang="nl"):
    """Het telefoonnummer zoals het in `lang` getoond wordt (Nederlands: zoals ingesteld; andere talen: internationaal)."""
    if lang == "nl":
        return (cfg.get("phone") or "").strip()
    return (os.environ.get("WEBSHOP_PHONE_INTL") or PHONE_INTL_DEFAULT).strip()


# ---------- Instellingen uit de omgeving ----------

def _postcard_rates():
    """Verzendkosten voor ansichtkaarten in cent: (Nederland, buitenland). WEBSHOP_POSTCARD_SHIPPING="2.80/4.22" past ze aan."""
    raw = (os.environ.get("WEBSHOP_POSTCARD_SHIPPING") or "2.80/4.22").replace(",", ".")
    nl, _, abroad = raw.partition("/")
    try:
        return (int(round(float(nl) * 100)), int(round(float(abroad or nl) * 100)))
    except ValueError:
        return (280, 422)


def shop_config():
    """
    Instellingen van de webshop, uit omgevingsvariabelen (in GitHub Actions: secrets/variabelen).
    Niets hiervan is geheim behalve WEBSHOP_MOLLIE_API_KEY en WEBSHOP_DATA_KEY; die komen alleen in config.php op de server.
    """
    base = (os.environ.get("WEBSHOP_BASE_URL") or "https://severein.nl").rstrip("/")
    default_ship = int(os.environ.get("WEBSHOP_DEFAULT_SHIPPING_CENTS") or 395)

    def money(text):
        return int(round(float(text.strip().replace(",", ".").replace("€", "")) * 100))
    # Verzendtarieven per land: WEBSHOP_SHIPPING_RATES="NL=3.95/6.95,DE=7.50/12.00,FR=8.00/13.00,OTHER=10.00/16.00"
    # (klein/groot/zwaar; de derde, voor pakketten van 2 tot 5 kg, mag ontbreken: dan geldt het tarief van groot).
    # OTHER geldt voor elk ander land uit WEBSHOP_COUNTRIES.
    rates = {}
    for part in (os.environ.get("WEBSHOP_SHIPPING_RATES") or "").replace(";", ",").split(","):
        if "=" not in part:
            continue
        code, value = part.split("=", 1)
        code = code.strip().upper()
        code = "OTHER" if code in ("OTHER", "OVERIG", "*") else code
        try:
            small, _, rest = value.partition("/")
            large, _, heavy = rest.partition("/")
            rates[code] = (money(small), money(large or small), money(heavy or large or small))
        except ValueError:
            pass
    # Oude instelling WEBSHOP_COUNTRY_SURCHARGE (toeslag op het NL-tarief) blijft werken als er geen eigen tarief is.
    if "NL" not in rates:
        rates["NL"] = (default_ship, max(default_ship, 695), max(default_ship, 695))
    for part in (os.environ.get("WEBSHOP_COUNTRY_SURCHARGE") or "").replace(";", ",").split(","):
        if "=" in part:
            code, value = part.split("=", 1)
            code = code.strip().upper()
            try:
                add = money(value)
            except ValueError:
                continue
            if code not in rates:
                rates[code] = (rates["NL"][0] + add, rates["NL"][1] + add, rates["NL"][2] + add)
    countries = [c.strip().upper() for c in (os.environ.get("WEBSHOP_COUNTRIES") or "NL").split(",") if c.strip()]
    # Een land zonder eigen tarief en zonder OTHER doen we niet aan.
    skipped = [c for c in countries if c != "NL" and c not in rates and "OTHER" not in rates]
    countries = [c for c in countries if c == "NL" or c in rates or "OTHER" in rates]
    if "NL" not in countries:
        countries.insert(0, "NL")
    from .i18n import LANGS
    langs = [l.strip().lower() for l in (os.environ.get("WEBSHOP_LANGS") or "nl,en,de,fr").split(",") if l.strip().lower() in LANGS]
    if "nl" not in langs:
        langs.insert(0, "nl")
    return {
        "base_url": base,
        "name": os.environ.get("WEBSHOP_NAME") or "Severein",
        "tagline": os.environ.get("WEBSHOP_TAGLINE") or "Eindeloze variatie in buitengewone boeken: van de mooiste beelden tot de beste verhalen!",
        "year": __import__("datetime").date.today().year,
        "copyright_name": os.environ.get("WEBSHOP_COPYRIGHT_NAME") or "Severein Services",
        "tagline_custom": bool(os.environ.get("WEBSHOP_TAGLINE")),
        "contact_email": os.environ.get("WEBSHOP_CONTACT_EMAIL") or "",
        "default_shipping_cents": default_ship,
        # Een boek geldt als klein pakje als zijn eigen verzendprijs (uit de database) hierop of eronder zit, anders groot.
        "small_max_cents": int(os.environ.get("WEBSHOP_SMALL_MAX_CENTS") or 400),
        "postcard_shipping_cents": _postcard_rates(),
        "cards_base": (os.environ.get("KAARTEN_BASE_URL") or "https://kaarten.severein.nl").rstrip("/"),
        "shipping_rates": {c: list(v) for c, v in rates.items()},
        "extra_per_additional_book_cents": int(os.environ.get("WEBSHOP_EXTRA_PER_BOOK_CENTS") or 0),
        "free_shipping_from_cents": int(os.environ.get("WEBSHOP_FREE_SHIPPING_FROM_CENTS") or 0),
        "countries": countries or ["NL"],
        "countries_skipped": skipped,
        "langs": langs,
        "deepl_key": os.environ.get("WEBSHOP_DEEPL_KEY") or "",
        "deepl_max_chars": int(os.environ.get("WEBSHOP_DEEPL_MAX_CHARS") or 100000),
        # Harde grens over alle runs samen (alles wat ooit is vertaald, opgeteld); houd dit onder je DeepL-tegoed.
        "deepl_total_chars": int(os.environ.get("WEBSHOP_DEEPL_TOTAL_CHARS") or 900000),
        # Bijzonderheden (korte tekst per boek) worden standaard wel vertaald; de lange beschrijving alleen met WEBSHOP_TRANSLATE_BOOKS=ja.
        "translate_short": (os.environ.get("WEBSHOP_TRANSLATE_SHORT") or "ja").strip().lower() not in ("0", "nee", "no", "false", "uit"),
        "translate_books": (os.environ.get("WEBSHOP_TRANSLATE_BOOKS") or "").strip().lower() in ("1", "ja", "yes", "true", "aan"),
        # IndexNow: melding van gewijzigde pagina's aan Bing e.a. De sleutel is niet geheim (hij staat openbaar als <sleutel>.txt op de site).
        "indexnow": (os.environ.get("WEBSHOP_INDEXNOW") or "ja").strip().lower() not in ("0", "nee", "no", "false", "uit"),
        "indexnow_key": (os.environ.get("WEBSHOP_INDEXNOW_KEY") or "ac521e5d3a869fae5b03ae10cbdda04d").strip(),
        "data_key": os.environ.get("WEBSHOP_DATA_KEY") or "",
        "mollie_key": os.environ.get("WEBSHOP_MOLLIE_API_KEY") or "",
        "mollie_api_base": os.environ.get("WEBSHOP_MOLLIE_API_BASE") or "https://api.mollie.com/v2",
        "webhook_base": (os.environ.get("WEBSHOP_WEBHOOK_BASE") or base).rstrip("/"),
        "owner_name": os.environ.get("WEBSHOP_OWNER_NAME") or "",
        "address": strip_country(os.environ.get("WEBSHOP_ADDRESS") or ""),
        "kvk": os.environ.get("WEBSHOP_KVK") or "",
        "vat": os.environ.get("WEBSHOP_VAT") or "",
        "iban": os.environ.get("WEBSHOP_IBAN") or "",
        "smtp_host": (os.environ.get("WEBSHOP_SMTP_HOST") or "").strip(),
        "smtp_port": int(os.environ.get("WEBSHOP_SMTP_PORT") or 0) or 587,
        "smtp_user": (os.environ.get("WEBSHOP_SMTP_USER") or "").strip(),
        "smtp_pass": os.environ.get("WEBSHOP_SMTP_PASS") or "",
        "smtp_from": (os.environ.get("WEBSHOP_SMTP_FROM") or "").strip(),
        "phone": os.environ.get("WEBSHOP_PHONE") or "",
        "intime_key": (os.environ.get("WEBSHOP_INTIME_KEY") or "").strip(),
        "wwk_id": (os.environ.get("WEBWINKELKEUR_ID") or "").strip(),
        "wwk_code": (os.environ.get("WEBWINKELKEUR_CODE") or "").strip(),
        "wwk_delay": int((os.environ.get("WEBWINKELKEUR_DELAY") or "5").strip() or 5),
    }


# ---- kortingscodes
# Opslag: app_settings 'webshop_discount_codes' = JSON-lijst, bijv.
#   [{"code": "LENTE10", "type": "percent", "percent": 10, "active": true, "until": "2026-12-31"},
#    {"code": "GRATISPORTO", "type": "shipping", "active": true}]
# type "percent": percentage korting op de boekenprijs; type "shipping": geen verzendkosten. "until" (laatste dag) is optioneel.
DISCOUNT_SETTING = "webshop_discount_codes"


def normalize_code(code):
    """Hoofdletters, zonder spaties; alleen letters, cijfers en - _ . (max 30 tekens)."""
    return re.sub(r"[^A-Z0-9_.\-]", "", str(code or "").strip().upper())[:30]


def parse_discount_codes(raw):
    """JSON-tekst (of lijst) -> schone lijst met actieve codes: [{code, kind ('percent'|'shipping'), pct (int), until ('YYYY-MM-DD' of '')}]."""
    import json
    try:
        items = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or [])
    except ValueError:
        return []
    out, seen = [], set()
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not it.get("active", True):
            continue
        code = normalize_code(it.get("code"))
        kind = "shipping" if it.get("type") == "shipping" else "percent"
        try:
            pct = int(round(float(it.get("percent") or 0)))
        except (TypeError, ValueError):
            pct = 0
        until = str(it.get("until") or "")[:10]
        if not code or code in seen or (kind == "percent" and not 1 <= pct <= 100):
            continue
        seen.add(code)
        out.append({"code": code, "kind": kind, "pct": pct if kind == "percent" else 0, "until": until})
    return out


# ---- dagcode
# Elke dag is er één code van 4 tekens (zonder I, O, 1 en 0) die klanten in de bevestigingsmail krijgen: korting op hun volgende boeken,
# een maand geldig. De code wordt uit de datum afgeleid met een geheime sleutel (WEBSHOP_DATA_KEY), dus de server (lib.php), de bouw
# en het dashboard rekenen hem onafhankelijk van elkaar identiek uit — wijzig je één van de drie, wijzig dan alle drie.
# Opslag van de instelling: app_settings 'webshop_daily_code' = {"active": true, "percent": 15}.
DAILY_SETTING = "webshop_daily_code"
DAILY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"   # 32 tekens
DAILY_DEFAULT = {"active": True, "pct": 15}


def parse_daily_setting(raw):
    """JSON-tekst (of dict) -> {active: bool, pct: int}; zonder (geldige) instelling: aan, 15%."""
    import json
    try:
        data = json.loads(raw) if isinstance(raw, (str, bytes)) else (raw or {})
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    try:
        pct = int(round(float(data.get("percent", DAILY_DEFAULT["pct"]))))
    except (TypeError, ValueError):
        pct = DAILY_DEFAULT["pct"]
    return {"active": bool(data.get("active", True)), "pct": pct if 1 <= pct <= 100 else DAILY_DEFAULT["pct"]}


def daily_code(data_key, day):
    """De dagcode voor een datum (datetime.date)."""
    import hashlib
    import hmac
    key = hashlib.sha256(("daycode|" + data_key).encode()).digest()
    digest = hmac.new(key, ("day|" + day.isoformat()).encode(), hashlib.sha256).digest()
    return "".join(DAILY_ALPHABET[b & 31] for b in digest[:4])


def add_one_month(day):
    """Dezelfde dag een maand later (31 jan -> 28 of 29 feb)."""
    import calendar
    import datetime as dt
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def percent_off(price_cents, pct):
    """Korting op één prijs in hele centen (half omhoog); dezelfde formule staat in lib.php en c.js."""
    return (int(price_cents) * int(pct) + 50) // 100
