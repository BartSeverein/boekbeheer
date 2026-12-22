"""
categories.py — Boekwinkeltjes-categorieën (nieuwe indeling, december 2026): 21 hoofdcategorieën, elk met subcategorieën.

CATEGORY1_OPTIONS = lijst van (waarde, label); CATEGORY2_OPTIONS = {waarde van categorie 1: [(waarde, label), ...]}.
'waarde' is wat naar de API en de database gaat, 'label' wat de gebruiker ziet. Bij Boekwinkeltjes zijn de waarden de cijfers
van de nieuwe indeling (hoofd 1-21, sub 101-258). Moet de API in plaats daarvan de namen krijgen, zet dan
API_WAARDE = "naam" (en laat de boeken die al in de database staan door de sync opnieuw binnenkomen).
"""

API_WAARDE = "id"   # "id": cijfers van Boekwinkeltjes (standaard); "naam": de Nederlandse naam

_HOOFD = [
    (13, 'Biografieën en memoires'),
    (12, 'Esoterie en spiritualiteit'),
    (14, 'Eten, drinken en gezondheid'),
    (20, 'Fantasy, SF en horror'),
    (10, 'Filosofie'),
    (2, 'Geschiedenis'),
    (11, 'Hobby, sport en lifestyle'),
    (3, 'Kinder- en jeugdboeken'),
    (5, 'Kunst, architectuur en fotografie'),
    (1, 'Literatuur en romans'),
    (17, 'Muziek, film en theater'),
    (19, 'Natuur, dieren en tuin'),
    (21, 'Overig en non-boek'),
    (15, 'Politiek, economie en recht'),
    (16, 'Poëzie'),
    (6, 'Psychologie en maatschappij'),
    (9, 'Reizen en topografie'),
    (4, 'Religie en theologie'),
    (8, 'Spanning'),
    (18, 'Strips, cartoons en humor'),
    (7, 'Wetenschap, studie, taal en naslag'),
]

