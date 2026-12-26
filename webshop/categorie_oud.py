"""
categorie_oud.py — koppeling van de oude Boekwinkeltjes-categorieën (tot december 2026) naar de nieuwe indeling.

Gebruikt door build.py voor twee dingen:
  1. boeken die in de database nog een oude (tekst)waarde hebben, krijgen tijdelijk de bijpassende nieuwe categorie, tot
     Boekwinkeltjes/de sync ze heeft omgezet;
  2. 301-doorverwijzingen van de oude categoriepaden (/categorie/romans/, /categorie/hobby/antiek/ ...) naar de nieuwe pagina's.
Namen hieronder zijn de Nederlandse labels van de nieuwe indeling (dashboard/categories.py).
"""

# oude hoofdcategorie (kleine letters) -> (nieuwe hoofdcategorie, nieuwe subcategorie of None)
MAIN = {
    "overig diverse": ("Overig en non-boek", None), "overig": ("Overig en non-boek", None),
    "detectives": ("Spanning", "Detectives"),
    "geschiedenis": ("Geschiedenis", None),
    "hobby": ("Hobby, sport en lifestyle", None),
    "kinderboeken": ("Kinder- en jeugdboeken", "Kinderboeken algemeen"),
    "literatuur": ("Literatuur en romans", None),
    "literaire thriller": ("Spanning", "Literaire thrillers"),
    "psychologische thriller": ("Spanning", "Thrillers"),
    "kunst": ("Kunst, architectuur en fotografie", None),
    "romans": ("Literatuur en romans", "Populaire romans"),
    "jeugdroman": ("Kinder- en jeugdboeken", "Jeugd 13+ en young adult"),
    "science fiction fantasy": ("Fantasy, SF en horror", None),
    "strips": ("Strips, cartoons en humor", "Strips algemeen"),
    "studieboeken": ("Wetenschap, studie, taal en naslag", None),
    "topografie": ("Reizen en topografie", None),
    "toneel": ("Muziek, film en theater", None), "toneel cabaret muziek": ("Muziek, film en theater", None),
}

# oude subcategorie (kleine letters) -> nieuwe subcategorie; de hoofdcategorie volgt uit de nieuwe subcategorie
_HOBBY = {
    "afslanken": "Dieet en vegetarisch", "antiek": "Antiek", "astrologie": "Astrologie", "auto": "Auto's, motoren en treinen",
    "bloemen": "Planten en bloemen", "cartoons": "Cartoons en humor", "dansen": "Theater en dans", "dieren": "Dieren",
    "ehbo": "Gezondheid", "eten": "Kookboeken", "filatelie": "Verzamelen", "film": "Film en televisie",
    "fotoboek": "Fotografie en fotoboeken", "fotografie": "Fotografie en fotoboeken", "gesteenten": "Verzamelen",
    "handwerken": "Handwerken, creatief en doe-het-zelf", "huishouden": "Lifestyle, mode en wonen",
    "kaartspelen": "Denksport, spellen en puzzels", "kamperen": "Buiten-, water- en vechtsport", "koninklijk huis": "Koningshuizen",
    "kookboeken": "Kookboeken", "kunst": "Beeldende kunst", "kunstboeken": "Beeldende kunst", "luchtvaart": "Luchtvaart en scheepvaart",
    "magie": "Esoterie algemeen", "motor": "Auto's, motoren en treinen", "natuur": "Natuur algemeen en natuurgidsen",
    "munten en briefgeld (numismatiek)": "Verzamelen", "paarden": "Dieren", "pieck": "Cartoons en humor", "planten": "Planten en bloemen",
    "poppen": "Verzamelen", "postzegelsverzamelen": "Verzamelen", "puzzelen": "Denksport, spellen en puzzels",
    "schaken": "Denksport, spellen en puzzels", "schilderen": "Beeldende kunst", "scouting": "Vrije tijd algemeen",
    "spelen": "Denksport, spellen en puzzels", "spoor- en tramwegen": "Auto's, motoren en treinen",
    "sport": "Sport algemeen en sportverhalen", "tekenen": "Kunsttechnieken", "televisie": "Film en televisie",
    "textiel": "Handwerken, creatief en doe-het-zelf", "treinen": "Auto's, motoren en treinen", "tuinieren": "Tuinieren",
    "verzorging": "Gezondheid", "video": "Film en televisie", "vissen": "Buiten-, water- en vechtsport",
    "vliegtuigen": "Luchtvaart en scheepvaart", "vogels": "Vogels", "vrije tijd": "Vrije tijd algemeen",
    "watersport": "Buiten-, water- en vechtsport", "yoga": "Meditatie en yoga",
}
_STUDIE = {
    "aardrijkskunde": "Aardwetenschappen en geografie", "administratie": "Management en organisatie",
    "antropologie": "Antropologie en multiculturele samenleving", "archeologie": "Oudheid en archeologie",
    "architectuur": "Architectuur", "astro": "Natuurkunde en sterrenkunde", "astronomie": "Natuurkunde en sterrenkunde",
    "sterrenkunde": "Natuurkunde en sterrenkunde", "automatisering": "Informatica", "belasting": "Recht",
    "beroepskeuze": "Arbeids- en organisatiepsychologie", "biologie": "Biologie en evolutie", "communicatie": "Marketing en communicatie",
    "duits": "Taal en taalkunde", "engels": "Taal en taalkunde", "frans": "Taal en taalkunde", "nederlands": "Taal en taalkunde",
    "klassieke talen": "Taal en taalkunde", "economie": "Economie", "elektrotechniek": "Techniek",
    "emancipatie": "Samenleving: emancipatie, jeugd en senioren", "feminisme": "Samenleving: emancipatie, jeugd en senioren",
    "energie": "Techniek", "esoterie": "Esoterie algemeen", "expeditie": "Reisverhalen", "filosofie": "Filosofie algemeen",
    "genealogie": "Geschiedenis algemeen", "geografie": "Aardwetenschappen en geografie", "geologie": "Aardwetenschappen en geografie",
    "meteorologie": "Aardwetenschappen en geografie", "geschiedenis": "Geschiedenis algemeen",
    "gezondheidszorg": "Geneeskunde en gezondheidszorg", "verpleging": "Geneeskunde en gezondheidszorg",
    "grafisch": "Design en toegepaste kunst", "informatica": "Informatica", "journalistiek": "Marketing en communicatie",
    "letteren": "Over literatuur en schrijvers", "luchtvaart": "Luchtvaart en scheepvaart", "management": "Management en organisatie",
    "marketing": "Marketing en communicatie", "milieu": "Landbouw en milieu", "natuurkunde": "Natuurkunde en sterrenkunde",
    "onderwijs": "Onderwijs en pedagogiek", "opvoeding": "Zwangerschap en opvoeding", "politiek": "Politiek en bestuur",
    "psychiatrie": "Klinische psychologie en therapie", "psychologie": "Psychologie algemeen", "rechten": "Recht",
    "religie": "Theologie algemeen", "theologie": "Theologie algemeen", "scheikunde": "Scheikunde",
    "seksualiteit": "Seksualiteit en relaties", "sociale zekerheid": "Sociologie en sociale wetenschappen",
    "sociologie": "Sociologie en sociale wetenschappen", "spiritualiteit": "Spiritualiteit", "statistiek": "Wiskunde en statistiek",
    "wiskunde": "Wiskunde en statistiek", "techniek": "Techniek", "waterbouwkunde": "Techniek", "verzorging": "Gezondheid",
    "wetenschap": "Exacte wetenschappen algemeen", "woordenboek": "Woordenboeken en naslagwerken",
}
_NL_STREKEN = ("brabant", "drenthe", "flevoland", "friesland", "gelderland", "groningen", "limburg", "noord-holland", "overijssel",
               "utrecht", "zeeland", "zuid-holland", "nederland")
