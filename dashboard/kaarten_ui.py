"""
kaarten_ui.py — Het invulformulier voor een ansichtkaart, gedeeld door Nieuwe kaart en Kaartdetails.
"""

import streamlit as st

import kaarten_db as K


def _pas_voorstel_toe(prefix, voorkant, achterkant=None):
    """Knopactie: leest de voorkant en zet titel, provincie en plaats als voorstel in het formulier (uitgever en overige tekst alleen als hint)."""
    ss = st.session_state
    melding_sleutel = f"{prefix}_voorstel_melding"
    try:
        import kaarten_ocr
        themas_alle = K.get_themas()
        res = kaarten_ocr.lees_voorkant(K.verklein_scan(voorkant), K.get_provincies(), themas_alle,
                                        achterkant=K.verklein_scan(achterkant) if achterkant else None, perioden=K.get_perioden())
    except Exception as exc:
        ss[melding_sleutel] = ("fout", str(exc))
        return
    titel = res["onderschrift"]
    plaats = res["plaats"]
    if plaats and (not titel or plaats.lower() not in titel.lower()):
        titel = f"{plaats}, {titel}" if titel else plaats   # zelfde vorm als het voorbeeld in het formulier: Ede, Hoogstraat
    if titel:
        ss[f"{prefix}_titel"] = titel

    # Provincie: staat de plaats al in je lijst, dan telt die provincie; staat de naam in meer provincies, dan wint de keuze van Claude
    # als die daar bij hoort. Is de plaats nieuw, dan is de gok van Claude het voorstel.
    delen = []
    prov = None
    if plaats:
        bekend_in = K.provincies_voor_plaats(plaats)
        if len(bekend_in) == 1:
            prov = bekend_in[0]
        elif len(bekend_in) > 1:
            prov = res["provincie"] if res["provincie"] in bekend_in else None
            delen.append(f"Er zijn meer plaatsen met de naam {plaats} ({', '.join(bekend_in)}): controleer de provincie.")
        else:
            prov = res["provincie"]
            if res["ambigu"]:
                delen.append(f"Er zijn meer plaatsen met de naam {plaats}: controleer de provincie.")
            elif prov:
                delen.append(f"{plaats} staat nog niet in je lijst; de provincie is een voorstel.")
    if prov:
        ss[f"{prefix}_provincie"] = prov
        bekend = {n.lower(): n for _, n in K.get_plaatsen(prov)}
        ss[f"{prefix}_plaats_{prov}"] = bekend.get(plaats.lower(), plaats)
    elif plaats:
        delen.append(f"Plaats '{plaats}' gevonden, maar de provincie is niet zeker: kies die zelf.")

    if res["themas"]:
        ss[f"{prefix}_themas"] = [t for t in res["themas"] if t in themas_alle]
        delen.append("Thema's gezien op de afbeelding: " + ", ".join(res["themas"]))
    for veld in ("beschreven", "gelopen"):
        if res[veld] is not None:
            ss[f"{prefix}_{veld}"] = res[veld]
    if res["beschreven"] is not None or res["gelopen"] is not None:
        delen.append("Achterkant: " + ", ".join(
            x for x in (("beschreven" if res["beschreven"] else "onbeschreven") if res["beschreven"] is not None else "",
                        ("gelopen" if res["gelopen"] else "niet gelopen") if res["gelopen"] is not None else "") if x))
    # Periode (alleen een voorstel, en alleen als er nog geen jaartal is ingevuld: dan volgt de periode het jaartal).
    # Een achterkant zonder deelstreep is altijd van voor 1904; anders geldt de schatting van Claude.
    if not ss.get(f"{prefix}_jaar"):
        periode = res["periode"]
        reden = res["periode_reden"]
        if res["deelstreep"] is False:
            periode = next((p for p in K.get_perioden() if "1904" in p and p.lower().startswith("voor")), periode)
            reden = "geen deelstreep op de achterkant"
        if periode:
            ss[f"{prefix}_periode_0"] = periode
            delen.append(f"Periode geschat: {periode}" + (f" ({reden})" if reden else "") + ". Dit is een schatting.")
    if res["datum"]:
        delen.append(f"Datum of poststempel op de kaart: {res['datum']} (het jaar van uitgave kan ouder zijn, dat vul ik niet in)")
    if not titel:
        delen.append("Geen tekst gevonden die als titel kan dienen.")
    if res["uitgever"]:   # in het vrije veld 'nieuwe uitgever'; een uitgever die al bestaat (zelfde naam en plaats) wordt bij het opslaan hergebruikt
        ss[f"{prefix}_uitgever_nieuw"] = res["uitgever"]
        delen.append(f"Uitgever ingevuld in het vrije veld: {res['uitgever']}")
    if res["overig"]:   # overige leesbare tekst komt in Opmerking (zonder punt aan het eind); staat er al een opmerking, dan eronder
        tekst = res["overig"].rstrip(". ")
        bestaand = (ss.get(f"{prefix}_opmerking") or "").strip()
        ss[f"{prefix}_opmerking"] = tekst if not bestaand else (bestaand if tekst in bestaand else f"{bestaand}\n{tekst}")
        delen.append("Overige tekst ingevuld bij Opmerking.")
    ss[melding_sleutel] = ("ok", "Voorstel ingevuld, controleer het voordat je opslaat." + ("  \n" + "  \n".join(delen) if delen else ""))


