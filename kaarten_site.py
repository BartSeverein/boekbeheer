"""
kaarten_site.py — de etalage van kaarten.severein.nl bouwen uit de database en via SFTP in de eigen webroot zetten.

Gebruik:  python kaarten_site.py [ja] [overschrijven]
  zonder 'ja'  : proefrun, er wordt niets geüpload (de database wordt wel gelezen en de pagina's worden wel gebouwd)
  'overschrijven': mag een bestaand bestand op de server vervangen dat wij niet zelf hebben geplaatst

Wat er te koop staat: kaarten met titel, prijs, voorraad boven 0 en beide scans. Een kaart die verkocht of verwijderd is,
verdwijnt bij de volgende run (alleen bestanden die wij zelf hebben geplaatst worden verwijderd).

Bestellen: de bezoeker zet kaarten op zijn lijst; één knop gaat naar de winkelwagen op severein.nl (…/winkelwagen/?kaarten=…),
daar staan prijs en voorraad uit de catalogus van de boekenshop, en daar wordt afgerekend (samen met eventuele boeken).

Omgeving:
  SUPABASE_DB_URL        database (zoals de rest van de pipeline)
  KAARTEN_SFTP_ROOT      de map op de server, bijvoorbeeld /var/www/kaarten.severeinservices.nl (verplicht: zo schrijven we nooit
                         per ongeluk in de webroot van de boekenshop); inloggegevens zijn die van de boekenshop (WEBSHOP_SFTP_*)
  KAARTEN_INDEXEREN      'ja' = Google mag de shop indexeren (anders noindex en Disallow in robots.txt)
  KAARTEN_BASE_URL       standaard https://kaarten.severein.nl
"""
import hashlib
import html
import io
import json
import os
import re
import sys
import tempfile
import unicodedata
from collections import defaultdict
from pathlib import Path
from urllib.parse import quote

DETAIL_PX = 1100
THUMB_PX = 420
PER_PAGINA_INDEX = 48
BOEKENSHOP = "https://severein.nl"
KEUR_URL = "https://www.webwinkelkeur.nl/webshop/Severein_1226651"
ASSETS = Path(__file__).parent / "webshop" / "assets"   # dezelfde huisstijl, logo en keurmerk als de boekenshop

# Alleen wat de kaartenwinkel extra nodig heeft; de rest (kleuren, kop, footer, kaartjes) komt uit s.css van de boekenshop.
CSS_EXTRA = """
.melding{background:var(--card);border-left:4px solid var(--acc);padding:.8rem 1rem;margin:1rem 0;max-width:40rem}
.melding label{font-weight:600;display:block;margin-bottom:.4rem}
.melding .mrij{display:flex;gap:.5rem;flex-wrap:wrap}
.melding .mrij input{flex:1 1 14rem;width:auto}
.melding .klein{margin:.5rem 0 0}
.melding .vink{display:flex;gap:.5rem;align-items:center;font-weight:400;margin:.6rem 0 0}
.melding .vink input{width:auto;flex:none;margin:0}
.melding{margin-top:2rem}
.melding .hp{position:absolute;left:-9999px;height:0;overflow:hidden}
.kgrid{grid-template-columns:repeat(auto-fill,minmax(13rem,1fr))}
.kgrid .card .ph{aspect-ratio:3/2}
.kgrid .card .ph img{width:100%;height:100%;object-fit:contain}
.card .pr{justify-content:space-between}
.filters{display:flex;flex-wrap:wrap;gap:.5rem;margin:1rem 0}
.filters input,.filters select{width:auto;min-width:9rem;flex:1 1 11rem}
.intro{max-width:46rem}
.klein{font-size:.9rem;color:var(--mut)}
.detail{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:1.5rem}
.detail img{width:100%;height:auto;border:1px solid var(--line);border-radius:.4rem;background:var(--card);margin-bottom:1rem}
.detail table{border-collapse:collapse;width:100%;margin:.5rem 0 1rem}
.detail td:first-child{color:var(--mut);width:38%}
.tags a{display:inline-block;margin:.15rem .3rem .15rem 0;padding:.15rem .7rem;border:1px solid var(--line);border-radius:1rem;text-decoration:none;color:var(--fg);font-size:.9rem}
.tags a:hover{border-color:var(--acc);background:var(--card)}
.xsell{background:var(--card);border-left-color:var(--acc)}
.prijs{font-size:1.6rem;font-weight:700;margin:.3rem 0}
.qa.in{color:var(--acct);background:var(--card)}
#lijstbalk{position:sticky;bottom:0;background:var(--bg);border-top:3px solid var(--acc);padding:.6rem 1rem;display:none;z-index:5}
#lijstbalk .in{max-width:80rem;margin:0 auto;display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center;justify-content:space-between}
.btn.licht{background:var(--card);color:var(--acct)}
@media(max-width:760px){.detail{grid-template-columns:1fr}}
"""

JS = r"""
(function(){
var S="kaartenlijst";
function lees(){try{return JSON.parse(localStorage.getItem(S)||"[]")}catch(e){return[]}}
function bewaar(l){try{localStorage.setItem(S,JSON.stringify(l))}catch(e){}}
function eur(x){return "\u20ac "+Number(x).toFixed(2).replace(".",",")}
var cfg=window.KAARTEN||{};
function balk(){
  var l=lees(),b=document.getElementById("lijstbalk");
  document.querySelectorAll("[data-lijst]").forEach(function(btn){
    var erin=l.some(function(k){return k.n==btn.getAttribute("data-lijst")});
    btn.classList.toggle("in",erin);
    var tekst=erin?"In je winkelwagen (klik om te verwijderen)":"In winkelwagen";
    btn.setAttribute("title",tekst);btn.setAttribute("aria-label",tekst);
    var sp=btn.querySelector("span");if(sp)sp.textContent=tekst;
  });
  var link=document.getElementById("cartlink"),n=document.getElementById("cartn");
  var nummers=l.map(function(k){return encodeURIComponent(k.n)}).join(",");
  if(link)link.href=cfg.winkelwagen+(l.length?"?kaarten="+nummers:"");
  if(n)n.textContent=l.length?"("+l.length+")":"";
  if(!b)return;
  if(!l.length){b.style.display="none";return}
  var som=0;l.forEach(function(k){som+=k.p});
  b.style.display="block";
  b.querySelector(".aantal").textContent=l.length+(l.length==1?" kaart":" kaarten")+" in je winkelwagen, samen "+eur(som)+" (excl. verzendkosten)";
  b.querySelector("a.bestel").href=cfg.winkelwagen+"?kaarten="+nummers;
}
document.addEventListener("click",function(e){
  var btn=e.target.closest("[data-lijst]");
  if(btn){
    var n=btn.getAttribute("data-lijst"),l=lees(),i=l.findIndex(function(k){return k.n==n});
    if(i>=0)l.splice(i,1);else l.push({n:n,t:btn.getAttribute("data-titel"),p:parseFloat(btn.getAttribute("data-prijs"))});
    bewaar(l);balk();return;
  }
  if(e.target.closest("#leeg")){bewaar([]);balk();return}
  // Naar de winkelwagen van severein.nl: de kaarten gaan mee (staan dan in die winkelwagen) en de lijst hier wordt leeggemaakt,
  // anders blijven ze hier staan en komen ze bij de volgende keer terug, ook als je ze daar hebt verwijderd of de kaart is verkocht.
  var naar=e.target.closest("#cartlink, a.bestel");
  if(naar&&lees().length){setTimeout(function(){bewaar([]);balk()},0)}
});
window.addEventListener("pageshow",balk);   // ook bij 'terug' naar deze pagina
balk();

// Zoeken op mobiel: de knop met het vergrootglas opent het zoekveld als venster
var sb=document.getElementById("sbtn"),sf=document.getElementById("sform");
if(sb&&sf){
  var zet=function(open){document.body.classList.toggle("so",open);sb.setAttribute("aria-expanded",open?"true":"false");if(open){var i=sf.querySelector("input");if(i)i.focus()}};
  sb.addEventListener("click",function(e){e.preventDefault();zet(!document.body.classList.contains("so"))});
  var sc=sf.querySelector(".sclose");if(sc)sc.addEventListener("click",function(){zet(false)});
  document.addEventListener("keydown",function(e){if(e.key==="Escape"&&document.body.classList.contains("so"))zet(false)});
  document.addEventListener("click",function(e){if(document.body.classList.contains("so")&&!sf.contains(e.target)&&!sb.contains(e.target))zet(false)});
}

// Filteren op de beginpagina
var data=window.KAARTEN_DATA;if(!data)return;
var raster=document.getElementById("raster"),meer=document.getElementById("meer"),teller=document.getElementById("teller");
var vel={z:document.getElementById("f-zoek"),p:document.getElementById("f-prov"),t:document.getElementById("f-thema"),d:document.getElementById("f-periode")};
var perPagina=%(pp)d,zichtbaar=perPagina,gefilterd=data;
try{var q=new URLSearchParams(location.search).get("q");if(q)vel.z.value=q}catch(e){}
function norm(s){return (s||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"")}
function toon(){
  raster.innerHTML="";
  gefilterd.slice(0,zichtbaar).forEach(function(k){
    var li=document.createElement("li");li.className="card";
    li.innerHTML='<a href="/kaart/'+k.n+'/"><div class="ph"><img loading="lazy" src="'+k.i+'" alt="'+k.a+'"></div><h3>'+k.t+'</h3><p>'+k.m+'</p></a>'
      +'<p class="pr">'+eur(k.p)+' <button type="button" class="qa" data-lijst="'+k.n+'" data-titel="'+k.a+'" data-prijs="'+k.p.toFixed(2)+'">'+(cfg.icoon||"")+'</button></p>';
    raster.appendChild(li);
  });
  teller.textContent=gefilterd.length+(gefilterd.length==1?" kaart":" kaarten")+", laatst toegevoegd eerst";
  meer.style.display=gefilterd.length>zichtbaar?"inline-flex":"none";
  balk();
}
function filter(){
  var z=norm(vel.z.value).trim().split(/\s+/).filter(Boolean),p=vel.p.value,t=vel.t.value,d=vel.d.value;
  gefilterd=data.filter(function(k){
    if(p&&k.v!==p)return false;
    if(t&&k.h.indexOf(t)<0)return false;
    if(d&&k.d!==d)return false;
    var s=norm(k.z);return z.every(function(w){return s.indexOf(w)>=0});
  });
  zichtbaar=perPagina;toon();
}
Object.keys(vel).forEach(function(k){vel[k].addEventListener("input",filter)});
meer.addEventListener("click",function(){zichtbaar+=perPagina;toon()});
filter();
})();
""" % {"pp": PER_PAGINA_INDEX}


