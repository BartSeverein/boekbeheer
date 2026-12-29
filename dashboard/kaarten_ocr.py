"""
kaarten_ocr.py — Leest de gedrukte tekst op de voorkant van een ansichtkaart (onderschrift, plaats) met Claude en geeft een voorstel terug.

Het resultaat is alleen een voorstel: het formulier vult het in, jij controleert het voordat je opslaat.
De sleutel staat in de Streamlit-instellingen als ANTHROPIC_API_KEY (nooit in de code of in een chat).
"""

import base64
import json
import os
import re

import requests
import streamlit as st

MODEL = "claude-haiku-5-5"   # het kleinste model: ruim voldoende om een onderschrift te lezen en het goedkoopst
API_URL = "https://api.anthropic.com/v1/messages"


def sleutel_ophalen():
    """De sleutel uit de Streamlit-instellingen (of de omgeving); None als hij ontbreekt."""
    return _sleutel()


def _sleutel():
    try:
        if "ANTHROPIC_API_KEY" in st.secrets:
            return st.secrets["ANTHROPIC_API_KEY"]
    except Exception:
        pass
    return os.environ.get("ANTHROPIC_API_KEY")


def _lees_json(tekst):
    """Haalt het JSON-object uit het antwoord, ook als er een toelichting omheen staat, in een codeblok of met een komma te veel."""
    a, b = tekst.find("{"), tekst.rfind("}")
    if a < 0 or b <= a:
        return None
    stuk = tekst[a:b + 1]
    for poging in (stuk, re.sub(r",\s*([}\]])", r"\1", stuk)):
        try:
            data = json.loads(poging)
        except ValueError:
            continue
        if isinstance(data, dict):
            return data
    return None


_KLEIN = {"aan", "bij", "de", "den", "der", "het", "in", "op", "ten", "ter", "van", "te", "en", "'t", "'s"}


def _plaatsnaam_hoofdletters(naam):
    """FRANEKER en dalfsen worden Franeker en Dalfsen; 'aan den Rijn' houdt kleine woordjes (behalve vooraan), een naam met al
    een mengsel van hoofd- en kleine letters (Den Haag, IJsselmuiden) blijft zoals Claude hem schreef, met alleen de eerste letter groot."""
    if naam.isupper() or naam.islower():
        delen = naam.lower().split(" ")
        naam = " ".join(
            (d if (i > 0 and d in _KLEIN) else "-".join((x[:2].upper() + x[2:]) if x.startswith("ij") else (x[:1].upper() + x[1:]) for x in d.split("-")))
            for i, d in enumerate(delen))
    return (naam[:2].upper() + naam[2:]) if naam.startswith("ij") else (naam[:1].upper() + naam[1:])