_SUB = {
    13: [
        (213, 'Film, theater en podium'),
        (214, 'Filosofen en denkers'),
        (209, 'Historische figuren'),
        (210, 'Kunstenaars en musici'),
        (215, 'Ondernemers en economie'),
        (208, 'Schrijvers'),
        (212, 'Sport'),
        (211, 'Waargebeurde verhalen en memoires'),
    ],
    12: [
        (207, 'Antroposofie'),
        (206, 'Astrologie'),
        (202, 'Esoterie algemeen'),
        (204, 'Meditatie en yoga'),
        (205, 'New age, occultisme en parapsychologie'),
        (203, 'Spiritualiteit'),
    ],
    14: [
        (218, 'Alternatieve geneeswijzen'),
        (220, 'Dieet en vegetarisch'),
        (217, 'Gezondheid'),
        (219, 'Keukens van de wereld'),
        (216, 'Kookboeken'),
        (221, 'Seksualiteit en relaties'),
        (222, 'Wijn, bier en dranken'),
    ],
    20: [
        (249, 'Fantasy'),
        (251, 'Horror'),
        (250, 'Science fiction'),
    ],
    10: [
        (189, 'Ethiek en praktische filosofie'),
        (184, 'Filosofie algemeen'),
        (186, 'Geschiedenis van de filosofie'),
        (187, 'Kennisleer en theoretische filosofie'),
        (185, 'Oosterse filosofie'),
        (188, 'Sociale en cultuurfilosofie'),
    ],
    2: [
        (115, 'Cultuur- en sociale geschiedenis'),
        (111, 'Geschiedenis algemeen'),
        (117, 'Koloniale en niet-westerse geschiedenis'),
        (121, 'Koningshuizen'),
        (118, 'Middeleeuwen'),
        (113, 'Moderne geschiedenis (vanaf 1870)'),
        (114, 'Nederlandse geschiedenis'),
        (119, 'Nieuwe tijd (1500-1870)'),
        (112, 'Oorlog en vrede'),
        (116, 'Oudheid en archeologie'),
        (120, 'Politieke geschiedenis'),
    ],
    11: [
        (196, "Auto's, motoren en treinen"),
        (200, 'Balsporten en voetbal'),
        (194, 'Buiten-, water- en vechtsport'),
        (195, 'Denksport, spellen en puzzels'),
        (201, 'Fietsen'),
        (198, 'Foto, film en muziek als hobby'),
        (192, 'Handwerken, creatief en doe-het-zelf'),
        (193, 'Lifestyle, mode en wonen'),
        (197, 'Luchtvaart en scheepvaart'),
        (191, 'Sport algemeen en sportverhalen'),
        (199, 'Verzamelen'),
        (190, 'Vrije tijd algemeen'),
    ],
    3: [
        (125, '10 tot 12 jaar'),
        (126, '7 tot 9 jaar'),
        (124, 'Informatieve kinderboeken'),
        (127, 'Jeugd 13+ en young adult'),
        (122, 'Kinderboeken algemeen'),
        (130, 'Leren lezen'),
        (128, 'Peuter- en kleuterboeken'),
        (123, 'Prentenboeken'),
        (129, 'Sprookjes, verhalen en versjes'),
    ],
    5: [
        (148, 'Antiek'),
        (143, 'Architectuur'),
        (141, 'Beeldende kunst'),
        (146, 'Design en toegepaste kunst'),
        (142, 'Fotografie en fotoboeken'),
        (144, 'Kunstgeschiedenis en theorie'),
        (147, 'Kunsttechnieken'),
        (145, 'Tentoonstellingscatalogi en musea'),
    ],
    1: [
        (103, 'Essays en literaire non-fictie'),
        (107, 'Historische romans'),
        (109, 'Klassieken en bloemlezingen'),
        (101, 'Nederlandse en Vlaamse literatuur'),
        (105, 'Over literatuur en schrijvers'),
        (104, 'Populaire romans'),
        (108, 'Romantiek'),
        (110, 'Sprookjes, sagen en legenden'),
        (106, 'Streek- en familieromans'),
        (102, 'Vertaalde literatuur'),
    ],
    17: [
        (237, 'Bladmuziek'),
        (233, 'Film en televisie'),
        (236, 'Klassieke muziek'),
        (231, 'Muziek algemeen en geschiedenis'),
        (235, 'Muziekinstrumenten'),
        (234, 'Populaire muziek'),
        (232, 'Theater en dans'),
    ],
    19: [
        (247, 'Dieren'),
        (246, 'Huisdieren'),
        (244, 'Natuur algemeen en natuurgidsen'),
        (243, 'Planten en bloemen'),
        (245, 'Tuinieren'),
        (248, 'Vogels'),
    ],
    21: [
        (255, "Agenda's, kalenders en kaarten"),
        (254, 'Cadeauboeken'),
        (256, 'Cd-rom, dvd en video'),
        (253, 'Luisterboeken en audio'),
        (252, 'Non-fictie algemeen'),
        (258, 'Spellen en speelgoed'),
        (257, 'Tijdschriften en kranten'),
    ],
    15: [
        (225, 'Economie'),
        (228, 'Geld en beleggen'),
        (224, 'Management en organisatie'),
        (227, 'Marketing en communicatie'),
        (226, 'Politiek en bestuur'),
        (223, 'Recht'),
    ],
    16: [
        (229, 'Dichtbundels'),
        (230, 'Gedichten populair'),
    ],
    6: [
        (155, 'Antropologie en multiculturele samenleving'),
        (158, 'Arbeids- en organisatiepsychologie'),
        (152, 'Klinische psychologie en therapie'),
        (151, 'Onderwijs en pedagogiek'),
        (157, 'Ontwikkelings- en sociale psychologie'),
        (150, 'Psychologie algemeen'),
        (156, 'Samenleving: emancipatie, jeugd en senioren'),
        (149, 'Sociologie en sociale wetenschappen'),
        (154, 'Welzijn, relaties en rouw'),
        (153, 'Zwangerschap en opvoeding'),
    ],
    9: [
        (182, 'Kaarten en atlassen'),
        (183, 'Landen en volken'),
        (178, 'Nederland: steden en streken'),
        (179, 'Reisgidsen'),
        (180, 'Reisverhalen'),
        (181, 'Wandel- en fietsgidsen'),
    ],
    4: [
        (134, 'Bijbels en bijbelwetenschap'),
        (132, 'Geloofsopbouw, pastoraat en mystiek'),
        (133, 'Godsdienstfilosofie en ethiek'),
        (139, 'Islam'),
        (138, 'Jodendom'),
        (136, 'Kerk- en gebedenboeken, religieuze poëzie'),
        (135, 'Kerkgeschiedenis'),
        (137, 'Oosterse religies'),
        (140, 'Overige religies en humanistiek'),
        (131, 'Theologie algemeen'),
    ],
    8: [
        (174, 'Detectives'),
        (173, 'Literaire thrillers'),
        (175, 'Oorlogs- en verzetsromans'),
        (176, 'Spionage en avontuur'),
        (172, 'Thrillers'),
        (177, 'True crime'),
    ],
    18: [
        (239, 'Cartoons en humor'),
        (240, 'Graphic novels en strips voor volwassenen'),
        (242, 'Historische en informatieve strips'),
        (238, 'Strips algemeen'),
        (241, 'Strips voor kinderen'),
    ],
    7: [
        (166, 'Aardwetenschappen en geografie'),
        (167, 'Biologie en evolutie'),
        (162, 'Exacte wetenschappen algemeen'),
        (160, 'Geneeskunde en gezondheidszorg'),
        (169, 'Informatica'),
        (164, 'Landbouw en milieu'),
        (168, 'Natuurkunde en sterrenkunde'),
        (171, 'Scheikunde'),
        (159, 'Schoolboeken en educatief'),
        (161, 'Taal en taalkunde'),
        (165, 'Techniek'),
        (170, 'Wiskunde en statistiek'),
        (163, 'Woordenboeken en naslagwerken'),
    ],
}