def maak_css():
    return (ASSETS / "s.css").read_text(encoding="utf-8") + CSS_EXTRA


# ---------- hulpfuncties ----------

# Provincies met twee woorden staan in de database zoals KVR ze schrijft (zonder streepje), zodat een latere koppeling klopt.
# Op de site tonen we de juiste spelling; adressen (slug) en filterwaarden blijven gebaseerd op de naam in de database.
_PROV_TOON = {"noord holland": "Noord-Holland", "zuid holland": "Zuid-Holland", "noord brabant": "Noord-Brabant"}


def prov_tekst(naam):
    if not naam:
        return naam
    return _PROV_TOON.get(naam.strip().lower().replace("-", " "), naam)


def esc(x):
    return html.escape(str(x if x is not None else ""), quote=True)


def slug(tekst):
    """Zelfde functie als de boekenshop gebruikt voor de link naar een plaats (webshop/common.py)."""
    from webshop.common import kaarten_slug
    return kaarten_slug(tekst)


def euro(x):
    return "€ " + f"{float(x):.2f}".replace(".", ",")


def json_in_script(obj):
    """JSON veilig in een <script>-blok (zonder dat een titel het blok kan afsluiten)."""
    return json.dumps(obj, ensure_ascii=False).replace("</", "<\\/")


# ---------- gegevens ----------

def lees_kaarten(conn):
    # Het controlegetal van de scans staat opgeslagen bij de kaart (kaarten_hash.sql); zonder die kolommen rekent de database het uit.
    for hv, ha in (("COALESCE(k.voorkant_md5, md5(k.voorkant))", "COALESCE(k.achterkant_md5, md5(k.achterkant))"),
                   ("md5(k.voorkant)", "md5(k.achterkant)")):
        try:
            return _lees_kaarten(conn, hv, ha)
        except Exception as exc:
            conn.rollback()
            if "md5" not in str(exc):
                raise
    raise RuntimeError("kaarten lezen mislukt")


def _lees_kaarten(conn, hv, ha):
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT k.kaartnummer, btrim(k.titel) AS titel, k.provincie, pl.naam AS plaats, k.periode, k.jaar_uitgave,
                   k.beschreven, k.gelopen, k.stempeldoordruk, k.kleur, k.prijs, k.amount, k.opmerking, k.created_at,
                   (SELECT CASE WHEN COALESCE(u.plaats, '') <> '' THEN u.naam || '; ' || u.plaats ELSE u.naam END
                    FROM kaart_uitgevers u WHERE u.id = k.uitgever_id) AS uitgever,
                   COALESCE((SELECT array_agg(t.thema ORDER BY t.is_hoofd DESC, t.thema) FROM kaart_thema_koppeling t
                             WHERE t.kaartnummer = k.kaartnummer), ARRAY[]::text[]) AS themas,
                   __HV__ AS hv, __HA__ AS ha
            FROM kaarten k
            LEFT JOIN kaart_plaatsen pl ON pl.id = k.plaats_id
            WHERE COALESCE(btrim(k.titel), '') <> '' AND k.prijs IS NOT NULL AND COALESCE(k.amount, 0) > 0
              AND k.voorkant IS NOT NULL AND k.achterkant IS NOT NULL
            ORDER BY k.created_at DESC, k.kaartnummer DESC
            """.replace("__HV__", hv).replace("__HA__", ha)
        )
        kaarten = [dict(r) for r in cur.fetchall()]
        cur.execute("SELECT naam FROM kaart_perioden ORDER BY volgorde, naam")
        perioden = [r["naam"] for r in cur.fetchall()]
        cur.execute("SELECT naam FROM kaart_provincies ORDER BY volgorde, naam")
        provincies = [r["naam"] for r in cur.fetchall()]
    # De winkelwagen van severein.nl heeft een numeriek id per kaart nodig (webshop/common.py): een kaartnummer dat niet in het
    # patroon 260112_01 past, kan niet besteld worden en blijft dus buiten de etalage.
    from webshop.common import kaart_id, kaart_thumb_rel
    overgeslagen = [k["kaartnummer"] for k in kaarten if kaart_id(k["kaartnummer"]) is None]
    if overgeslagen:
        print("Overgeslagen (kaartnummer past niet in het patroon 260112_01 of 20260112_01): " + ", ".join(overgeslagen))
    kaarten = [k for k in kaarten if kaart_id(k["kaartnummer"]) is not None]
    gezien = {}
    for k in kaarten:   # 260112_01 en 20260112_01 geven hetzelfde id: de tweede overslaan zodat ze elkaar niet overschrijven
        i = kaart_id(k["kaartnummer"])
        if i in gezien:
            print(f"Let op: {k['kaartnummer']} heeft hetzelfde id als {gezien[i]}, overgeslagen.")
        gezien.setdefault(i, k["kaartnummer"])
    kaarten = [k for k in kaarten if gezien[kaart_id(k["kaartnummer"])] == k["kaartnummer"]]
    for k in kaarten:
        k["themas"] = list(k["themas"] or [])
        k["prijs"] = float(k["prijs"])
        k["img_v"] = f"i/{k['kaartnummer']}-v-{k['hv'][:8]}.webp"
        k["img_vt"] = kaart_thumb_rel(k["kaartnummer"], k["hv"])   # zelfde naam als in de catalogus van de boekenshop
        k["img_a"] = f"i/{k['kaartnummer']}-a-{k['ha'][:8]}.webp"
    return kaarten, perioden, provincies


def opruimen_nulvoorraad(conn, uitvoeren, dagen=21, log=print):
    """
    Kaarten die al ruim `dagen` dagen voorraad 0 hebben (bestelproces en eventueel retour zijn dan voorbij) worden
    helemaal verwijderd, met scans en thema's. Dat is definitief. Zonder kolom nul_sinds (zie kaarten_opruimen.sql)
    gebeurt er niets. Kaarten zonder titel (nog in de wachtrij) worden nooit aangeraakt.
    """
    try:
        with conn.cursor() as cur:
            cur.execute(
                """SELECT kaartnummer, btrim(titel) FROM kaarten
                   WHERE COALESCE(amount, 0) = 0 AND nul_sinds IS NOT NULL
                     AND nul_sinds < now() - make_interval(days => %(d)s)
                     AND COALESCE(btrim(titel), '') <> ''
                   ORDER BY kaartnummer""", {"d": dagen})
            rijen = cur.fetchall()
    except Exception as error:
        conn.rollback()
        log(f"Opruimen overgeslagen ({type(error).__name__}): draai eerst kaarten_opruimen.sql.")
        return 0
    if not rijen:
        log(f"Opruimen: geen kaarten met voorraad 0 sinds meer dan {dagen} dagen.")
        return 0
    nummers = [r[0] for r in rijen]
    for nr, titel in rijen:
        log(f"{'Verwijderd' if uitvoeren else 'Zou verwijderen'}: kaart {nr} ({titel})")
    if uitvoeren:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM kaart_thema_koppeling WHERE kaartnummer = ANY(%(n)s)", {"n": nummers})
            cur.execute("DELETE FROM kaarten WHERE kaartnummer = ANY(%(n)s)", {"n": nummers})
        conn.commit()
    return len(nummers)


def boeken_per_plaats(conn):
    """Aantal boeken in de boekenshop per plaats (categorie 3, kommagescheiden), genormaliseerd: {'alkmaar': 3}. Leeg bij een fout."""
    from webshop.common import norm
    tel = {}
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT category3 FROM books
                WHERE COALESCE(amount, 0) > 0 AND COALESCE(pending_create, FALSE) = FALSE AND COALESCE(queued, FALSE) = FALSE
                  AND price IS NOT NULL AND price > 0 AND COALESCE(title, '') <> '' AND COALESCE(btrim(category3), '') <> ''
                """
            )
            for r in cur.fetchall():
                for naam in {norm(x) for x in (r["category3"] or "").split(",")}:
                    if naam:
                        tel[naam] = tel.get(naam, 0) + 1
    except Exception as exc:
        conn.rollback()
        print(f"Boeken per plaats overgeslagen: {exc}")
    return tel


def buren_per_plaatsnaam(conn):
    """{plaatsnaam: [buurnaam, ...]} uit kaart_plaats_buren (dichtstbijzijnde eerst); leeg als de tabel nog niet bestaat."""
    uit = {}
    try:
        with conn.cursor() as cur:
            cur.execute("""SELECT p.naam AS plaats, bp.naam AS buur FROM kaart_plaats_buren b
                           JOIN kaart_plaatsen p ON p.id = b.plaats_id JOIN kaart_plaatsen bp ON bp.id = b.buur_id
                           ORDER BY p.naam, b.volgorde""")
            for r in cur.fetchall():
                uit.setdefault(r["plaats"], []).append(r["buur"])
    except Exception as exc:
        conn.rollback()
        print(f"Buurplaatsen overgeslagen: {exc}")
    return uit