def lees_voorkant(jpeg, provincies, themas=(), achterkant=None, perioden=(), sleutel=None, plaatsen=()):
    """
    jpeg = de voorkant als JPEG-bytes (liefst al verkleind); achterkant = de achterkant op dezelfde manier, of None. Geeft een dict terug met de sleutels
    onderschrift, plaats, provincie, ambigu, themas, uitgever, datum, beschreven, gelopen, deelstreep, periode, periode_reden, overig; wat niet te lezen is, is None (themas: een lijst, mogelijk leeg). Gooit RuntimeError bij een fout die je kunt tonen.
    """
    sleutel = sleutel or _sleutel()   # vanuit een achtergrondtaak is st.secrets niet bruikbaar: dan wordt de sleutel meegegeven
    if not sleutel:
        raise RuntimeError("De sleutel ANTHROPIC_API_KEY ontbreekt in de Streamlit-instellingen (Settings, Secrets).")

    if plaatsen:
        per_prov = {}
        for prov, naam in plaatsen:
            per_prov.setdefault(prov, []).append(naam)
        lijst = "\n".join(f"{prov}: {'; '.join(namen)}" for prov, namen in per_prov.items())
        plaatsvraag = (
            '- "plaats_gelezen": de plaatsnaam zoals die op de kaart staat, in gewone hoofdletters en kleine letters, of null;\n'
            '- "plaats": de plaats van de kaart, UITSLUITEND een naam uit de lijst hieronder, precies zo geschreven. Staat de plaats niet in de lijst, '
            "dan null (verzin of kies geen andere plaats);\n"
            f'- "provincie": de provincie van die plaats uit de lijst, een van {json.dumps(provincies, ensure_ascii=False)}. Komt de naam in meer provincies voor, '
            "kies dan de meest waarschijnlijke (rekening houdend met straatnamen, kerken, enzovoort); is er geen plaats, dan null;\n"
            '- "ambigu": true als de plaatsnaam in meer dan één provincie in de lijst voorkomt, anders false;\n'
        )
    else:
        plaatsvraag = (
            '- "plaats": de plaatsnaam zoals die op de kaart staat, in gewone hoofdletters en kleine letters;\n'
            f'- "provincie": de provincie waar die plaats volgens jou het meest waarschijnlijk ligt, een van {json.dumps(provincies, ensure_ascii=False)}; is er geen plaats, dan null;\n'
            '- "ambigu": true als er in Nederland meerdere plaatsen met die naam zijn, anders false;\n'
        )
    vraag = (
        "Dit is een oude Nederlandse ansichtkaart: eerst de voorkant, daarna (als die er is) de achterkant. Lees de gedrukte tekst (onderschrift, plaatsnaam, uitgever) en kijk naar de afbeelding. "
        "Antwoord uitsluitend met JSON met precies deze sleutels:\n"
        '- "onderschrift": de gedrukte beschrijving van de afbeelding, in gewone Nederlandse spelling (niet in kapitalen en niet alles in kleine letters): de eerste letter een hoofdletter en ook alle eigennamen met een hoofdletter, zoals straatnamen, plaatsnamen, gebouwen, personen en rivieren (bijvoorbeeld "Gezicht op de Hoogstraat" of "Kerk te Heerjansdam"), '
        "zonder plaatsnaam als die los staat, zonder uitgever en zonder kaartnummer;\n"
        + plaatsvraag +
        f'- "themas": een lijst met hoogstens drie thema\'s uit {json.dumps(list(themas), ensure_ascii=False)} die duidelijk op de afbeelding te zien zijn '
        "(bijvoorbeeld een bus, trein, molen, kerk, schip of klederdracht); kies alleen wat je werkelijk ziet, anders een lege lijst;\n"
        '- "uitgever": de gedrukte uitgever (op de voor- of achterkant) of null;\n'
        '- "datum": een datum of jaartal uit een poststempel of handgeschreven tekst op de achterkant, of null;\n'
        '- "beschreven": true als er een handgeschreven bericht op de achterkant staat, false als de achterkant onbeschreven is, null als je de achterkant niet hebt;\n'
        '- "gelopen": true als er een postzegel of poststempel op zit, false als niet, null als je de achterkant niet hebt;\n'
        '- "deelstreep": true als de achterkant verdeeld is: links vrije ruimte voor een bericht, rechts streepjes of lijnen om het adres in te vullen, '
        'met in het midden een scheiding. Die scheiding is een lijn, maar ook verticaal gedrukte tekst (meestal de uitgever, vaak met een nummer) telt als scheiding. '
        'Het belangrijkste kenmerk zijn de streepjes of lijnen voor het adres aan de rechterkant. '
        'false als de achterkant niet zo verdeeld is: geen adresstreepjes aan de rechterhelft met een scheiding in het midden, '
        'maar bijvoorbeeld een geheel blanco achterkant of alleen een adresruimte over de volle breedte; '
        'null als je de achterkant niet hebt of het niet kunt zien;\n'
        f'- "periode": je schatting van de periode waarin de kaart is uitgegeven, een van {json.dumps(list(perioden), ensure_ascii=False)}. '
        "Regels: een achterkant zonder verdeling (geen deelstreep) betekent altijd de periode voor 1904. Staat er een datum of poststempel op, "
        "dan is de kaart op of vóór dat jaar uitgegeven. Verder schat je op wat je ziet en kent: drukwijze (collotype, fotokaart, kleurendruk), "
        "kleding, auto's en andere voertuigen, bebouwing, lettertype, postzegel en indeling van de achterkant. Kun je het niet redelijk schatten, dan null;\n"
        '- "periode_reden": een korte zin (hoogstens twaalf woorden) waarom je die periode kiest, of null;\n'
        '- "overig": andere leesbare tekst, kort, of null.\n'
        "Verzin niets. Is iets niet leesbaar of er niet, gebruik dan null. Geen toelichting buiten de JSON."
        + (f"\n\nLijst met toegestane plaatsen, per provincie (gescheiden door puntkomma's):\n{lijst}" if plaatsen else "")
    )
    def plaatje(data):
        return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": base64.b64encode(data).decode("ascii")}}

    inhoud = [{"type": "text", "text": "Voorkant:"}, plaatje(jpeg)]
    if achterkant:
        inhoud += [{"type": "text", "text": "Achterkant:"}, plaatje(achterkant)]
    inhoud.append({"type": "text", "text": vraag})
    body = {
        "model": MODEL,
        "max_tokens": 6000,
        "thinking": {"type": "disabled"},   # anders kan het denken alle tokens opmaken en blijft het antwoord leeg
        "messages": [{"role": "user", "content": inhoud}],
    }
    try:
        r = requests.post(API_URL, json=body, timeout=60,
                          headers={"x-api-key": sleutel, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    except requests.RequestException as exc:
        raise RuntimeError(f"Geen verbinding met Claude: {exc}") from exc
    if r.status_code != 200:
        try:
            detail = r.json().get("error", {}).get("message", r.text[:200])
        except Exception:
            detail = r.text[:200]
        raise RuntimeError(f"Claude gaf een fout ({r.status_code}): {detail}")

    antwoord = r.json()
    tekst = "".join(b.get("text", "") for b in antwoord.get("content", []) if b.get("type") == "text")
    data = _lees_json(tekst)
    if data is None:
        uittreksel = re.sub(r"\s+", " ", tekst).strip()[:300] or "(leeg antwoord)"
        raise RuntimeError(f"Het antwoord van Claude was niet te lezen (stop: {antwoord.get('stop_reason')}). Begin van het antwoord: {uittreksel}")

    def schoon(v):
        v = re.sub(r"\s+", " ", v).strip() if isinstance(v, str) else None
        return v or None

    resultaat = {k: schoon(data.get(k)) for k in ("onderschrift", "plaats", "provincie", "uitgever", "datum", "periode_reden", "overig", "plaats_gelezen")}
    resultaat["plaats_niet_in_lijst"] = None
    resultaat["ambigu"] = bool(data.get("ambigu"))
    gevraagde_perioden = {p.lower(): p for p in perioden}
    gekozen = data.get("periode")
    resultaat["periode"] = gevraagde_perioden.get(gekozen.strip().lower()) if isinstance(gekozen, str) else None
    for k in ("beschreven", "gelopen", "deelstreep"):
        resultaat[k] = data.get(k) if isinstance(data.get(k), bool) and achterkant else None
    gevraagd = {t.lower(): t for t in themas}
    gezien = data.get("themas") if isinstance(data.get("themas"), list) else []
    resultaat["themas"] = [gevraagd[t.lower()] for t in gezien if isinstance(t, str) and t.lower() in gevraagd][:3]
    o = resultaat["onderschrift"]
    if o:
        if o.isupper():
            o = o.title()   # HOOGSTRAAT -> Hoogstraat (kapitalen zijn nooit de bedoeling)
        resultaat["onderschrift"] = o[0].upper() + o[1:]   # in ieder geval de eerste letter een hoofdletter
    if plaatsen:
        # De plaats moet uit je lijst komen: wat niet in de lijst staat, wordt niet als plaats gebruikt (wel onthouden voor een melding).
        gelezen = resultaat.get("plaats_gelezen") or resultaat["plaats"]
        keuze = (resultaat["plaats"] or "").lower()
        passend = [(pv, nm) for pv, nm in plaatsen if nm.lower() == keuze]
        if passend:
            pv_keuze = (resultaat["provincie"] or "").lower()
            gekozen_paar = next((x for x in passend if x[0].lower() == pv_keuze), passend[0] if len(passend) == 1 else None)
            resultaat["plaats"] = passend[0][1]
            resultaat["provincie"] = gekozen_paar[0] if gekozen_paar else None
            resultaat["ambigu"] = len({pv for pv, _ in passend}) > 1
        else:
            resultaat["plaats"], resultaat["provincie"] = None, None
            if gelezen:
                resultaat["plaats_niet_in_lijst"] = _plaatsnaam_hoofdletters(gelezen)
    elif resultaat["plaats"]:
        resultaat["plaats"] = _plaatsnaam_hoofdletters(resultaat["plaats"])
    resultaat["provincie"] = next((p for p in provincies if resultaat["provincie"] and p.lower() == resultaat["provincie"].lower()), None)
    return resultaat