_OVERIG = {
    ("detectives", "rotterdam"): "Detectives", ("geschiedenis", "amsterdam"): "Nederlandse geschiedenis",
    ("geschiedenis", "archeologie"): "Oudheid en archeologie", ("geschiedenis", "biografie"): "Historische figuren",
    ("geschiedenis", "duitsland"): "Moderne geschiedenis (vanaf 1870)",
}

SUB = {("hobby", k): v for k, v in _HOBBY.items()}
SUB.update({("studieboeken", k): v for k, v in _STUDIE.items()})
SUB.update(_OVERIG)
for _k in _NL_STREKEN:
    SUB[("topografie", _k)] = "Nederland: steden en streken"
SUB[("topografie", "china")] = "China"   # alleen op de webshop
TOPO_REST = "Landen en volken"            # alle andere topografie-subcategorieën (landen, werelddelen, polen, wereld)


def _parent_labels():
    """{sublabel: hoofdlabel} uit de nieuwe indeling (dashboard/categories.py)."""
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parent.parent / "dashboard" / "categories.py"
    spec = importlib.util.spec_from_file_location("shop_categories_oud", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out = {}
    for c1, c1_label in mod.CATEGORY1_OPTIONS:
        for value, label in mod.CATEGORY2_OPTIONS.get(c1, []):
            if value:
                out[label] = c1_label
    return out


PARENT = _parent_labels()


def nieuw_label_paar(c1, c2):
    """Oude (c1, c2) in kleine letters -> (hoofdlabel, sublabel of None) in de nieuwe indeling, of None als c1 geen oude waarde is."""
    c1, c2 = (c1 or "").strip().lower(), (c2 or "").strip().lower()
    if c1 not in MAIN:
        return None
    sub = SUB.get((c1, c2)) if c2 else None
    if sub is None and c1 == "topografie" and c2:
        sub = TOPO_REST
    if sub == "China":   # China is op de webshop een eigen hoofdcategorie
        return ("China", None)
    sub = sub or MAIN[c1][1]
    return (PARENT.get(sub, MAIN[c1][0]) if sub else MAIN[c1][0], sub)


# Oude samengevoegde groepen van de webshop: (oude hoofd, oude sub of None) -> (groepsnaam, 'eigen' = oude sub blijft, '' = geen sub, tekst = die sub)
_GROEPEN = {
    ("studieboeken", "spiritualiteit"): ("Spiritualiteit en esoterie", "eigen"), ("studieboeken", "esoterie"): ("Spiritualiteit en esoterie", "eigen"),
    ("hobby", "astrologie"): ("Spiritualiteit en esoterie", "eigen"),
    ("geschiedenis", None): ("Geschiedenis", "eigen"), ("studieboeken", "geschiedenis"): ("Geschiedenis", ""),
    ("kinderboeken", None): ("Kinder- en jeugdboeken", "Kinderboeken"), ("jeugdroman", None): ("Kinder- en jeugdboeken", "Jeugdroman"),
    ("studieboeken", "management"): ("Bedrijf en management", "eigen"), ("studieboeken", "marketing"): ("Bedrijf en management", "eigen"),
    ("studieboeken", "psychologie"): ("Mens en maatschappij", "eigen"), ("studieboeken", "filosofie"): ("Mens en maatschappij", "eigen"),
    ("studieboeken", "sociologie"): ("Mens en maatschappij", "eigen"), ("studieboeken", "seksualiteit"): ("Mens en maatschappij", "eigen"),
    ("studieboeken", "communicatie"): ("Mens en maatschappij", "eigen"),
    ("studieboeken", "religie"): ("Religie", ""), ("studieboeken", "theologie"): ("Religie", ""),
}
_OUDE_HOOFDLABEL = {"overig diverse": "overig", "toneel": "toneel cabaret muziek"}
_OUDE_TOPO = ['afrika', 'amerika', 'antarctica', 'australië', 'azië', 'belgië', 'benelux', 'brabant', 'brazilië', 'bulgarije', 'canada', 'china', 'curacao', 'denemarken', 'drenthe', 'duitsland', 'egypte', 'engeland', 'europa', 'finland', 'flevoland', 'frankrijk', 'friesland', 'gelderland', 'griekenland', 'groenland', 'groningen', 'hongarije', 'ierland', 'india', 'indië/indonesië', 'israël', 'italië', 'japan', 'joegoslavie', 'limburg', 'mexico', 'midden-oosten', 'nederland', 'nederlandse antillen', 'nieuw-zeeland', 'noord-holland', 'noordpool', 'noorwegen', 'oostenrijk', 'overijssel', 'polen', 'portugal', 'rusland', 'scandinavie', 'schotland', 'spanje', 'thailand', 'tibet', 'tsjechie', 'turkije', 'utrecht', 'wales', 'wereld', 'zeeland', 'zuid-amerika', 'zuid-holland', 'zuidpool', 'zweden', 'zwitserland']
_OUDE_SUBS = [(h, s) for (h, s) in SUB if (h, s) != ("topografie", "china")] + [("topografie", x) for x in _OUDE_TOPO]


GROEP_NAAR_NIEUW = {
    "Spiritualiteit en esoterie": ("Esoterie en spiritualiteit", None), "Geschiedenis": ("Geschiedenis", None),
    "Kinder- en jeugdboeken": ("Kinder- en jeugdboeken", None), "Bedrijf en management": ("Politiek, economie en recht", "Management en organisatie"),
    "Mens en maatschappij": ("Psychologie en maatschappij", None), "Religie": ("Religie en theologie", None),
}


def oude_paden(slugify):
    """{oud pad: (nieuw hoofdlabel, nieuw sublabel of None)} voor alle oude categoriepagina's van de webshop, inclusief die zonder boeken."""
    out = {}

    def oud_pad(c1, c2):
        group = _GROEPEN.get((c1, c2)) if c2 else _GROEPEN.get((c1, None))
        if group is None and c2:
            group = None
        label = _OUDE_HOOFDLABEL.get(c1, c1)
        sub = c2 or None
        if group:
            label = group[0]
            sub = None if group[1] == "" else (c2 if group[1] == "eigen" else group[1])
        return f"/categorie/{slugify(label)}/" + (f"{slugify(sub)}/" if sub else "")

    for c1 in MAIN:
        group = _GROEPEN.get((c1, None))
        if group:   # kinderboeken/jeugdroman/geschiedenis: de oude hoofdcategorie was zelf een groep of een sub van een groep
            if group[1] not in ("eigen", ""):
                out[f"/categorie/{slugify(group[0])}/{slugify(group[1])}/"] = nieuw_label_paar(c1, "")
            continue
        out[oud_pad(c1, None)] = nieuw_label_paar(c1, "")
    for c1, c2 in _OUDE_SUBS:
        out[oud_pad(c1, c2)] = nieuw_label_paar(c1, c2)
        # ook het pad zoals het vóór de samenvoeging van groepen was (hoofd/sub), voor oude links en zoekresultaten
        out.setdefault(f"/categorie/{slugify(_OUDE_HOOFDLABEL.get(c1, c1))}/{slugify(c2)}/", nieuw_label_paar(c1, c2))
    for label, target in GROEP_NAAR_NIEUW.items():   # de hoofdpagina van een samengevoegde groep
        out[f"/categorie/{slugify(label)}/"] = target
    return out