def _norm_prov(t):
    t = unicodedata.normalize("NFKD", (t or "").lower()).encode("ascii", "ignore").decode().replace("-", " ").strip()
    return "friesland" if t == "fryslan" else t


# Plaatsnamen in de lijst van KVR die anders gespeld zijn dan bij PDOK (Kadaster). De namen in de database blijven zoals KVR ze schrijft; alleen de
# opzoeking van de ligging gebruikt de PDOK-spelling. Sleutel: naam in kleine letters.
PDOK_ZOEKNAAM = {
    "grouw": "Grou",
    "terhorne": "Terherne",
    "monnikendam": "Monnickendam",
    "zuidscharwoude": "Zuid-Scharwoude",
    "oud valkeveen": "Naarden",   # wijk van Naarden, geen eigen woonplaats
    # Dorpen die PDOK niet teruggeeft: de ligging van een plaats vlakbij is voor de buurplaatsen (binnen 25 km) nauwkeurig genoeg
    "kollumerzwaag": "Kollum",
    "metslawier": "Dokkum",
    "oosternijkerk": "Dokkum",
}


def _pdok_docs(params):
    from urllib.parse import urlencode
    from urllib.request import Request, urlopen
    req = Request("https://api.pdok.nl/bzk/locatieserver/search/v3_1/free?" + urlencode(params, doseq=True), headers={"User-Agent": "severein-kaarten/1.0"})
    with urlopen(req, timeout=20) as r:
        return json.loads(r.read().decode("utf-8")).get("response", {}).get("docs", [])


def _punt_uit_doc(d):
    lon, lat = d["centroide_ll"].replace("POINT(", "").replace(")", "").split()
    return float(lat), float(lon)