def _waarde(nummer, naam):
    return str(nummer) if API_WAARDE == "id" else naam


CATEGORY1_OPTIONS = [(_waarde(h, l), l) for h, l in _HOOFD]
CATEGORY2_OPTIONS = {
    _waarde(h, l): [("", "Maak uw keuze")] + [(_waarde(v, sl), sl) for v, sl in _SUB[h]]
    for h, l in _HOOFD
}

# Waarde van een subcategorie -> waarde van zijn hoofdcategorie (voor het herkennen van een categorie aan een subject)
SUB_PARENT = {value: c1 for c1, opts in CATEGORY2_OPTIONS.items() for value, _ in opts if value}
STANDAARD_CATEGORIE1 = _waarde(21, "Overig en non-boek")   # voor boeken zonder categorie


def category1_label_for_value(value):
    for v, label in CATEGORY1_OPTIONS:
        if v == value:
            return label
    return value


def category2_label_for_value(category1_value, value):
    for v, label in CATEGORY2_OPTIONS.get(category1_value, []):
        if v == value:
            return label
    return value


def label_for_stored_value(value):
    """Nederlands label bij een opgeslagen categoriewaarde (hoofd of sub); onbekende (oude) waarden blijven zoals ze zijn."""
    if not isinstance(value, str) or not value.strip():
        return value
    v = value.strip()
    for c1, label in CATEGORY1_OPTIONS:
        if c1 == v:
            return label
    for opts in CATEGORY2_OPTIONS.values():
        for c2, label in opts:
            if c2 == v and v:
                return label
    return value


