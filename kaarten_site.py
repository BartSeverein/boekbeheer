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

GROEN = "#6fc16f"
GROEN_DONKER = "#2f7d32"
DETAIL_PX = 1100
THUMB_PX = 420
PER_PAGINA_INDEX = 48
BOEKENSHOP = "https://severein.nl"

CSS = """
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:#222;background:#f6faf6;line-height:1.5}
a{color:%(donker)s}
header.top{background:%(groen)s;color:#fff;padding:1rem 1.2rem}
header.top .in{max-width:72rem;margin:0 auto;display:flex;flex-wrap:wrap;gap:.5rem 1.5rem;align-items:baseline;justify-content:space-between}
header.top a{color:#fff;text-decoration:none}
header.top .logo{font-size:1.5rem;font-weight:700}
header.top nav a{margin-left:1rem;font-size:.95rem}
main{max-width:72rem;margin:0 auto;padding:1.2rem}
h1{font-size:1.7rem;margin:.2rem 0 .8rem}
.intro{max-width:46rem}
.filters{display:flex;flex-wrap:wrap;gap:.5rem;margin:1rem 0}
.filters input,.filters select{padding:.5rem .6rem;border:1px solid #b9d6b9;border-radius:6px;font-size:1rem;background:#fff;min-width:9rem}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));gap:1rem;list-style:none;padding:0;margin:1rem 0}
.card{background:#fff;border:1px solid #dcebdc;border-radius:8px;overflow:hidden;display:flex;flex-direction:column}
.card a.f{display:block;background:#eef6ee}
.card img{display:block;width:100%%;height:auto;aspect-ratio:3/2;object-fit:contain}
.card .t{padding:.6rem .7rem;display:flex;flex-direction:column;gap:.2rem;flex:1}
.card .t a{text-decoration:none;color:#222;font-weight:600}
.card .m{font-size:.85rem;color:#556}
.card .p{margin-top:auto;font-weight:700;color:%(donker)s}
.tags a{display:inline-block;margin:.15rem .3rem .15rem 0;padding:.15rem .6rem;border-radius:99px;background:#e2f1e2;text-decoration:none;font-size:.9rem}
.xsell{margin:1.2rem 0;padding:.2rem 1rem;background:#fff;border-left:4px solid %(groen)s;border-radius:4px}
.btn{display:inline-block;background:%(groen)s;color:#fff;border:0;border-radius:6px;padding:.65rem 1.1rem;font-size:1rem;font-weight:600;cursor:pointer;text-decoration:none}
.btn.licht{background:#e2f1e2;color:%(donker)s}
.detail{display:grid;grid-template-columns:minmax(0,3fr) minmax(0,2fr);gap:1.5rem}
.detail img{width:100%%;height:auto;border:1px solid #dcebdc;border-radius:6px;background:#fff;display:block;margin-bottom:1rem}
.detail table{border-collapse:collapse;width:100%%;margin:.5rem 0 1rem}
.detail td{padding:.3rem .4rem;border-bottom:1px solid #e6efe6;vertical-align:top}
.detail td:first-child{color:#556;width:38%%}
.prijs{font-size:1.6rem;font-weight:700;color:%(donker)s;margin:.3rem 0}
.klein{font-size:.9rem;color:#556}
#lijstbalk{position:sticky;bottom:0;background:#fff;border-top:3px solid %(groen)s;padding:.6rem 1.2rem;display:none;z-index:5}
#lijstbalk .in{max-width:72rem;margin:0 auto;display:flex;flex-wrap:wrap;gap:.5rem 1rem;align-items:center;justify-content:space-between}
footer{max-width:72rem;margin:2rem auto 1rem;padding:0 1.2rem;color:#556;font-size:.9rem}
@media(max-width:760px){.detail{grid-template-columns:1fr}}
""" % {"groen": GROEN, "donker": GROEN_DONKER}