def voorstel_knop(prefix, voorkant, achterkant=None):
    """Knop 'Titel en plaats voorstellen' boven het formulier. 'voorkant' (en eventueel 'achterkant') zijn de bytes van de scans; None als die er nog niet zijn."""
    st.button("✨ Voorstel van Claude", key=f"{prefix}_voorstel_knop", disabled=not voorkant,
              on_click=_pas_voorstel_toe, args=(prefix, voorkant, achterkant),
              help="Claude leest de tekst op de voor- en achterkant en kijkt naar de afbeelding; titel, plaats, provincie en thema's worden als voorstel ingevuld.")
    melding = st.session_state.pop(f"{prefix}_voorstel_melding", None)
    if melding:
        (st.error if melding[0] == "fout" else st.info)(melding[1])


def velden_formulier(prefix, kaart=None):
    """
    Tekent de velden van een kaart. 'kaart' is None (nieuwe kaart) of de rij uit get_kaart().
    Geeft (velden, themas, fout) terug; 'fout' is None of een tekst die vertelt wat er nog mist.
    De widgets hebben sleutels met 'prefix' ervoor, zodat twee kaarten elkaar niet storen.

    Snelheid: het formulier bestaat uit drie 'fragmenten'. Kies je een provincie, een uitgever of vul je een prijs in, dan wordt alleen
    dat deel opnieuw getekend en niet de hele pagina (die dan opnieuw de kaart, de scans en de lijsten zou ophalen). De waarden worden
    daarna uit st.session_state gelezen, dus ze zijn er ook bij de knop 'Opslaan'.
    """
    kaart = kaart or {}
    ss = st.session_state

    def key(naam):
        return f"{prefix}_{naam}"

    onbekend = "(onbekend)"

    # ---- deel 1: titel, provincie, plaats, thema's ----
    @st.fragment
    def _deel_plaats():
        st.text_input("Titel", value=kaart.get("titel") or "", key=key("titel"), placeholder="bijvoorbeeld: Ede, Hoogstraat")
        provincies = K.get_provincies()
        prov_opties = [""] + provincies
        prov_start = kaart.get("provincie") if kaart.get("provincie") in provincies else ""
        provincie = st.selectbox("Provincie", prov_opties, index=prov_opties.index(prov_start), key=key("provincie"),
                                 format_func=lambda p: p or "(kies een provincie)")
        if provincie:
            plaatsen = K.get_plaatsen(provincie)
            namen = [n for _, n in plaatsen]
            start_naam = next((n for i, n in plaatsen if i == kaart.get("plaats_id")), None)
            opties = [""] + namen
            # Per provincie een eigen sleutel: wissel je van provincie, dan begint de plaatsenlijst weer leeg.
            plaats_naam = st.selectbox("Plaats", opties, index=opties.index(start_naam) if start_naam else 0,
                                       key=key(f"plaats_{provincie}"), accept_new_options=True,
                                       format_func=lambda n: n or "(kies of typ een plaats)")
            if plaats_naam and plaats_naam.strip().lower() not in {n.lower() for n in namen}:
                st.caption(f"'{plaats_naam.strip()}' is nieuw en wordt bij het opslaan toegevoegd aan {provincie} (tenzij het een bekende schrijfwijze is).")
        else:
            st.selectbox("Plaats", ["(eerst een provincie kiezen)"], disabled=True, key=key("plaats_leeg"))
        themas_alle = K.get_themas()
        st.multiselect("Thema's", themas_alle, default=[t for t in kaart.get("themas", []) if t in themas_alle],
                       key=key("themas"), placeholder="Kies één of meer thema's", help="Het eerste thema dat je kiest is het hoofdthema.")

    # ---- deel 2: uitgever (een lange lijst; staat apart zodat de rest er niet op wacht) ----
    @st.fragment
    def _deel_uitgever():
        uitgevers = K.get_uitgevers()
        ulabels = [onbekend] + [l for _, l in uitgevers]   # teksten als keuzes: sneller dan duizenden ids met een omzetfunctie
        ustart = next((l for i, l in uitgevers if i == kaart.get("uitgever_id")), onbekend)
        st.selectbox("Uitgever (kies uit de lijst)", ulabels, index=ulabels.index(ustart), key=key("uitgever_tekst"))
        st.text_input("Of vul hier een nieuwe uitgever in (laat leeg om de keuze hierboven te gebruiken; vorm: naam ; plaats)",
                      value="", key=key("uitgever_nieuw"), placeholder="bijvoorbeeld: Van Leer & Co ; Amsterdam")

    # ---- deel 3: jaar, periode, vinkjes, kleur, prijs, voorraad, opmerking ----
    @st.fragment
    def _deel_rest():
        col_j, col_p = st.columns(2)
        jaar = col_j.number_input("Jaartal van uitgave", min_value=1800, max_value=2100, step=1,
                                  value=kaart.get("jaar_uitgave"), key=key("jaar"))
        perioden = [""] + K.get_perioden()
        p_start = kaart.get("periode") or K.periode_voor_jaar(int(jaar) if jaar else None) or ""
        col_p.selectbox("Periode", perioden, index=perioden.index(p_start) if p_start in perioden else 0,
                        key=key(f"periode_{jaar or 0}"), format_func=lambda p: p or "(onbekend)",
                        help="Volgt het jaartal zodra je dat invult; je kunt het ook zelf kiezen.")
        col1, col2, col3 = st.columns(3)
        col1.checkbox("Beschreven", value=kaart.get("beschreven", True), key=key("beschreven"))
        col2.checkbox("Gelopen", value=kaart.get("gelopen", True), key=key("gelopen"))
        col3.checkbox("Stempeldoordruk", value=kaart.get("stempeldoordruk", False), key=key("stempel"))
        kleur_start = kaart.get("kleur") if kaart.get("kleur") in K.KLEUREN else K.KLEUREN[0]   # zwart/wit is de standaard
        st.radio("Kleur?", K.KLEUREN, index=K.KLEUREN.index(kleur_start), horizontal=True, key=key("kleur"))
        col_pr, col_v = st.columns(2)
        col_pr.number_input("Prijs (€)", min_value=0.0, step=0.25, format="%.2f",
                            value=float(kaart["prijs"]) if kaart.get("prijs") is not None else 0.0, key=key("prijs"))
        col_v.number_input("Voorraad", min_value=0, step=1, value=int(kaart.get("amount", 1)), key=key("amount"))
        st.text_area("Opmerking", value=kaart.get("opmerking") or "", key=key("opmerking"), height=80)

    _deel_plaats()
    _deel_uitgever()
    _deel_rest()

    # ---- waarden uit de widgets lezen ----
    titel = ss.get(key("titel")) or ""
    provincie = ss.get(key("provincie")) or None
    plaats_naam = ss.get(key(f"plaats_{provincie}")) if provincie else None
    themas = list(ss.get(key("themas")) or [])
    uid_per_label = {l: i for i, l in K.get_uitgevers()}
    uitgever_id = uid_per_label.get(ss.get(key("uitgever_tekst")))
    uitgever_nieuw = (ss.get(key("uitgever_nieuw")) or "").strip()
    jaar = ss.get(key("jaar"))
    periode = ss.get(key(f"periode_{jaar or 0}"))
    prijs = float(ss.get(key("prijs")) or 0.0)

    fout = None
    if prijs <= 0:   # provincie en plaats zijn niet verplicht: een kaart (klederdracht bijvoorbeeld) hoeft niet plaatsgebonden te zijn
        fout = "Vul een prijs in."

    velden = {
        "titel": titel.strip() or None, "provincie": provincie, "plaats_id": None, "_plaats_naam": (plaats_naam or "").strip() or None,
        "uitgever_id": uitgever_id, "_uitgever_nieuw": uitgever_nieuw or None,
        "periode": periode or None, "jaar_uitgave": int(jaar) if jaar else None,
        "beschreven": bool(ss.get(key("beschreven"), kaart.get("beschreven", True))),
        "gelopen": bool(ss.get(key("gelopen"), kaart.get("gelopen", True))),
        "stempeldoordruk": bool(ss.get(key("stempel"), kaart.get("stempeldoordruk", False))),
        "kleur": ss.get(key("kleur")) or K.KLEUREN[0], "prijs": prijs or None, "amount": int(ss.get(key("amount"), kaart.get("amount", 1)) or 0),
        "locatie": None, "opmerking": (ss.get(key("opmerking")) or "").strip() or None,
    }
    return velden, themas, fout