# Engelse vertaling per label, voor het zoeken naar ISBNdb-subjects (die zijn doorgaans Engelstalig) en voor de Engelse weergave.
# Onbekende labels vallen terug op zichzelf.
ENGLISH_TRANSLATIONS = {

    'Biografieën en memoires': 'biographies and memoirs',
    'Esoterie en spiritualiteit': 'esotericism and spirituality',
    'Eten, drinken en gezondheid': 'food, drink and health',
    'Fantasy, SF en horror': 'fantasy, sci-fi and horror',
    'Filosofie': 'philosophy',
    'Geschiedenis': 'history',
    'Hobby, sport en lifestyle': 'hobbies, sports and lifestyle',
    'Kinder- en jeugdboeken': "children's and young adult books",
    'Kunst, architectuur en fotografie': 'art, architecture and photography',
    'Literatuur en romans': 'literature and novels',
    'Muziek, film en theater': 'music, film and theatre',
    'Natuur, dieren en tuin': 'nature, animals and garden',
    'Overig en non-boek': 'other and non-book',
    'Poëzie': 'poetry',
    'Politiek, economie en recht': 'politics, economics and law',
    'Psychologie en maatschappij': 'psychology and society',
    'Reizen en topografie': 'travel and topography',
    'Religie en theologie': 'religion and theology',
    'Spanning': 'thrillers and suspense',
    'Strips, cartoons en humor': 'comics, cartoons and humour',
    'Wetenschap, studie, taal en naslag': 'science, study, language and reference',
    'Film, theater en podium': 'film, theatre and stage',
    'Filosofen en denkers': 'philosophers and thinkers',
    'Historische figuren': 'historical figures',
    'Kunstenaars en musici': 'artists and musicians',
    'Ondernemers en economie': 'entrepreneurs and economics',
    'Schrijvers': 'writers',
    'Sport': 'sports',
    'Waargebeurde verhalen en memoires': 'true stories and memoirs',
    'Antroposofie': 'anthroposophy',
    'Astrologie': 'astrology',
    'Esoterie algemeen': 'esotericism general',
    'Meditatie en yoga': 'meditation and yoga',
    'New age, occultisme en parapsychologie': 'new age, occultism and parapsychology',
    'Spiritualiteit': 'spirituality',
    'Alternatieve geneeswijzen': 'alternative medicine',
    'Dieet en vegetarisch': 'diet and vegetarian',
    'Gezondheid': 'health',
    'Keukens van de wereld': 'world cuisines',
    'Kookboeken': 'cookbooks',
    'Seksualiteit en relaties': 'sexuality and relationships',
    'Wijn, bier en dranken': 'wine, beer and drinks',
    'Fantasy': 'fantasy',
    'Horror': 'horror',
    'Science fiction': 'science fiction',
    'Ethiek en praktische filosofie': 'ethics and practical philosophy',
    'Filosofie algemeen': 'philosophy general',
    'Geschiedenis van de filosofie': 'history of philosophy',
    'Kennisleer en theoretische filosofie': 'epistemology and theoretical philosophy',
    'Oosterse filosofie': 'eastern philosophy',
    'Sociale en cultuurfilosofie': 'social and cultural philosophy',
    'Cultuur- en sociale geschiedenis': 'cultural and social history',
    'Geschiedenis algemeen': 'history general',
    'Koloniale en niet-westerse geschiedenis': 'colonial and non-western history',
    'Koningshuizen': 'royal houses',
    'Middeleeuwen': 'middle ages',
    'Moderne geschiedenis (vanaf 1870)': 'modern history (since 1870)',
    'Nederlandse geschiedenis': 'dutch history',
    'Nieuwe tijd (1500-1870)': 'early modern history (1500-1870)',
    'Oorlog en vrede': 'war and peace',
    'Oudheid en archeologie': 'antiquity and archaeology',
    'Politieke geschiedenis': 'political history',
    "Auto's, motoren en treinen": 'cars, motorcycles and trains',
    'Balsporten en voetbal': 'ball sports and football',
    'Buiten-, water- en vechtsport': 'outdoor, water and combat sports',
    'Denksport, spellen en puzzels': 'mind sports, games and puzzles',
    'Fietsen': 'cycling',
    'Foto, film en muziek als hobby': 'photo, film and music as a hobby',
    'Handwerken, creatief en doe-het-zelf': 'crafts, creative and DIY',
    'Lifestyle, mode en wonen': 'lifestyle, fashion and living',
    'Luchtvaart en scheepvaart': 'aviation and shipping',
    'Sport algemeen en sportverhalen': 'sports general and sports stories',
    'Verzamelen': 'collecting',
    'Vrije tijd algemeen': 'leisure general',
    '10 tot 12 jaar': 'ages 10 to 12',
    '7 tot 9 jaar': 'ages 7 to 9',
    'Informatieve kinderboeken': "informative children's books",
    'Jeugd 13+ en young adult': 'youth 13+ and young adult',
    'Kinderboeken algemeen': "children's books general",
    'Leren lezen': 'learning to read',
    'Peuter- en kleuterboeken': 'toddler and preschool books',
    'Prentenboeken': 'picture books',
    'Sprookjes, verhalen en versjes': 'fairy tales, stories and rhymes',
    'Antiek': 'antiques',
    'Architectuur': 'architecture',
    'Beeldende kunst': 'visual arts',
    'Design en toegepaste kunst': 'design and applied arts',
    'Fotografie en fotoboeken': 'photography and photo books',
    'Kunstgeschiedenis en theorie': 'art history and theory',
    'Kunsttechnieken': 'art techniques',
    'Tentoonstellingscatalogi en musea': 'exhibition catalogues and museums',
    'Essays en literaire non-fictie': 'essays and literary non-fiction',
    'Historische romans': 'historical novels',
    'Klassieken en bloemlezingen': 'classics and anthologies',
    'Nederlandse en Vlaamse literatuur': 'dutch and flemish literature',
    'Over literatuur en schrijvers': 'about literature and writers',
    'Populaire romans': 'popular novels',
    'Romantiek': 'romance',
    'Sprookjes, sagen en legenden': 'fairy tales, sagas and legends',
    'Streek- en familieromans': 'regional and family novels',
    'Vertaalde literatuur': 'translated literature',
    'Bladmuziek': 'sheet music',
    'Film en televisie': 'film and television',
    'Klassieke muziek': 'classical music',
    'Muziek algemeen en geschiedenis': 'music general and history',
    'Muziekinstrumenten': 'musical instruments',
    'Populaire muziek': 'popular music',
    'Theater en dans': 'theatre and dance',
    'Dieren': 'animals',
    'Huisdieren': 'pets',
    'Natuur algemeen en natuurgidsen': 'nature general and nature guides',
    'Planten en bloemen': 'plants and flowers',
    'Tuinieren': 'gardening',
    'Vogels': 'birds',
    "Agenda's, kalenders en kaarten": 'diaries, calendars and cards',
    'Cadeauboeken': 'gift books',
    'Cd-rom, dvd en video': 'cd-rom, dvd and video',
    'Luisterboeken en audio': 'audiobooks and audio',
    'Non-fictie algemeen': 'non-fiction general',
    'Spellen en speelgoed': 'games and toys',
    'Tijdschriften en kranten': 'magazines and newspapers',
    'Dichtbundels': 'poetry collections',
    'Gedichten populair': 'popular poems',
    'Economie': 'economics',
    'Geld en beleggen': 'money and investing',
    'Management en organisatie': 'management and organisation',
    'Marketing en communicatie': 'marketing and communication',
    'Politiek en bestuur': 'politics and government',
    'Recht': 'law',
    'Antropologie en multiculturele samenleving': 'anthropology and multicultural society',
    'Arbeids- en organisatiepsychologie': 'occupational and organisational psychology',
    'Klinische psychologie en therapie': 'clinical psychology and therapy',
    'Onderwijs en pedagogiek': 'education and pedagogy',
    'Ontwikkelings- en sociale psychologie': 'developmental and social psychology',
    'Psychologie algemeen': 'psychology general',
    'Samenleving: emancipatie, jeugd en senioren': 'society: emancipation, youth and seniors',
    'Sociologie en sociale wetenschappen': 'sociology and social sciences',
    'Welzijn, relaties en rouw': 'wellbeing, relationships and grief',
    'Zwangerschap en opvoeding': 'pregnancy and parenting',
    'Kaarten en atlassen': 'maps and atlases',
    'Landen en volken': 'countries and peoples',
    'Nederland: steden en streken': 'netherlands: cities and regions',
    'Reisgidsen': 'travel guides',
    'Reisverhalen': 'travel stories',
    'Wandel- en fietsgidsen': 'walking and cycling guides',
    'Bijbels en bijbelwetenschap': 'bibles and biblical studies',
    'Geloofsopbouw, pastoraat en mystiek': 'faith building, pastoral care and mysticism',
    'Godsdienstfilosofie en ethiek': 'philosophy of religion and ethics',
    'Islam': 'islam',
    'Jodendom': 'judaism',
    'Kerk- en gebedenboeken, religieuze poëzie': 'church and prayer books, religious poetry',
    'Kerkgeschiedenis': 'church history',
    'Oosterse religies': 'eastern religions',
    'Overige religies en humanistiek': 'other religions and humanism',
    'Theologie algemeen': 'theology general',
    'Detectives': 'detective fiction',
    'Literaire thrillers': 'literary thrillers',
    'Oorlogs- en verzetsromans': 'war and resistance novels',
    'Spionage en avontuur': 'espionage and adventure',
    'Thrillers': 'thrillers',
    'True crime': 'true crime',
    'Cartoons en humor': 'cartoons and humour',
    'Graphic novels en strips voor volwassenen': 'graphic novels and comics for adults',
    'Historische en informatieve strips': 'historical and informative comics',
    'Strips algemeen': 'comics general',
    'Strips voor kinderen': 'comics for children',
    'Aardwetenschappen en geografie': 'earth sciences and geography',
    'Biologie en evolutie': 'biology and evolution',
    'Exacte wetenschappen algemeen': 'exact sciences general',
    'Geneeskunde en gezondheidszorg': 'medicine and healthcare',
    'Informatica': 'computer science',
    'Landbouw en milieu': 'agriculture and environment',
    'Natuurkunde en sterrenkunde': 'physics and astronomy',
    'Scheikunde': 'chemistry',
    'Schoolboeken en educatief': 'school books and educational',
    'Taal en taalkunde': 'language and linguistics',
    'Techniek': 'technology',
    'Wiskunde en statistiek': 'mathematics and statistics',
    'Woordenboeken en naslagwerken': 'dictionaries and reference works',
}


def english_translation(label):
    """Geeft de Engelse vertaling van een categorielabel, of het label zelf als die onbekend is."""
    return ENGLISH_TRANSLATIONS.get(label, label)