JS = r"""
(function(){
var S="kaartenlijst";
function lees(){try{return JSON.parse(localStorage.getItem(S)||"[]")}catch(e){return[]}}
function bewaar(l){try{localStorage.setItem(S,JSON.stringify(l))}catch(e){}}
function eur(x){return "\u20ac "+Number(x).toFixed(2).replace(".",",")}
function balk(){
  var l=lees(),b=document.getElementById("lijstbalk");if(!b)return;
  document.querySelectorAll("[data-lijst]").forEach(function(btn){
    var erin=l.some(function(k){return k.n==btn.getAttribute("data-lijst")});
    btn.textContent=erin?"\u2713 In je winkelwagen (klik om te verwijderen)":"In winkelwagen";
  });
  if(!l.length){b.style.display="none";return}
  var som=0;l.forEach(function(k){som+=k.p});
  b.style.display="block";
  b.querySelector(".aantal").textContent=l.length+(l.length==1?" kaart":" kaarten")+" in je winkelwagen, samen "+eur(som)+" (excl. verzendkosten)";
  var cfg=window.KAARTEN||{};
  var a=b.querySelector("a.bestel");
  a.href=cfg.winkelwagen+"?kaarten="+l.map(function(k){return encodeURIComponent(k.n)}).join(",");
}
document.addEventListener("click",function(e){
  var btn=e.target.closest("[data-lijst]");
  if(btn){
    var n=btn.getAttribute("data-lijst"),l=lees(),i=l.findIndex(function(k){return k.n==n});
    if(i>=0)l.splice(i,1);else l.push({n:n,t:btn.getAttribute("data-titel"),p:parseFloat(btn.getAttribute("data-prijs"))});
    bewaar(l);balk();return;
  }
  if(e.target.closest("#leeg")){bewaar([]);balk()}
});
balk();

// Filteren op de beginpagina
var data=window.KAARTEN_DATA;if(!data)return;
var raster=document.getElementById("raster"),meer=document.getElementById("meer"),teller=document.getElementById("teller");
var vel={z:document.getElementById("f-zoek"),p:document.getElementById("f-prov"),t:document.getElementById("f-thema"),d:document.getElementById("f-periode")};
var perPagina=%(pp)d,zichtbaar=perPagina,gefilterd=data;
function norm(s){return (s||"").toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g,"")}
function toon(){
  raster.innerHTML="";
  gefilterd.slice(0,zichtbaar).forEach(function(k){
    var li=document.createElement("li");li.className="card";
    li.innerHTML='<a class="f" href="/kaart/'+k.n+'/"><img loading="lazy" src="'+k.i+'" alt="'+k.a+'"></a><div class="t"><a href="/kaart/'+k.n+'/">'+k.t+'</a><span class="m">'+k.m+'</span><span class="p">'+eur(k.p)+'</span></div>';
    raster.appendChild(li);
  });
  teller.textContent=gefilterd.length+(gefilterd.length==1?" kaart":" kaarten");
  meer.style.display=gefilterd.length>zichtbaar?"inline-block":"none";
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


# ---------- hulpfuncties ----------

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
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT k.kaartnummer, btrim(k.titel) AS titel, k.provincie, pl.naam AS plaats, k.periode, k.jaar_uitgave,
                   k.beschreven, k.gelopen, k.stempeldoordruk, k.kleur, k.prijs, k.amount, k.opmerking,
                   (SELECT CASE WHEN COALESCE(u.plaats, '') <> '' THEN u.naam || '; ' || u.plaats ELSE u.naam END
                    FROM kaart_uitgevers u WHERE u.id = k.uitgever_id) AS uitgever,
                   COALESCE((SELECT array_agg(t.thema ORDER BY t.is_hoofd DESC, t.thema) FROM kaart_thema_koppeling t
                             WHERE t.kaartnummer = k.kaartnummer), ARRAY[]::text[]) AS themas,
                   md5(k.voorkant) AS hv, md5(k.achterkant) AS ha
            FROM kaarten k
            LEFT JOIN kaart_plaatsen pl ON pl.id = k.plaats_id
            WHERE COALESCE(btrim(k.titel), '') <> '' AND k.prijs IS NOT NULL AND COALESCE(k.amount, 0) > 0
              AND k.voorkant IS NOT NULL AND k.achterkant IS NOT NULL
            ORDER BY k.created_at DESC, k.kaartnummer DESC
            """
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
        print("Overgeslagen (kaartnummer past niet in het patroon 260112_01): " + ", ".join(overgeslagen))
    kaarten = [k for k in kaarten if kaart_id(k["kaartnummer"]) is not None]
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
                 f'Klik <a href="{esc(url)}">hier</a> om hem te bekijken in het boekendeel van mijn webshop!')
    else:
        tekst = (f"Misschien ben je ook geïnteresseerd in boeken over {esc(plaats)}. "
                 f'Klik <a href="{esc(url)}">hier</a> om ze alle {n} te bekijken in het boekendeel van mijn webshop!')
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