def _punt_op_land(doc, centrum):
    """
    Het middelpunt van een woonplaats bij PDOK is het midden van het hele gebied, en bij kustplaatsen zit daar water in (Harlingen en Enkhuizen
    lagen zo in het IJsselmeer, Texel in de Waddenzee). Daarom: het midden (mediaan) van de straten van die plaats. Lukt dat niet,
    of ligt het ver van het middelpunt, dan blijft het middelpunt.
    """
    try:
        naam = doc.get("woonplaatsnaam") or doc.get("weergavenaam") or ""
        params = {"q": "*:*", "rows": 100, "fl": "centroide_ll", "fq": [f'type:weg', f'woonplaatsnaam:"{naam}"']}
        if doc.get("provincienaam"):
            params["fq"].append(f'provincienaam:"{doc["provincienaam"]}"')
        if not naam:
            return centrum
        punten = []
        for d in _pdok_docs(params):
            if d.get("centroide_ll"):
                punten.append(_punt_uit_doc(d))
        if len(punten) < 3:
            return centrum
        lats, lons = sorted(p[0] for p in punten), sorted(p[1] for p in punten)
        mid = (lats[len(lats) // 2], lons[len(lons) // 2])
        return mid if _afstand_km(centrum, mid) <= 15 else centrum
    except Exception:
        return centrum


def geocodeer_plaats(naam, provincie):
    """(lat, lon) van een plaats volgens PDOK Locatieserver (Kadaster), of None. Een plaats in 'Waddeneilanden' mag in elke provincie liggen."""
    want = _norm_prov(provincie)
    naam = PDOK_ZOEKNAAM.get((naam or "").strip().lower(), naam)
    for fq, soorten, q in (("type:woonplaats", {"woonplaats"}, naam), (None, {"woonplaats", "gemeente", "buurt", "wijk"}, naam),
                           (None, {"woonplaats", "gemeente", "buurt", "wijk"}, f"{naam} {provincie}")):
        params = {"q": q, "rows": 10, "fl": "type,provincienaam,centroide_ll,woonplaatsnaam,weergavenaam"}
        if fq:
            params["fq"] = fq
        try:
            docs = _pdok_docs(params)
        except Exception:
            return "fout"   # storing is iets anders dan 'niet gevonden': dan niets vastleggen, de volgende run probeert het opnieuw
        for d in docs:
            if d.get("type") not in soorten or not d.get("centroide_ll"):
                continue
            if want != "waddeneilanden" and _norm_prov(d.get("provincienaam")) != want:
                continue
            try:
                punt = _punt_uit_doc(d)
            except ValueError:
                continue
            if d.get("type") == "woonplaats":
                punt = _punt_op_land({**d, "woonplaatsnaam": d.get("woonplaatsnaam") or d.get("weergavenaam")}, punt)
            return punt
    return None


# Plaatsen die hemelsbreed dichtbij liggen maar tussen wie water zit, zijn geen buren. Paren (kleine letters), hier zelf aan toe te voegen.
NOOIT_BUREN = {frozenset(p) for p in [
    ("stavoren", "andijk"), ("stavoren", "bovenkarspel"), ("stavoren", "grootebroek"), ("stavoren", "enkhuizen"), ("stavoren", "den oever"),
    ("stavoren", "medemblik"), ("den oever", "andijk"),
]}
# Eilandplaatsen: automatisch ook alles met provincie 'Waddeneilanden'. Een eiland is nooit buur van de vaste wal, en eilanden onderling
# alleen binnen EILAND_MAX_KM (dus wel twee plaatsen op hetzelfde eiland, niet Ameland en Terschelling).
EILAND_PLAATSEN = {"texel", "den burg", "de koog", "de cocksdorp", "oudeschild", "oosterend", "den hoorn", "de waal", "ameland", "hollum",
                   "ballum", "terschelling", "west-terschelling", "midsland", "formerum", "vlieland", "oost-vlieland", "schiermonnikoog"}
EILAND_MAX_KM = 12


def _is_eiland(naam, prov):
    return _norm_prov(prov) == "waddeneilanden" or (naam or "").strip().lower() in EILAND_PLAATSEN


def _afstand_km(a, b):
    import math
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 12742 * math.asin(math.sqrt(h))


def bereken_buren(conn, kaarten, geocoder=geocodeer_plaats, max_zoek=600, log=print):
    """
    {plaatsnaam: [buurnaam, ...]} (dichtstbijzijnde eerst): per plaats met kaarten de 10 dichtstbijzijnde andere plaatsen met kaarten binnen
    25 km. Handmatig ingevulde buren (Kaartplaatsbeheer, tabel kaart_plaats_buren) gaan voor. De ligging van een nieuwe plaats wordt
    eenmalig bij PDOK opgezocht en in kaart_plaatsen bewaard. Bij een fout (kolommen ontbreken, PDOK onbereikbaar) blijft het bij wat er is.
    """
    uit = {}
    try:
        namen = sorted({(k["plaats"], k["provincie"]) for k in kaarten if k["plaats"]})
        with conn.cursor() as cur:
            cur.execute("SELECT id, provincie, naam, lat, lon FROM kaart_plaatsen")
            alle = {(r["provincie"], r["naam"]): r for r in cur.fetchall()}
            gezocht = nieuw = fouten = 0
            for naam, prov in namen:
                r = alle.get((prov, naam))
                if not r or r["lat"] is not None or gezocht >= max_zoek:
                    continue
                gezocht += 1
                punt = geocoder(naam, prov)
                if punt == "fout":
                    gezocht -= 1
                    fouten += 1
                    continue
                lat, lon = punt if punt else (0.0, 0.0)
                cur.execute("UPDATE kaart_plaatsen SET lat = %s, lon = %s WHERE id = %s", (lat, lon, r["id"]))
                r["lat"], r["lon"] = lat, lon
                nieuw += bool(punt)
                __import__("time").sleep(0.05)
            conn.commit()
            if gezocht or fouten:
                log(f"Ligging van plaatsen opgezocht bij PDOK: {nieuw} gevonden, {gezocht - nieuw} niet gevonden"
                    + (f", {fouten} niet bereikbaar (volgende run opnieuw)." if fouten else "."))
        punten, eiland = {}, set()
        for naam, prov in namen:
            r = alle.get((prov, naam))
            if r and r["lat"] is not None and not (r["lat"] == 0 and r["lon"] == 0):
                punten.setdefault(naam, (r["lat"], r["lon"]))
                if _is_eiland(naam, prov):
                    eiland.add(naam)
        if eiland:
            log("Eilandplaatsen (alleen buren op hetzelfde eiland): " + ", ".join(sorted(eiland)) + ".")
        for naam, p in punten.items():
            def toegestaan(n, d):
                if frozenset((naam.lower(), n.lower())) in NOOIT_BUREN:
                    return False
                if (naam in eiland) != (n in eiland):
                    return False
                return d <= EILAND_MAX_KM if naam in eiland else True
            dichtbij = sorted((_afstand_km(p, q), n) for n, q in punten.items() if n != naam)
            gekozen = [(d, n) for d, n in dichtbij if 0.05 < d <= 25 and toegestaan(n, d)][:10]
            uit[naam] = [n for d, n in gekozen]
            if os.environ.get("KAARTEN_BUREN_LOG"):   # controle op vreemde buren (verkeerde ligging of water ertussen): alleen op verzoek in het log
                ver = [f"{n} {d:.0f} km" for d, n in gekozen if d > 15]
                if ver:
                    log(f"Buren van {naam} op meer dan 15 km hemelsbreed: {', '.join(ver)} (eigen ligging {p[0]:.3f}, {p[1]:.3f}).")
    except Exception as exc:
        conn.rollback()
        log(f"Buren uit ligging overgeslagen: {exc}")
    for naam, lijst in buren_per_plaatsnaam(conn).items():   # handmatig gaat voor
        uit[naam] = lijst
    return uit


def kruisverkoop(plaats, cfg):
    """Verwijzing naar boeken over dezelfde plaats in de boekenshop (alleen als die er zijn)."""
    if not plaats:
        return ""
    from webshop.common import norm
    n = (cfg.get("boeken_plaats") or {}).get(norm(plaats), 0)
    if n < 1:
        return ""
    url = f"{BOEKENSHOP}/zoeken/?plaats={quote(plaats)}"
    if n == 1:
        tekst = (f"Misschien ben je ook geïnteresseerd in een boek over {esc(plaats)}. "
                 f'Klik <a href="{esc(url)}">hier</a> om hem te bekijken in de boekenafdeling van mijn webshop!')
    else:
        tekst = (f"Misschien ben je ook geïnteresseerd in boeken over {esc(plaats)}. "
                 f'Klik <a href="{esc(url)}">hier</a> om ze alle {n} te bekijken in de boekenafdeling van mijn webshop!')
    return f'<div class="xsell"><p>{tekst}</p></div>'


def maak_afbeeldingen(conn, kaarten, dist, aanwezig, log=print):
    """Zet alleen de afbeeldingen die nog niet op de server staan (de hash zit in de bestandsnaam) in dist; geeft de al aanwezige terug."""
    from PIL import Image, ImageOps

    def webp(data, px, pad):
        img = ImageOps.exif_transpose(Image.open(io.BytesIO(bytes(data)))).convert("RGB")
        img.thumbnail((px, px))
        pad.parent.mkdir(parents=True, exist_ok=True)
        img.save(pad, "WEBP", quality=82, method=4)

    behouden, nieuw = [], 0
    with conn.cursor() as cur:
        for k in kaarten:
            nodig = [k["img_v"], k["img_vt"], k["img_a"]]
            if all(r in aanwezig for r in nodig):
                behouden += nodig
                continue
            cur.execute("SELECT voorkant, achterkant FROM kaarten WHERE kaartnummer = %s", (k["kaartnummer"],))
            rij = cur.fetchone()
            webp(rij["voorkant"], DETAIL_PX, dist / k["img_v"])
            webp(rij["voorkant"], THUMB_PX, dist / k["img_vt"])
            webp(rij["achterkant"], DETAIL_PX, dist / k["img_a"])
            nieuw += 1
    log(f"Afbeeldingen: {nieuw} kaarten nieuw omgezet, {len(behouden) // 3} stonden er al.")
    return behouden


# ---------- pagina's ----------

def _aantal_kaarten(n):
    return "1 oude ansichtkaart" if n == 1 else f"{n} oude ansichtkaarten"


def pagina(titel, beschrijving, pad, body, cfg, extra_head="", extra_script="", noindex=False):
    from webshop import i18n
    from webshop.icons import icon
    robots = "" if (cfg["indexeren"] and not noindex) else '<meta name="robots" content="noindex">\n'
    if pad == "/" and cfg.get("bing_verificatie"):   # Bing Webmaster Tools: verificatie met een meta-tag op de beginpagina
        extra_head += f'<meta name="msvalidate.01" content="{esc(cfg["bing_verificatie"])}">\n'
    canoniek = cfg["base"] + pad
    instelling = json_in_script({"winkelwagen": BOEKENSHOP + "/winkelwagen/", "icoon": icon("cart_arrow_down")})
    logo = cfg.get("logo")
    merk = (f'<img src="/{logo[0]}" width="{logo[1]}" height="{logo[2]}" alt="{esc(cfg["naam"])}">' if logo else esc(cfg["naam"]))
    keur = ""
    if cfg.get("keur"):
        kf, ki = cfg["keur"]["full"], cfg["keur"]["icon"]
        keur = (f'<a class="keur" href="{KEUR_URL}" target="_blank" rel="noopener" title="WebwinkelKeur" aria-label="WebwinkelKeur">'
                f'<img class="kf" src="/{kf[0]}" width="{kf[1]}" height="{kf[2]}" alt="WebwinkelKeur">'
                f'<img class="ki" src="/{ki[0]}" width="{ki[1]}" height="{ki[2]}" alt=""></a>')
    promo = f'<div class="promo">{esc(cfg["promo"])}</div>' if cfg.get("promo") else ""
    t = lambda sleutel: esc(i18n.t(sleutel, "nl"))
    tabs = (f'<nav class="shops" aria-label="{t("p_tabs")}"><a href="{BOEKENSHOP}/">{t("p_tab_books")}</a>'
            f'<a href="/" aria-current="page">{t("p_tab_cards")}</a></nav>')
    kop = (f'<body>{promo}{tabs}<header><a class="brand" href="/">{merk}</a>'
           f'<a href="/" id="sbtn" class="sbtn" aria-label="{t("p_search")}" aria-controls="sform" aria-expanded="false">{icon("search")}</a>'
           f'<form id="sform" action="/" method="get" role="search">'
           f'<input type="search" name="q" placeholder="{t("p_search_ph_cards")}" aria-label="{t("p_search")}" minlength="2" required>'
           f'<button type="submit" aria-label="{t("p_search_btn")}" title="{t("p_search_btn")}">{icon("search")}</button>'
           f'<button type="button" class="sclose ghost" aria-label="{t("p_close")}">{icon("close")}</button></form>'
           f'<a href="{BOEKENSHOP}/winkelwagen/" id="cartlink" class="il" rel="nofollow">{icon("cart")}<span id="cartlabel">{t("p_cart")}</span><span id="cartn" class="cn"></span></a>{keur}</header><main>')
    wwk_widget, scripts_wwk = "", ""
    if cfg.get("wwk_id"):
        wwk_widget = ('<span class="wwk-w wwk-d"><valued-widget layout="rating" size="small" align="right" star-color="green" theme="dark"></valued-widget></span>'
                      '<span class="wwk-w wwk-m"><valued-widget layout="rating" size="small" align="left" star-color="green" theme="dark"></valued-widget></span>')
        scripts_wwk = ('<script>_webwinkelkeur_sidebar=false;_webwinkelkeur_tooltip=false;_webwinkelkeur_mobile="none";</script>'
                       '<script>(function(n,r){var e=document.createElement("script");e.async=!0,e.src=n+"/sidebar.js?id="+r+"&c="+c(10,r);'
                       'var t=document.getElementsByTagName("script")[0];t.parentNode.insertBefore(e,t);'
                       'function c(s,i){var o=Date.now(),a=s*6e4,_=(Math.sin(i)||0)*a;return Math.floor((o+_)/a)}})'
                       f'("https://dashboard.webwinkelkeur.nl",{int(cfg["wwk_id"])});</script>')
    voet = (f'</main><footer><a href="{BOEKENSHOP}/voorwaarden/" class="il">{icon("info")}{t("p_terms")}</a>'
            f'<a href="{BOEKENSHOP}/klachten/" class="il">{icon("gauge_low")}{t("p_complaints")}</a>'
            f'<a href="{BOEKENSHOP}/privacy/" class="il">{icon("privacy")}{t("p_privacy")}</a>'
            f'<a href="{BOEKENSHOP}/contact/" class="il">{icon("account_details")}{t("p_contact")}</a>'
            f'<span class="il">{icon("copyright")}2001-{cfg["jaar"]}, {esc(cfg["copyright"])}</span>{wwk_widget}</footer>')
    return f"""<!doctype html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="light">
{robots}<title>{esc(titel)}</title>
<meta name="description" content="{esc(beschrijving)}">
<link rel="canonical" href="{esc(canoniek)}">
<link rel="icon" href="/favicon.ico" sizes="48x48">
<link rel="icon" href="/icon-192.png" type="image/png" sizes="192x192">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="stylesheet" href="/{cfg['css']}">
{extra_head}</head>
{kop}
{body}
{voet}
<div id="lijstbalk"><div class="in"><span class="aantal"></span>
<span><button class="btn licht" id="leeg" type="button">Leegmaken</button> <a class="btn bestel" href="#">Naar de winkelwagen en afrekenen</a></span></div></div>
<script>window.KAARTEN={instelling};</script>
{extra_script}<script src="/{cfg['js']}"></script>
{scripts_wwk}</body>
</html>
"""


def kaartje(k):
    from webshop.icons import icon
    meta = " · ".join(x for x in (k["plaats"], prov_tekst(k["provincie"])) if x)
    nr = esc(k["kaartnummer"])
    return (f'<li class="card"><a href="/kaart/{nr}/"><div class="ph"><img loading="lazy" src="/{esc(k["img_vt"])}" alt="{esc(k["titel"])}"></div>'
            f'<h3>{esc(k["titel"])}</h3><p>{esc(meta)}</p></a><p class="pr">{euro(k["prijs"])} '
            f'<button type="button" class="qa" data-lijst="{nr}" data-titel="{esc(k["titel"])}" data-prijs="{k["prijs"]:.2f}" '
            f'title="In winkelwagen" aria-label="In winkelwagen">{icon("cart_arrow_down")}</button></p></li>')


def _periodestukken(perioden, aanwezig):
    """Perioden die aansluiten (in de volgorde van de lijst, zonder gat) worden één stuk: 'van voor 1904 tot en met 1939'.
    Een periode die niet aansluit blijft zoals hij heet. Namen die niet als 'Voor 1904' of '1904-1919' te lezen zijn, blijven los."""
    def lees(naam):
        t = (naam or "").strip()
        m = re.match(r"^voor\s+(\d{4})$", t, re.I)
        if m:
            return ("voor " + m.group(1), m.group(1))
        m = re.match(r"^(\d{4})\s*[-–]\s*(\d{4})$", t)
        return (m.group(1), m.group(2)) if m else None
    runs, huidig = [], []
    for p in perioden:
        if p in aanwezig and lees(p):
            huidig.append(p)
            continue
        if p in aanwezig:   # niet te lezen: los stuk
            runs.append(huidig); huidig = []
            runs.append([p])
            continue
        if huidig:
            runs.append(huidig); huidig = []
    if huidig:
        runs.append(huidig)
    uit = []
    for r in runs:
        if not r:
            continue
        if len(r) == 1:
            uit.append(r[0][0].lower() + r[0][1:] if r[0].lower().startswith("voor ") else r[0])
        else:
            uit.append(f"van {lees(r[0])[0]} tot en met {lees(r[-1])[1]}")
    return uit


def _lijst_nl(woorden):
    woorden = list(woorden)
    return woorden[0] if len(woorden) == 1 else ", ".join(woorden[:-1]) + " en " + woorden[-1]


def _klein(t):
    return t if len(t) > 1 and t[1].isupper() else t[:1].lower() + t[1:]


def plaatstekst(plaats, lijst, alle, perioden, cfg):
    """(intro, extra_html) voor de pagina van een plaats: feiten uit de kaarten zelf, de provincie en de buurplaatsen waar ook kaarten van zijn."""
    delen = [f"Op dit moment heb ik {_aantal_kaarten(len(lijst))} van {plaats}"]
    aanwezig = {k["periode"] for k in lijst}
    stukken = _periodestukken(perioden, aanwezig)
    if stukken:
        delen[0] += (" uit de periode " if len(stukken) == 1 else " uit de periodes ") + _lijst_nl(stukken)
    intro = delen[0] + "."
    tel = defaultdict(int)
    for k in lijst:
        for t in k["themas"]:
            tel[t] += 1
    themas = [t for t, _n in sorted(tel.items(), key=lambda x: (-x[1], x[0]))[:5]]
    if themas:
        if len(themas) == 1:
            inleiding = " Het onderwerp is " if len(lijst) == 1 else " Een van de onderwerpen is "   # voor een bezoeker is 'onderwerp' breder dan ons thema
        else:   # bij meerdere kaarten is de lijst een greep (maximaal vijf thema's), bij één kaart is hij compleet
            inleiding = " De onderwerpen zijn onder andere " if len(lijst) > 1 else " De onderwerpen zijn "
        intro += inleiding + _lijst_nl([_klein(t) for t in themas]) + "."
    prijzen = sorted(k["prijs"] for k in lijst)
    intro += f" De prijs is {euro(prijzen[0])}." if prijzen[0] == prijzen[-1] else f" De prijzen liggen tussen {euro(prijzen[0])} en {euro(prijzen[-1])}."
    regels = [f"Ik voeg regelmatig nieuwe ansichtkaarten toe, laat je e-mailadres achter als je een bericht wil ontvangen als er iets nieuws van {esc(plaats)} bijkomt."]
    prov = next((k["provincie"] for k in lijst if k["provincie"]), None)
    aantal = defaultdict(int)
    for k in alle:
        if k["plaats"]:
            aantal[k["plaats"]] += 1
    buren = [b for b in (cfg.get("buren") or {}).get(plaats, []) if aantal.get(b) and b != plaats]
    buren = sorted(buren, key=lambda b: (-aantal[b], buren.index(b)))[:5]   # de vijf met de meeste kaarten; bij gelijk aantal de dichtstbijzijnde
    if buren:
        regels.append("Bekijk ook oude ansichtkaarten uit " + _lijst_nl([f'<a href="/plaats/{slug(b)}/">{esc(b)}</a> ({aantal[b]})' for b in buren]) + ".")
    if prov:
        # alleen de andere kaarten: zonder die van deze plaats en zonder die van de hierboven genoemde buurplaatsen
        n_ander = sum(1 for k in alle if k["provincie"] == prov and k["plaats"] != plaats and k["plaats"] not in buren)
        if n_ander:
            link = f'<a href="/provincie/{slug(prov)}/">{esc(prov_tekst(prov))}</a> ({n_ander})'
            regels.append(("Of alle andere kaarten uit " if buren else "Bekijk ook alle andere oude prentbriefkaarten uit ") + link + ".")
    return intro, " " + " ".join(regels), meldformulier(plaats, f"/plaats/{slug(plaats)}/", bool(buren))


def meldformulier(plaats, terug, met_omgeving=False):
    """Aanmeldformulier voor een bericht bij nieuwe kaarten van deze plaats; verwerkt door melding.php op severein.nl (dubbele opt-in)."""
    return (
        f'<form class="melding" method="post" action="{BOEKENSHOP}/melding.php">'
        f'<input type="hidden" name="plaats" value="{esc(plaats)}"><input type="hidden" name="terug" value="{esc(terug)}">'
        '<p class="hp" aria-hidden="true"><label>Laat dit veld leeg <input type="text" name="website" tabindex="-1" autocomplete="off"></label></p>'
        f'<label for="mel-email">Mail mij bij nieuwe kaarten van {esc(plaats)}</label>'
        '<div class="mrij"><input id="mel-email" type="email" name="email" required maxlength="120" autocomplete="email" placeholder="je e-mailadres">'
        '<button type="submit">Aanmelden</button></div>'
        + (f'<label class="vink"><input type="checkbox" name="omgeving" value="1"> Ook voor nieuwe kaarten van plaatsen vlakbij {esc(plaats)}</label>' if met_omgeving else "") +
        f'<p class="klein">Je krijgt eerst een mail om je aanmelding te bevestigen. Ik gebruik je e-mailadres alleen hiervoor en wis het zodra je je afmeldt '
        f'(in elke mail staat een afmeldlink). Lees de <a href="{BOEKENSHOP}/privacy/">privacyverklaring</a>.</p></form>\n'
    )


def lijstpagina(titel, intro, kaarten, pad, cfg, plaats=None, extra="", formulier=""):
    raster = "\n".join(kaartje(k) for k in kaarten)
    body = (f"<h1>{esc(titel)}</h1>\n<p class=\"intro\">{esc(intro)}{extra}</p>\n{kruisverkoop(plaats, cfg)}\n<ul class=\"grid kgrid\">\n{raster}\n</ul>\n{formulier}"
            f"<p><a href=\"/\">&larr; Alle kaarten</a></p>")
    return pagina(f"{titel} | Oude ansichtkaarten", intro, pad, body, cfg)


def detailpagina(k, alle, cfg):
    from webshop.icons import icon
    rijen = []

    def rij(naam, waarde, link=None):
        if waarde:
            inhoud = f'<a href="{link}">{esc(waarde)}</a>' if link else esc(waarde)
            rijen.append(f"<tr><td>{esc(naam)}</td><td>{inhoud}</td></tr>")

    rij("Kaartnummer", k["kaartnummer"])
    if k["plaats"]:
        rij("Plaats", k["plaats"], f"/plaats/{slug(k['plaats'])}/")
    if k["provincie"]:
        rij("Provincie", prov_tekst(k["provincie"]), f"/provincie/{slug(k['provincie'])}/")
    if k["periode"]:
        rij("Periode", k["periode"], f"/periode/{slug(k['periode'])}/")
    if k["jaar_uitgave"]:
        rij("Jaar", k["jaar_uitgave"])
    rij("Uitgever", k["uitgever"])
    rij("Kleur", (k["kleur"] or "").capitalize())
    rij("Beschreven", "Ja" if k["beschreven"] else "Nee")
    rij("Gelopen", "Ja" if k["gelopen"] else "Nee")
    if k["stempeldoordruk"]:
        rij("Stempeldoordruk", "Ja")
    themas = "".join(f'<a href="/thema/{slug(t)}/">{esc(t)}</a>' for t in k["themas"])
    opm = f'<p>{esc(k["opmerking"])}</p>' if k["opmerking"] else ""
    kruimel = '<a href="/">Alle kaarten</a>'
    if k["provincie"]:
        kruimel += f' › <a href="/provincie/{slug(k["provincie"])}/">{esc(prov_tekst(k["provincie"]))}</a>'
    if k["plaats"]:
        kruimel += f' › <a href="/plaats/{slug(k["plaats"])}/">{esc(k["plaats"])}</a>'
    else:   # geen plaats om naartoe te kruimelen: één kruimelpad per thema, zodat de bezoeker toch verder kan bladeren
        kruimel = "<br>".join([kruimel] * (1 if k["provincie"] else 0)
                              + [f'<a href="/">Alle kaarten</a> › <a href="/thema/{slug(t)}/">{esc(t)}</a>' for t in k["themas"]]) or kruimel
    gelijk = [x for x in alle if x["kaartnummer"] != k["kaartnummer"] and k["plaats"] and x["plaats"] == k["plaats"]][:6]
    meer = ""
    if gelijk:
        meer = f'<div data-nosnippet><h2>Meer uit {esc(k["plaats"])}</h2>\n<ul class="grid kgrid">\n' + "\n".join(kaartje(x) for x in gelijk) + "\n</ul></div>"
    body = f"""<p class="klein">{kruimel}</p>
<div class="detail">
<div><img src="/{esc(k['img_v'])}" alt="{esc(k['titel'])}, voorkant"><img src="/{esc(k['img_a'])}" alt="{esc(k['titel'])}, achterkant" loading="lazy"></div>
<div>
<h1>{esc(k['titel'])}</h1>
<div class="prijs">{euro(k['prijs'])}</div>
<p><button class="btn" type="button" data-lijst="{esc(k['kaartnummer'])}" data-titel="{esc(k['titel'])}" data-prijs="{k['prijs']:.2f}">{icon("cart_arrow_down")}<span>In winkelwagen</span></button></p>
<table>{''.join(rijen)}</table>
<div class="tags">{themas}</div>
{opm}
<p class="klein" style="margin-top:1.5rem">De prijs is een vaste prijs, biedingen worden niet geaccepteerd. De getoonde voor- en achterkant van de prentbriefkaart kunnen in werkelijkheid licht afwijken qua kleur of tint door beperkingen van de scan- en weergavetechnieken. Verzendkosten zijn {esc(cfg['verzending'])} binnen Nederland, ongeacht het aantal kaarten (bij een bestelling met boeken geldt het hoogste tarief, niet opgeteld). Ansichten worden verstuurd met kartonnen bescherming in de envelop en altijd weggebracht naar een PostNL-punt en nooit naar een buitenbus in verband met weersinvloeden en kans op vandalisme.</p>
{kruisverkoop(k["plaats"], cfg)}
</div></div>
{meer}"""
    beschrijving = (f"{k['titel']}: oude ansichtkaart" + (f" uit {k['plaats']}" if k["plaats"] else "")
                    + (f", {k['periode']}" if k["periode"] else "") + f". {euro(k['prijs'])}.")
    product = {
        "@context": "https://schema.org", "@type": "Product", "name": k["titel"], "sku": k["kaartnummer"],
        "image": [cfg["base"] + "/" + k["img_v"], cfg["base"] + "/" + k["img_a"]], "description": beschrijving,
        "offers": {"@type": "Offer", "priceCurrency": "EUR", "price": f"{k['prijs']:.2f}",
                   "availability": "https://schema.org/InStock", "itemCondition": "https://schema.org/UsedCondition",
                   "url": f"{cfg['base']}/kaart/{k['kaartnummer']}/"},
    }
    head = f'<script type="application/ld+json">{json_in_script(product)}</script>\n'
    return pagina(f"{k['titel']} | Oude ansichtkaarten", beschrijving, f"/kaart/{k['kaartnummer']}/", body, cfg, extra_head=head)


def indexpagina(kaarten, perioden, provincies, cfg):
    aanwezig_prov = [p for p in provincies if any(k["provincie"] == p for k in kaarten)]
    themas = sorted({t for k in kaarten for t in k["themas"]}, key=str.lower)
    aanwezig_per = [p for p in perioden if any(k["periode"] == p for k in kaarten)]

    def opties(lijst):
        return "".join(f'<option value="{esc(x)}">{esc(x)}</option>' for x in lijst)

    data = [{"n": k["kaartnummer"], "t": esc(k["titel"]), "a": esc(k["titel"]), "i": "/" + k["img_vt"], "p": k["prijs"],
             "m": esc(" · ".join(x for x in (k["plaats"], prov_tekst(k["provincie"])) if x)), "v": k["provincie"] or "",
             "d": k["periode"] or "", "h": k["themas"],
             "z": " ".join([k["titel"], k["plaats"] or "", k["provincie"] or "", prov_tekst(k["provincie"]) or "", k["opmerking"] or "", k["uitgever"] or ""] + k["themas"])}
            for k in kaarten]
    statisch = "\n".join(kaartje(k) for k in kaarten[:PER_PAGINA_INDEX])
    body = f"""<h1>Oude ansichtkaarten</h1>
<p class="intro">Stads- en dorpsgezichten, klederdrachten, kerken, spoor- en tramwegen en nog veel meer: echte oude ansichtkaarten. Voor de verzamelaar of gewoon voor wie van geschiedenis houdt.</p>
<div class="filters">
<input id="f-zoek" type="search" placeholder="Zoek in kaarten">
<select id="f-prov"><option value="">Alle provincies</option>{"".join(f'<option value="{esc(p)}">{esc(prov_tekst(p))}</option>' for p in aanwezig_prov)}</select>
<select id="f-thema"><option value="">Alle thema's</option>{opties(themas)}</select>
<select id="f-periode"><option value="">Alle perioden</option>{opties(aanwezig_per)}</select>
</div>
<p class="klein" id="teller">{len(kaarten)} kaarten, laatst toegevoegd eerst</p>
<ul class="grid kgrid" id="raster">
{statisch}
</ul>
<p><button class="btn licht" id="meer" type="button" style="display:none">Toon meer kaarten</button></p>
{over_mij(cfg)}"""
    script = f"<script>window.KAARTEN_DATA={json_in_script(data)};</script>\n"
    return pagina("Oude ansichtkaarten | Severein",
                  "Stads- en dorpsgezichten, klederdrachten, kerken, spoor- en tramwegen en nog veel meer: echte oude ansichtkaarten",
                  "/", body, cfg, extra_script=script)


OVER_MIJ = (
    "Ik ben Bart Severein. Ik verzamel sinds mijn vroege jeugd ansichtkaarten, eerst met als thema autobussen maar al heel lang luchtfotokaarten. "
    "Het verzamelen van prentbriefkaarten zit mij in het bloed: mijn ouders waren de helaas inmiddels overleden Gerrit en Fien, de bekende verzamelaars van "
    "spoor- en tramwegen die sinds 1962 bijna wekelijks markten en ruilbeurzen voor prentbriefkaarten bezochten. Een flink deel van mijn aanbod in deze webshop zijn dan ook "
    "de vele ruilkaarten die ik van ze heb mogen erven. Maar door mijn brede netwerk van andere kaartenliefhebbers groeit het aanbod ook langs andere "
    "wegen. Kom gerust regelmatig terug: duizenden kaarten toevoegen kost tijd maar wellicht voeg ik de parels toe die jij zoekt!"
)


def foutpagina(code, provincies, cfg):
    """404 (niet gevonden), 403 (geen toegang) en 500 (storing): dezelfde huisstijl als de rest van de site, nooit indexeren."""
    if code == 404:
        titel = "Pagina niet gevonden"
        tekst = ("Deze kaart is mogelijk verkocht of de pagina bestaat niet meer. Zoek hierboven in het zoekvenster verder, "
                 "bekijk alle kaarten of kies een provincie.")
    elif code == 403:
        titel = "Geen toegang"
        tekst = "Deze pagina is niet bedoeld om te openen. Bekijk alle kaarten of zoek hierboven in het zoekvenster."
    else:
        titel = "Er ging iets mis"
        tekst = "Er is een storing op de server. Probeer het over enkele minuten nog eens."
    prov = " ".join(f'<a class="btn licht" href="/provincie/{slug(p)}/">{esc(prov_tekst(p))}</a>' for p in provincies) if code == 404 else ""
    body = (f"<h1>{esc(titel)}</h1>\n<p>{esc(tekst)}</p>\n<p><a class=\"btn\" href=\"/\">Alle kaarten</a></p>\n"
            + (f"<p>{prov}</p>\n" if prov else ""))
    return pagina(titel, titel, f"/{code}.html", body, cfg, noindex=True)


HTACCESS_BEGIN = "# --- kaarten.severein.nl: foutpagina's (automatisch; wijzig niet tussen deze regels) ---"
HTACCESS_EIND = "# --- einde foutpagina's ---"
HTACCESS_BLOK = (HTACCESS_BEGIN + "\nErrorDocument 404 /404.html\nErrorDocument 403 /403.html\nErrorDocument 500 /500.html\n"
                 "ErrorDocument 503 /500.html\n" + HTACCESS_EIND + "\n")


# Hotlinkbeveiliging: de scans in /i/ worden alleen getoond op onze eigen site, of zonder verwijzer (Google Merchant, WhatsApp, Facebook,
# rechtstreeks openen) of via een zoekmachine (Google Afbeeldingen e.d.). Op andermans site geeft de afbeelding een 403.
HOTLINK_BEGIN = "# --- kaarten.severein.nl: hotlinkbeveiliging afbeeldingen (automatisch; wijzig niet tussen deze regels) ---"
HOTLINK_EIND = "# --- einde hotlinkbeveiliging ---"
HOTLINK_BLOK = (HOTLINK_BEGIN + "\n<IfModule mod_rewrite.c>\nRewriteEngine On\n"
                "RewriteCond %{REQUEST_URI} ^/i/ [NC]\n"
                "RewriteCond %{HTTP_REFERER} !^$\n"
                "RewriteCond %{HTTP_REFERER} !^https?://([a-z0-9-]+\\.)*severein\\.nl(:[0-9]+)?(/|$) [NC]\n"
                "RewriteCond %{HTTP_REFERER} !^https?://([a-z0-9-]+\\.)*(google|bing|duckduckgo|yahoo|ecosia|qwant|startpage|yandex|brave)\\.[a-z.]+(/|$) [NC]\n"
                "RewriteRule \\.(webp|jpe?g|png|gif)$ - [F,NC]\n</IfModule>\n" + HOTLINK_EIND + "\n")


def _zet_blok(tekst, begin, eind, blok):
    a, b = tekst.find(begin), tekst.find(eind)
    if a >= 0 and b > a:
        rest = tekst[b + len(eind):].lstrip("\n")
        return tekst[:a] + blok + ("\n" + rest if rest else "")
    return tekst.rstrip("\n") + ("\n\n" if tekst.strip() else "") + blok


def htaccess_met_foutpagina(bestaand):
    """Zet het blok met de foutpagina's en dat van de hotlinkbeveiliging in de .htaccess die op de server staat (of maakt er een)
    en laat de rest ongemoeid."""
    tekst = (bestaand or b"").decode("utf-8", errors="replace")
    tekst = _zet_blok(tekst, HTACCESS_BEGIN, HTACCESS_EIND, HTACCESS_BLOK)
    tekst = _zet_blok(tekst, HOTLINK_BEGIN, HOTLINK_EIND, HOTLINK_BLOK)
    return tekst.encode("utf-8")


def over_mij(cfg):
    from webshop import i18n
    return (f'<section class="aboutme"><h2>{esc(i18n.t("p_about_me", "nl"))}</h2><p>{esc(OVER_MIJ)}</p>'
            f'<p>Naast ansichtkaarten verkoop ik ook boeken, die vind je in de <a href="{BOEKENSHOP}/">boekenafdeling</a> van mijn webshop.</p></section>')


def schrijf_huisstijl(dist, cfg):
    """Logo, keurmerk en favicons van de boekenshop mee in de kaartenwinkel (zelfde huisstijl). Zet ze ook in cfg."""
    from PIL import Image

    def schrijf(rel, data):
        pad = dist / rel
        pad.parent.mkdir(parents=True, exist_ok=True)
        pad.write_bytes(data)

    cfg["logo"], cfg["keur"] = None, None
    f = ASSETS / "logo.png"
    if f.exists():
        src = f.read_bytes()
        naam = f"logo.{hashlib.sha1(src).hexdigest()[:8]}.png"
        schrijf(naam, src)
        with Image.open(f) as im:
            cfg["logo"] = (naam, im.size[0], im.size[1])
    kf, ki = ASSETS / "webkeur.png", ASSETS / "webkeur-icon.png"
    if kf.exists() and ki.exists():
        keur = {}
        for sleutel, bestand, stam in (("full", kf, "webkeur"), ("icon", ki, "webkeur-icon")):
            src = bestand.read_bytes()
            naam = f"{stam}.{hashlib.sha1(src).hexdigest()[:8]}.png"
            schrijf(naam, src)
            with Image.open(bestand) as im:
                keur[sleutel] = (naam, im.size[0], im.size[1])
        cfg["keur"] = keur
    icoon = ASSETS / "icon.png"
    if icoon.exists():
        with Image.open(icoon) as im:
            im = im.convert("RGBA")
            for maat, naam in ((48, "icon-48.png"), (192, "icon-192.png"), (180, "apple-touch-icon.png")):
                buf = io.BytesIO()
                im.resize((maat, maat), Image.LANCZOS).save(buf, "PNG", optimize=True)
                schrijf(naam, buf.getvalue())
            buf = io.BytesIO()
            im.save(buf, "ICO", sizes=[(16, 16), (32, 32), (48, 48)])
            schrijf("favicon.ico", buf.getvalue())


def merchant_feed(kaarten, cfg):
    """Tab-gescheiden bestand voor Google Merchant Center (feed.txt op kaarten.severein.nl): één regel per kaart, voorkant als hoofdfoto
    en achterkant als extra foto, verzending binnen Nederland."""
    kolommen = ["id", "title", "description", "link", "image_link", "additional_image_link", "availability", "price", "condition",
                "identifier_exists", "product_type", "google_product_category", "shipping", "shipping_weight"]

    def cel(v):
        return re.sub(r"[\t\r\n]+", " ", str(v if v is not None else "")).strip()
    verzend = f"NL:::{cfg['verzending_bedrag']:.2f} EUR"
    regels = ["\t".join(kolommen)]
    for k in kaarten:
        delen = [f"Oude ansichtkaart: {k['titel']}."]
        plaats = ", ".join(x for x in (k["plaats"], prov_tekst(k["provincie"])) if x)
        if plaats:
            delen.append(f"Plaats: {plaats}.")
        if k["periode"]:
            delen.append(f"Periode: {k['periode']}.")
        if k["uitgever"]:
            delen.append(f"Uitgever: {k['uitgever']}.")
        if k["kleur"]:
            delen.append(f"Kleur: {k['kleur']}.")
        if k["beschreven"] or k["gelopen"]:
            delen.append("Beschreven." if k["beschreven"] and not k["gelopen"] else "Beschreven en gelopen." if k["beschreven"] else "Gelopen.")
        if k["themas"]:
            delen.append("Thema: " + ", ".join(k["themas"]) + ".")
        delen.append("Met foto van voor- en achterkant.")
        producttype = " > ".join(["Ansichtkaarten"] + [x for x in (prov_tekst(k["provincie"]), k["plaats"]) if x])
        rij = {
            "id": k["kaartnummer"], "title": k["titel"][:150], "description": " ".join(delen)[:4900],
            "link": cfg["base"] + f"/kaart/{k['kaartnummer']}/",
            "image_link": cfg["base"] + "/" + k["img_v"], "additional_image_link": cfg["base"] + "/" + k["img_a"],
            "availability": "in_stock", "price": f"{k['prijs']:.2f} EUR", "condition": "used", "identifier_exists": "no",
            "product_type": producttype, "google_product_category": "Arts & Entertainment > Hobbies & Creative Arts > Collectibles",
            "shipping": verzend, "shipping_weight": "20 g",
        }
        regels.append("\t".join(cel(rij[c]) for c in kolommen))
    return "\n".join(regels) + "\n"


def bouw(kaarten, perioden, provincies, dist, cfg):
    def schrijf(rel, tekst):
        pad = dist / rel
        pad.parent.mkdir(parents=True, exist_ok=True)
        pad.write_text(tekst, encoding="utf-8")

    schrijf("index.html", indexpagina(kaarten, perioden, provincies, cfg))
    schrijf("feed.txt", merchant_feed(kaarten, cfg))
    aanwezig_prov = [p for p in provincies if any(k["provincie"] == p for k in kaarten)]
    for code in (404, 403, 500):
        schrijf(f"{code}.html", foutpagina(code, aanwezig_prov, cfg))
    if cfg.get("indexnow_key"):
        schrijf(f"{cfg['indexnow_key']}.txt", cfg["indexnow_key"])   # IndexNow: bewijs dat deze site van ons is (de sleutel is niet geheim)
    urls = ["/"]
    nieuwste_dag = next((k["created_at"].date().isoformat() for k in kaarten if k.get("created_at")), None)
    for k in kaarten:
        schrijf(f"kaart/{k['kaartnummer']}/index.html", detailpagina(k, kaarten, cfg))
        urls.append(f"/kaart/{k['kaartnummer']}/")

    def groepeer(waarden_van, soort, titel_van, intro_van, met_plaats=False):
        groepen = defaultdict(list)
        for k in kaarten:
            for w in waarden_van(k):
                if w:
                    groepen[w].append(k)
        for w, lijst in groepen.items():
            pad = f"{soort}/{slug(w)}/"
            intro, extra, formulier = (plaatstekst(w, lijst, kaarten, perioden, cfg) if met_plaats else (intro_van(w, len(lijst)), "", ""))
            schrijf(pad + "index.html", lijstpagina(titel_van(w), intro, lijst, "/" + pad, cfg, plaats=w if met_plaats else None, extra=extra, formulier=formulier))
            urls.append("/" + pad)

    groepeer(lambda k: [k["provincie"]], "provincie", lambda w: f"Oude ansichtkaarten uit {prov_tekst(w)}",
             lambda w, n: f"{_aantal_kaarten(n)} uit de provincie {prov_tekst(w)}, met voor- en achterkant.")
    groepeer(lambda k: [k["plaats"]], "plaats", lambda w: f"Oude ansichtkaarten van {w}",
             lambda w, n: f"{_aantal_kaarten(n)} van {w}, met voor- en achterkant.", met_plaats=True)
    groepeer(lambda k: k["themas"], "thema", lambda w: f"Oude ansichtkaarten: {w}",
             lambda w, n: f"{_aantal_kaarten(n)} met het thema {w}, met voor- en achterkant.")
    groepeer(lambda k: [k["periode"]], "periode", lambda w: f"Oude ansichtkaarten uit de periode {w}",
             lambda w, n: f"{_aantal_kaarten(n)} uit de periode {w}, met voor- en achterkant.")

    if cfg["indexeren"]:
        sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        sitemap += [f"<url><loc>{esc(cfg['base'] + u)}</loc>"
                    + (f"<lastmod>{nieuwste_dag}</lastmod>" if nieuwste_dag and u == "/" else "") + "</url>" for u in urls]
        sitemap.append("</urlset>")
        schrijf("sitemap.xml", "\n".join(sitemap) + "\n")
        schrijf("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {cfg['base']}/sitemap.xml\n")
    else:
        schrijf("robots.txt", "User-agent: *\nDisallow: /\n")
    return len(urls)


def maak_cfg():
    verzending = (os.environ.get("WEBSHOP_POSTCARD_SHIPPING") or "2.80/4.22").replace(",", ".").split("/")[0]
    css = maak_css()
    css_naam = "s." + hashlib.sha1(css.encode()).hexdigest()[:8] + ".css"
    js_naam = "c." + hashlib.sha1(JS.encode()).hexdigest()[:8] + ".js"
    try:
        vanaf = int((os.environ.get("WEBSHOP_FREE_SHIPPING_FROM_CENTS") or "0").strip() or 0)
    except ValueError:
        vanaf = 0
    promo = f"Gratis verzending in Nederland vanaf € {vanaf // 100}" if vanaf >= 100 else ""
    return {
        "base": (os.environ.get("KAARTEN_BASE_URL") or "https://kaarten.severein.nl").rstrip("/"),
        "indexeren": (os.environ.get("KAARTEN_INDEXEREN") or "").strip().lower() in ("ja", "yes", "true", "1"),
        "verzending": euro(float(verzending)), "verzending_bedrag": float(verzending),
        "css": css_naam, "js": js_naam, "css_tekst": css,
        "naam": os.environ.get("WEBSHOP_NAME") or "Severein",
        "copyright": "Severein",
        "jaar": max(2027, __import__("datetime").date.today().year),   # alvast 2027 in de footer
        "wwk_id": (os.environ.get("WEBWINKELKEUR_ID") or "").strip(),
        "promo": promo,
        "bing_verificatie": re.sub(r"[^A-Za-z0-9]", "", os.environ.get("KAARTEN_BING_VERIFICATIE") or ""),   # alleen de code uit de meta-tag van Bing
        # IndexNow (Bing e.a.): zelfde instellingen en sleutel als de boekenshop; de sleutel staat als <sleutel>.txt in de webroot van deze site
        "indexnow": (os.environ.get("WEBSHOP_INDEXNOW") or "ja").strip().lower() not in ("0", "nee", "no", "false", "uit"),
        "indexnow_key": (os.environ.get("WEBSHOP_INDEXNOW_KEY") or "ac521e5d3a869fae5b03ae10cbdda04d").strip(),
    }


def meld_nieuwe_kaarten(conn, kaarten, cfg, execute, log=print):
    """
    Geeft melding.php (op severein.nl, waar de aanmeldingen staan) de kaarten van de afgelopen 30 dagen per plaats door. melding.php
    bepaalt per aangemelde persoon wat nieuw voor hem is (na zijn vorige mail) en stuurt hooguit 1 mail per 7 dagen per persoon per plaats.
    kaarten.gemeld_op = het moment waarop een kaart voor het eerst is doorgegeven (kaarten_gemeld.sql). Bij een fout wordt niets
    vastgelegd, dus de volgende run probeert het opnieuw. Overslaan kan nooit de run laten mislukken.
    """
    import hashlib
    try:
        import requests
        key = (os.environ.get("WEBSHOP_DATA_KEY") or "").strip()
        base = (os.environ.get("WEBSHOP_BASE_URL") or "").strip().rstrip("/")
        if not key or not base:
            log("Meldingen overgeslagen: WEBSHOP_DATA_KEY of WEBSHOP_BASE_URL ontbreekt in deze workflow.")
            return
        nrs = [k["kaartnummer"] for k in kaarten]
        with conn.cursor() as cur:
            cur.execute("SELECT kaartnummer, gemeld_op IS NULL AS nieuw, "
                        "extract(epoch FROM coalesce(gemeld_op, now()))::bigint AS sinds "
                        "FROM kaarten WHERE kaartnummer = ANY(%s) AND coalesce(gemeld_op, now()) > now() - interval '30 days'", (nrs,))
            info = {r["kaartnummer"]: r for r in cur.fetchall()}
        nieuw = sorted(n for n, r in info.items() if r["nieuw"])
        groepen = defaultdict(list)
        for k in kaarten:
            r = info.get(k["kaartnummer"])
            if r and k["plaats"]:
                groepen[k["plaats"]].append({"titel": k["titel"], "prijs": k["prijs"], "sinds": int(r["sinds"]),
                                             "url": cfg["base"] + f"/kaart/{k['kaartnummer']}/"})
        if not groepen:
            log("Meldingen: geen recente kaarten.")
            return
        if not execute:
            log(f"Meldingen: {len(nieuw)} nieuwe kaarten; in een echte run krijgen aangemelden (max 1 mail per 7 dagen) bericht (proefrun: niets verstuurd).")
            return
        token = hashlib.sha256(("melding|" + key).encode()).hexdigest()
        payload = json.dumps([{"plaats": p, "url": cfg["base"] + f"/plaats/{slug(p)}/", "kaarten": lijst} for p, lijst in groepen.items()],
                             ensure_ascii=False)
        # Voor wie ook kaarten van plaatsen vlakbij wil: per plaats de buren, maar alleen waar een buur nieuwe kaarten heeft
        burenmap = {}
        for p, bl in (cfg.get("buren") or {}).items():
            if any(b in groepen for b in bl):
                burenmap[p] = {"url": cfg["base"] + f"/plaats/{slug(p)}/", "buren": list(bl)}
        r = requests.post(base + "/melding.php", data={"t": token, "nieuw": payload, "buren": json.dumps(burenmap, ensure_ascii=False)}, timeout=200)
        d = r.json() if r.ok else {}
        if not d.get("ok"):
            log(f"Meldingen mislukt (HTTP {r.status_code}): volgende run opnieuw. Staat melding.php al op de server?")
            return
        if nieuw:
            with conn.cursor() as cur:
                cur.execute("UPDATE kaarten SET gemeld_op = now() WHERE kaartnummer = ANY(%s)", (nieuw,))
            conn.commit()
        log(f"Meldingen: {len(nieuw)} nieuwe kaarten; {d.get('verzonden', 0)} e-mails verstuurd, {d.get('mislukt', 0)} mislukt, "
            f"{d.get('wacht', 0)} uitgesteld (binnen 7 dagen na vorige mail).")
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        log(f"Meldingen overgeslagen: {exc}")


def main(argv):
    execute = len(argv) > 1 and argv[1].lower() in ("ja", "yes", "true", "1")
    overwrite = "overschrijven" in [a.lower() for a in argv[2:]]
    root = (os.environ.get("KAARTEN_SFTP_ROOT") or "").strip()
    if not root:
        print("KAARTEN_SFTP_ROOT ontbreekt (verwacht: /var/www/kaarten.severeinservices.nl). Gestopt, er is niets gedaan.")
        return 2
    os.environ["WEBSHOP_SFTP_ROOT"] = root   # connect_from_env leest deze

    sys.path.insert(0, str(Path(__file__).parent))
    from db import get_connection
    from webshop.deploy import connect_from_env, deploy, read_manifest

    cfg = maak_cfg()
    remote = connect_from_env()
    manifest = read_manifest(remote)
    aanwezig = {rel for rel in manifest if rel.startswith("i/")}

    dist = Path(tempfile.mkdtemp(prefix="kaarten_dist_"))
    conn = get_connection()
    try:
        opruimen_nulvoorraad(conn, execute)
        kaarten, perioden, provincies = lees_kaarten(conn)
        print(f"{len(kaarten)} kaarten staan te koop (titel, prijs, voorraad en beide scans).")
        if not kaarten:
            print("Geen kaarten om te publiceren: gestopt, zodat de huidige site niet leeg wordt gemaakt.")
            return 3
        cfg["boeken_plaats"] = boeken_per_plaats(conn)
        cfg["buren"] = bereken_buren(conn, kaarten)
        behouden = maak_afbeeldingen(conn, kaarten, dist, aanwezig, log=print)
    finally:
        conn.close()
    (dist / cfg["css"]).write_text(cfg["css_tekst"], encoding="utf-8")
    schrijf_huisstijl(dist, cfg)
    (dist / cfg["js"]).write_text(JS, encoding="utf-8")
    aantal = bouw(kaarten, perioden, provincies, dist, cfg)
    (dist / ".htaccess").write_bytes(htaccess_met_foutpagina(remote.read_bytes(".htaccess")))
    print(f"Gebouwd: {aantal} pagina's; indexeren door Google: {'ja' if cfg['indexeren'] else 'nee (noindex)'}. Doelmap op de server: {root}")

    # Afbeeldingen die er al staan zijn niet opnieuw gebouwd: die niet als 'verouderd' verwijderen (alleen als de kaart er nog is).
    result = deploy(remote, dist, mode="full", execute=execute, keep=behouden, allow_overwrite=overwrite, log=print)
    changed = result.pop("changed_rels", [])
    print(result)
    if execute and cfg["indexeren"] and cfg["indexnow"] and changed:
        try:   # een melding aan zoekmachines mag het publiceren nooit tegenhouden
            from webshop.indexnow import notify
            notify({**cfg, "base_url": cfg["base"]}, changed, log=print)
        except Exception as exc:
            print(f"IndexNow overgeslagen: {exc}")
    if execute and not result.get("failed"):
        try:   # controle: geeft een onbekend adres nu de eigen foutpagina?
            import urllib.error
            import urllib.request
            try:
                with urllib.request.urlopen(cfg["base"] + "/bestaat-niet-controle/", timeout=20) as r:
                    status, inhoud = r.status, r.read().decode("utf-8", "replace")
            except urllib.error.HTTPError as e:
                status, inhoud = e.code, e.read().decode("utf-8", "replace")
            print(f"Live controle onbekend adres: HTTP {status}; eigen foutpagina = {'ja' if 'Pagina niet gevonden' in inhoud else 'nee'}.")
            if kaarten:   # controle hotlinkbeveiliging: zonder verwijzer en met onze eigen site moet de afbeelding open, met een vreemde site niet
                uitkomst = []
                for naam, verw in (("zonder verwijzer", None), ("eigen site", cfg["base"] + "/"), ("vreemde site", "https://voorbeeld.example/pagina")):
                    req = urllib.request.Request(cfg["base"] + "/" + kaarten[0]["img_vt"], headers={"User-Agent": "Mozilla/5.0 (controle)", **({"Referer": verw} if verw else {})})
                    try:
                        with urllib.request.urlopen(req, timeout=20) as r:
                            uitkomst.append(f"{naam}: {r.status}")
                    except urllib.error.HTTPError as e:
                        uitkomst.append(f"{naam}: {e.code}")
                print("Live controle hotlinkbeveiliging: " + "; ".join(uitkomst) + " (verwacht 200; 200; 403).")
        except Exception as exc:
            print(f"Live controle onbekend adres overgeslagen: {exc}")
        conn2 = get_connection()
        try:
            meld_nieuwe_kaarten(conn2, kaarten, cfg, execute)
        finally:
            conn2.close()
    if not execute:
        print("PROEFRUN: er is niets geüpload. Start opnieuw met echt_uitvoeren = ja.")
    return 0 if not (execute and result.get("failed")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