def pagina(titel, beschrijving, pad, body, cfg, extra_head="", extra_script=""):
    robots = "" if cfg["indexeren"] else '<meta name="robots" content="noindex">\n'
    canoniek = cfg["base"] + pad
    instelling = json_in_script({"winkelwagen": BOEKENSHOP + "/winkelwagen/"})
    return f"""<!doctype html>
<html lang="nl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
{robots}<title>{esc(titel)}</title>
<meta name="description" content="{esc(beschrijving)}">
<link rel="canonical" href="{esc(canoniek)}">
<link rel="stylesheet" href="/{cfg['css']}">
{extra_head}</head>
<body>
<header class="top"><div class="in"><a class="logo" href="/">Oude ansichtkaarten</a>
<nav><a href="/">Alle kaarten</a><a href="{BOEKENSHOP}/">Boeken (severein.nl)</a><a href="{BOEKENSHOP}/contact/">Contact</a></nav></div></header>
<main>
{body}
</main>
<footer>Verzending binnen Nederland {esc(cfg['verzending'])} in een stevige envelop; gratis vanaf € 50 aan bestellingen. Zie ook de
<a href="{BOEKENSHOP}/voorwaarden/">voorwaarden</a>. Wij verkopen alleen in Nederland.</footer>
<div id="lijstbalk"><div class="in"><span class="aantal"></span>
<span><button class="btn licht" id="leeg" type="button">Leegmaken</button> <a class="btn bestel" href="#">Naar de winkelwagen en afrekenen</a></span></div></div>
<script>window.KAARTEN={instelling};</script>
{extra_script}<script src="/{cfg['js']}"></script>
</body>
</html>
"""


def kaartje(k):
    meta = " · ".join(x for x in (k["plaats"], k["provincie"]) if x)
    return (f'<li class="card"><a class="f" href="/kaart/{esc(k["kaartnummer"])}/"><img loading="lazy" src="/{esc(k["img_vt"])}" '
            f'alt="{esc(k["titel"])}"></a><div class="t"><a href="/kaart/{esc(k["kaartnummer"])}/">{esc(k["titel"])}</a>'
            f'<span class="m">{esc(meta)}</span><span class="p">{euro(k["prijs"])}</span></div></li>')


def lijstpagina(titel, intro, kaarten, pad, cfg, plaats=None):
    raster = "\n".join(kaartje(k) for k in kaarten)
    body = (f"<h1>{esc(titel)}</h1>\n<p class=\"intro\">{esc(intro)}</p>\n{kruisverkoop(plaats, cfg)}\n<ul class=\"grid\">\n{raster}\n</ul>\n"
            f"<p><a href=\"/\">&larr; Alle kaarten</a></p>")
    return pagina(f"{titel} | Oude ansichtkaarten", intro, pad, body, cfg)


def detailpagina(k, alle, cfg):
    rijen = []

    def rij(naam, waarde, link=None):
        if waarde:
            inhoud = f'<a href="{link}">{esc(waarde)}</a>' if link else esc(waarde)
            rijen.append(f"<tr><td>{esc(naam)}</td><td>{inhoud}</td></tr>")

    rij("Kaartnummer", k["kaartnummer"])
    if k["plaats"]:
        rij("Plaats", k["plaats"], f"/plaats/{slug(k['plaats'])}/")
    if k["provincie"]:
        rij("Provincie", k["provincie"], f"/provincie/{slug(k['provincie'])}/")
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
        kruimel += f' › <a href="/provincie/{slug(k["provincie"])}/">{esc(k["provincie"])}</a>'
    if k["plaats"]:
        kruimel += f' › <a href="/plaats/{slug(k["plaats"])}/">{esc(k["plaats"])}</a>'
    gelijk = [x for x in alle if x["kaartnummer"] != k["kaartnummer"] and k["plaats"] and x["plaats"] == k["plaats"]][:6]
    meer = ""
    if gelijk:
        meer = f'<h2>Meer uit {esc(k["plaats"])}</h2>\n<ul class="grid">\n' + "\n".join(kaartje(x) for x in gelijk) + "\n</ul>"
    body = f"""<p class="klein">{kruimel}</p>
<div class="detail">
<div><img src="/{esc(k['img_v'])}" alt="{esc(k['titel'])}, voorkant"><img src="/{esc(k['img_a'])}" alt="{esc(k['titel'])}, achterkant" loading="lazy"></div>
<div>
<h1>{esc(k['titel'])}</h1>
<div class="prijs">{euro(k['prijs'])}</div>
<p><button class="btn" type="button" data-lijst="{esc(k['kaartnummer'])}" data-titel="{esc(k['titel'])}" data-prijs="{k['prijs']:.2f}">In winkelwagen</button></p>
<p class="klein">Eén exemplaar. Afrekenen doe je in de winkelwagen op severein.nl, ook samen met boeken. Verzendkosten {esc(cfg['verzending'])} binnen Nederland, ongeacht het aantal kaarten (bij een bestelling met boeken geldt het hoogste tarief, niet opgeteld).</p>
<table>{''.join(rijen)}</table>
<div class="tags">{themas}</div>
{opm}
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
             "m": esc(" · ".join(x for x in (k["plaats"], k["provincie"]) if x)), "v": k["provincie"] or "",
             "d": k["periode"] or "", "h": k["themas"],
             "z": " ".join([k["titel"], k["plaats"] or "", k["provincie"] or "", k["opmerking"] or "", k["uitgever"] or ""] + k["themas"])}
            for k in kaarten]
    statisch = "\n".join(kaartje(k) for k in kaarten[:PER_PAGINA_INDEX])
    body = f"""<h1>Oude ansichtkaarten</h1>
<p class="intro">Stads- en dorpsgezichten, klederdracht en nog veel meer: echte oude ansichtkaarten, elk met voor- en achterkant. Alles is één exemplaar; wat weg is, is weg.</p>
<div class="filters">
<input id="f-zoek" type="search" placeholder="Zoek op plaats, titel of onderwerp">
<select id="f-prov"><option value="">Alle provincies</option>{opties(aanwezig_prov)}</select>
<select id="f-thema"><option value="">Alle thema's</option>{opties(themas)}</select>
<select id="f-periode"><option value="">Alle perioden</option>{opties(aanwezig_per)}</select>
</div>
<p class="klein" id="teller">{len(kaarten)} kaarten</p>
<ul class="grid" id="raster">
{statisch}
</ul>
<p><button class="btn licht" id="meer" type="button" style="display:none">Toon meer kaarten</button></p>"""
    script = f"<script>window.KAARTEN_DATA={json_in_script(data)};</script>\n"
    return pagina("Oude ansichtkaarten | Severein",
                  "Oude ansichtkaarten van Nederland: stads- en dorpsgezichten, klederdracht en meer, met voor- en achterkant.",
                  "/", body, cfg, extra_script=script)


def bouw(kaarten, perioden, provincies, dist, cfg):
    def schrijf(rel, tekst):
        pad = dist / rel
        pad.parent.mkdir(parents=True, exist_ok=True)
        pad.write_text(tekst, encoding="utf-8")

    schrijf("index.html", indexpagina(kaarten, perioden, provincies, cfg))
    urls = ["/"]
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
            schrijf(pad + "index.html", lijstpagina(titel_van(w), intro_van(w, len(lijst)), lijst, "/" + pad, cfg, plaats=w if met_plaats else None))
            urls.append("/" + pad)

    groepeer(lambda k: [k["provincie"]], "provincie", lambda w: f"Oude ansichtkaarten uit {w}",
             lambda w, n: f"{n} oude ansichtkaarten uit de provincie {w}, met voor- en achterkant.")
    groepeer(lambda k: [k["plaats"]], "plaats", lambda w: f"Oude ansichtkaarten van {w}",
             lambda w, n: f"{n} oude ansichtkaarten van {w}, met voor- en achterkant.", met_plaats=True)
    groepeer(lambda k: k["themas"], "thema", lambda w: f"Oude ansichtkaarten: {w}",
             lambda w, n: f"{n} oude ansichtkaarten met het thema {w}, met voor- en achterkant.")
    groepeer(lambda k: [k["periode"]], "periode", lambda w: f"Oude ansichtkaarten uit de periode {w}",
             lambda w, n: f"{n} oude ansichtkaarten uit de periode {w}, met voor- en achterkant.")

    if cfg["indexeren"]:
        sitemap = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
        sitemap += [f"<url><loc>{esc(cfg['base'] + u)}</loc></url>" for u in urls]
        sitemap.append("</urlset>")
        schrijf("sitemap.xml", "\n".join(sitemap) + "\n")
        schrijf("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {cfg['base']}/sitemap.xml\n")
    else:
        schrijf("robots.txt", "User-agent: *\nDisallow: /\n")
    return len(urls)


def maak_cfg():
    verzending = (os.environ.get("WEBSHOP_POSTCARD_SHIPPING") or "2.80/4.22").replace(",", ".").split("/")[0]
    css_naam = "s." + hashlib.sha1(CSS.encode()).hexdigest()[:8] + ".css"
    js_naam = "c." + hashlib.sha1(JS.encode()).hexdigest()[:8] + ".js"
    return {
        "base": (os.environ.get("KAARTEN_BASE_URL") or "https://kaarten.severein.nl").rstrip("/"),
        "indexeren": (os.environ.get("KAARTEN_INDEXEREN") or "").strip().lower() in ("ja", "yes", "true", "1"),
        "verzending": euro(float(verzending)),
        "css": css_naam, "js": js_naam,
    }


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
        behouden = maak_afbeeldingen(conn, kaarten, dist, aanwezig, log=print)
    finally:
        conn.close()
    (dist / cfg["css"]).write_text(CSS, encoding="utf-8")
    (dist / cfg["js"]).write_text(JS, encoding="utf-8")
    aantal = bouw(kaarten, perioden, provincies, dist, cfg)
    print(f"Gebouwd: {aantal} pagina's; indexeren door Google: {'ja' if cfg['indexeren'] else 'nee (noindex)'}. Doelmap op de server: {root}")

    # Afbeeldingen die er al staan zijn niet opnieuw gebouwd: die niet als 'verouderd' verwijderen (alleen als de kaart er nog is).
    result = deploy(remote, dist, mode="full", execute=execute, keep=behouden, allow_overwrite=overwrite, log=print)
    print(result)
    if not execute:
        print("PROEFRUN: er is niets geüpload. Start opnieuw met echt_uitvoeren = ja.")
    return 0 if not (execute and result.get("failed")) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
