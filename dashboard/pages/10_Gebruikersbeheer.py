"""
pages/10_Gebruikersbeheer.py — Gebruikers beheren: aanmaken, aanpassen, verwijderen,
en per gebruiker zien wanneer ze laatst inlogden en hoeveel boeken ze hebben
toegevoegd/aangepast (voor salarisdoeleinden).

Rechten:
- Beheerder ziet alle wachtwoorden, mag nieuwe gebruikers toevoegen, en mag
  elke gebruiker bewerken/verwijderen.
- Gebruiker ziet alleen het eigen wachtwoord (andere wachtwoorden tonen als
  ********), kan geen nieuwe gebruikers toevoegen, en kan alleen het eigen
  account bewerken (geen verwijderknop).
"""

from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st

from common import (
    render_logo,
    require_login,
    get_users_with_stats,
    get_books_added_log,
    get_todo_extras,
    _get_secret,
    add_todo_extra,
    update_todo_extra,
    delete_todo_extra,
    create_user,
    update_user,
    delete_user,
    format_datetime_nl,
    na,
)
from i18n import LANGUAGES, t, tdf

st.set_page_config(page_title="Gebruikersbeheer", page_icon="🔑", layout="wide")
render_logo(Path(__file__).parent.parent / "assets" / "logo_mail.png")
current_user = require_login()
st.title(t('🔑 Gebruikersbeheer'))

is_admin = (current_user is None) or (current_user.get("role") == "beheerder")
my_short_name = current_user["short_name"] if current_user else None

users = get_users_with_stats()

st.subheader(t('Overzicht'))
if users:
    df = pd.DataFrame(users)
    df["last_login_at"] = df["last_login_at"].apply(format_datetime_nl)
    df["last_location"] = df["last_location"].apply(na)
    df["email"] = df["email"].apply(na)
    df["language"] = df["language"].apply(lambda v: LANGUAGES.get(v or "nl", v))

    # Wachtwoord afschermen: beheerder ziet alles, gebruiker alleen het eigen wachtwoord
    def _mask_password(row):
        if is_admin or row["short_name"] == my_short_name:
            return na(row["password_plain"])
        return "********"

    df["password_plain"] = df.apply(_mask_password, axis=1)

    df = df.rename(
        columns={
            "full_name": "Volledige naam",
            "short_name": "Korte naam",
            "email": "E-mailadres",
            "password_plain": "Wachtwoord",
            "role": "Rol",
            "language": "Taal",
            "last_location": "Laatste locatie",
            "last_login_at": "Laatst ingelogd",
            "aantal_toegevoegd": "Ingevoerd",
            "aantal_toegevoegd_7d": "Laatste 7 dagen",
        }
    )[
        [
            "Volledige naam",
            "Korte naam",
            "E-mailadres",
            "Wachtwoord",
            "Rol",
            "Taal",
            "Laatst ingelogd",
            "Laatste locatie",
            "Ingevoerd",
            "Laatste 7 dagen",
        ]
    ]
    if not is_admin:   # privacy: alleen de beheerder ziet de aantallen
        df = df.drop(columns=["Ingevoerd", "Laatste 7 dagen"])
    st.dataframe(tdf(df), width="stretch")
else:
    st.info(t('Nog geen gebruikers aangemaakt.'))

st.divider()

if is_admin:
    with st.expander(t('➕ Nieuwe gebruiker toevoegen')):
        with st.form("new_user_form"):
            new_full_name = st.text_input(t('Volledige naam'))
            new_short_name = st.text_input(t('Korte naam (= gebruikersnaam om in te loggen)'))
            new_email = st.text_input(t('E-mailadres'))
            new_password = st.text_input(t('Wachtwoord'), type="password")
            new_language = st.selectbox(t('Taal'), list(LANGUAGES), format_func=lambda v: LANGUAGES[v], key="new_user_language")
            submitted = st.form_submit_button(t('Toevoegen'))
            if submitted:
                if not new_full_name or not new_short_name or not new_password:
                    st.error(t('Volledige naam, korte naam en wachtwoord zijn verplicht.'))
                else:
                    try:
                        create_user(new_full_name, new_short_name.strip(), new_email, new_password, language=new_language)
                        st.success(t("Gebruiker '{0}' toegevoegd.", new_full_name))
                        st.rerun()
                    except Exception as e:
                        st.error(t('Kon gebruiker niet toevoegen (bestaat de korte naam al?): {0}', e))

if users:
    if is_admin:
        editable_users = users
    else:
        editable_users = [u for u in users if u["short_name"] == my_short_name]

    if editable_users:
        with st.expander(t("✏️ Gebruiker bewerken of verwijderen") if is_admin else t("✏️ Gebruiker bewerken")):
            user_options = {f"{u['full_name']} ({u['short_name']})": u for u in editable_users}
            chosen_label = st.selectbox(t('Kies een gebruiker'), list(user_options.keys()), key="edit_user_select")
            chosen_user = user_options[chosen_label]

            with st.form(f"edit_user_form_{chosen_user['id']}"):
                edit_full_name = st.text_input(t('Volledige naam'), value=chosen_user["full_name"])
                edit_short_name = st.text_input(t('Korte naam'), value=chosen_user["short_name"])
                edit_email = st.text_input(t('E-mailadres'), value=chosen_user["email"] or "")
                edit_password = st.text_input(
                    t('Wachtwoord (klik het oogje om te tonen; pas aan om te wijzigen)'),
                    value=chosen_user.get("password_plain") or "",
                    type="password",
                )
                _lang_now = chosen_user.get("language") or "nl"
                edit_language = st.selectbox(
                    t('Taal'),
                    list(LANGUAGES),
                    index=list(LANGUAGES).index(_lang_now) if _lang_now in LANGUAGES else 0,
                    format_func=lambda v: LANGUAGES[v],
                    key=f"edit_user_language_{chosen_user['id']}",
                )
                if is_admin:
                    ROLE_OPTIONS = ["gebruiker", "beheerder"]
                    current_role = chosen_user.get("role") or "gebruiker"
                    role_index = ROLE_OPTIONS.index(current_role) if current_role in ROLE_OPTIONS else 0
                    edit_role = st.selectbox(t('Rol'), ROLE_OPTIONS, index=role_index)
                else:
                    edit_role = chosen_user.get("role") or "gebruiker"
                    st.text_input(t('Rol'), value=edit_role, disabled=True)
                if is_admin:
                    col_save, col_delete = st.columns(2)
                    with col_save:
                        save_clicked = st.form_submit_button(t('Opslaan'), type="primary")
                    with col_delete:
                        delete_clicked = st.form_submit_button(t('Verwijderen'), type="secondary")
                else:
                    save_clicked = st.form_submit_button(t('Opslaan'), type="primary")
                    delete_clicked = False

            if save_clicked:
                update_user(
                    chosen_user["id"],
                    edit_full_name,
                    edit_short_name.strip(),
                    edit_email,
                    new_password=edit_password if edit_password else None,
                    role=edit_role if is_admin else None,
                    language=edit_language,
                )
                st.success(t('Opgeslagen.'))
                st.rerun()

            if delete_clicked:
                delete_user(chosen_user["id"])
                st.success(t("Gebruiker '{0}' verwijderd.", chosen_user['full_name']))
                st.rerun()


# ---------- Boeken toegevoegd: ieders eigen grafiek (niemand ziet die van een ander) ----------
my_user = next((u for u in users if u["short_name"] == my_short_name), None) if users else None
if my_user or (is_admin and users):
    st.divider()
    st.subheader(t('Boeken toegevoegd'))
    periode = st.radio(t('Per'), ["Dag", "Week", "Maand"], horizontal=True, key="added_period", format_func=t)

    log_rows = get_books_added_log()
    log_df = pd.DataFrame([{"user": r["user_short_name"], "tijdstip": r["tijdstip"]} for r in log_rows], columns=["user", "tijdstip"])
    log_df["tijdstip"] = pd.to_datetime(log_df["tijdstip"])

    nu = pd.Timestamp.now(tz="Europe/Amsterdam").tz_localize(None).normalize()
    if periode == "Dag":
        freq, aantal = "D", 30
        start = nu - pd.Timedelta(days=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.normalize()
        toelichting = "laatste 30 dagen"
    elif periode == "Week":
        freq, aantal = "W-MON", 12
        start = (nu - pd.Timedelta(days=nu.weekday())) - pd.Timedelta(weeks=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.normalize() - pd.to_timedelta(log_df["tijdstip"].dt.weekday, unit="D")
        toelichting = "laatste 12 weken (per maandag)"
    else:
        freq, aantal = "MS", 12
        start = nu.replace(day=1) - pd.DateOffset(months=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.to_period("M").dt.to_timestamp()
        toelichting = "laatste 12 maanden"
    index = pd.date_range(start, nu, freq="D" if periode == "Dag" else ("7D" if periode == "Week" else "MS"))
    if is_admin:
        _blues = ["#0B3C8C", "#83C9FF", "#1F77D0", "#4FA3E8", "#06245A", "#A9D8FF", "#2E5E9E", "#5BB4F0"]
        st.caption(t('Aantal toegevoegde boeken per gebruiker, {0}. Alleen de beheerder ziet deze grafiek.', toelichting))
        _cols = {}
        # iedereen die ooit iets heeft ingevoerd, ook oud-gebruikers; wie nooit invoert (zoals Lem) blijft weg
        _full_lc = {u["short_name"]: (u.get("full_name") or "").lower() for u in users}
        _inputters = sorted((x for x in log_df["user"].dropna().unique()
                             if (_full_lc.get(x) or str(x)).lower().split(" ")[0] != "lem"), key=str.lower)  # Lem is hoster, geen invoerder
        for u in _inputters:
            mine = log_df[log_df["user"] == u]
            _cols[u] = mine.groupby("periode").size().reindex(index, fill_value=0)
        _df = pd.DataFrame(_cols, index=index)
        if _df.empty or not len(_df.columns):
            st.info(t('Nog geen boeken toegevoegd.'))
            _inputters = []
        else:
            # vaste kleur per persoon (op voornaam in de gebruikerslijst); anderen krijgen de overige tinten
            _vast = {"bart": "#83C9FF", "lem": "#0B3C8C", "spike": "#1F77D0", "jules": "#4FA3E8"}
            _by_full = {u["short_name"]: (u.get("full_name") or "").lower() for u in users}
            _vrij = [c for c in _blues if c not in _vast.values()]
            _kleuren = []
            for c in _df.columns:
                _eerste = (_by_full.get(c) or c).lower().split(" ")[0]
                _kleuren.append(_vast.get(_eerste) or (_vrij.pop(0) if _vrij else "#7F7F7F"))
            st.line_chart(_df, height=260, color=_kleuren)
        _tot = ", ".join(f"{u}: {int(_df[u].sum())}" for u in _inputters)
        if _inputters:
            st.caption(t('Totaal in deze periode') + ": " + _tot)
    else:
        st.caption(t('Aantal toegevoegde boeken, {0}. Alleen jij kan deze grafiek zien.', toelichting))
        for u in [my_user]:
            mine = log_df[log_df["user"] == u["short_name"]]
            counts = mine.groupby("periode").size().reindex(index, fill_value=0)
            totaal = int(counts.sum())
            st.markdown(t('**{0}** ({1}) — {2} in deze periode', u['full_name'], u['short_name'], totaal))
            st.line_chart(counts.rename("Boeken"), height=220, color="#83C9FF")


# ---------- Stokken achter de deur: handmatige taken voor de dagelijkse to-do-mail ----------
import datetime as _dt

st.divider()
st.subheader(t('Stokken achter de deur'))
st.write(
    t('Elke ochtend om 7:15 krijgt de beheerder een e-mail met taken die op die dag gedaan moeten worden. Een aantal taken liggen vast, zoals pakjes inpakken. Maar soms zijn er taken die het ook waard zijn om de beheerder op het hart te drukken. Dat zijn de "stokken achter de deur" die je hier kunt toevoegen.')
)
_flash = st.session_state.pop("todo_extra_flash", None)
if _flash:
    st.success(_flash)

_vandaag = _dt.datetime.now(ZoneInfo("Europe/Amsterdam")).date()
_dagen = ["ma", "di", "wo", "do", "vr", "za", "zo"]
with st.form("todo_extra_form", clear_on_submit=True):
    c1, c2 = st.columns([1, 4])
    with c1:
        extra_date = st.date_input(t('Datum'), value=_vandaag + _dt.timedelta(days=1), min_value=_vandaag, format="DD-MM-YYYY")
    with c2:
        extra_text = st.text_input(t('Taak (een korte regel)'), max_chars=200)
    if st.form_submit_button(t('Toevoegen')):
        if not extra_text.strip():
            st.error(t('Vul een tekst in.'))
        else:
            add_todo_extra(extra_date, extra_text, my_short_name)
            st.session_state["todo_extra_flash"] = t('Toegevoegd voor {0} {1}.', t(_dagen[extra_date.weekday()]), extra_date.strftime('%d-%m-%Y'))
            st.rerun()

_extras = get_todo_extras()
if _extras:
    st.caption(t('Klaar om meegestuurd te worden, eerstvolgende bovenaan. Na het versturen verdwijnt een taak vanzelf uit de lijst.'))
    for e in _extras:
        d = e["due_date"]
        _edit_key = f"edit_extra_{e['id']}"
        if st.session_state.get(_edit_key):
            with st.form(f"edit_extra_form_{e['id']}"):
                f1, f2 = st.columns([1, 4])
                new_date = f1.date_input(t('Datum'), value=d, format="DD-MM-YYYY")
                new_text = f2.text_input(t('Taak (een korte regel)'), value=e["text"], max_chars=200)
                b1, b2, _ = st.columns([1, 1, 6])
                save = b1.form_submit_button(t('Opslaan'), type="primary")
                cancel = b2.form_submit_button(t('Annuleren'))
            if save:
                if not new_text.strip():
                    st.error(t('Vul een tekst in.'))
                else:
                    update_todo_extra(e["id"], new_date, new_text)
                    st.session_state.pop(_edit_key, None)
                    st.rerun()
            if cancel:
                st.session_state.pop(_edit_key, None)
                st.rerun()
            continue
        c1, c2, c3, c4 = st.columns([2, 10, 1, 1])
        c1.write(f"{t(_dagen[d.weekday()])} {d.strftime('%d-%m-%Y')}" + (t(" (gaat mee met de eerstvolgende mail)") if d < _vandaag else ""))
        c2.write(e["text"])
        if c3.button("✏️", key=f"btn_edit_extra_{e['id']}", help=t('Wijzigen')):
            st.session_state[_edit_key] = True
            st.rerun()
        if c4.button("🗑️", key=f"del_extra_{e['id']}", help=t('Verwijderen')):
            delete_todo_extra(e["id"])
            st.rerun()
else:
    st.info(t('Er staan geen taken klaar.'))


# ---------- Meldingen nieuwe kaarten (aanmeldingen van bezoekers) ----------

if is_admin:
    import hashlib
    import json
    import requests
    from datetime import datetime

    st.divider()
    st.subheader(t('📧 Meldingen nieuwe kaarten'))
    st.caption(t('Bezoekers van kaarten.severein.nl die een mail willen bij nieuwe kaarten van een plaats. De adressen staan op de server van severein.nl (niet in de database hierboven). Je kunt de plaats en het vinkje "ook plaatsen vlakbij" aanpassen, of een adres wissen. Wissen kan niet ongedaan worden gemaakt.'))

    _key = (_get_secret("WEBSHOP_DATA_KEY") or "").strip()
    _base = ((_get_secret("WEBSHOP_BASE_URL") or "https://severein.nl").strip()).rstrip("/")
    if not _key:
        st.info(t('Om de aanmeldingen te kunnen tonen is de sleutel nodig: zet in de secrets van Streamlit WEBSHOP_DATA_KEY (dezelfde waarde als het geheim WEBSHOP_DATA_KEY in GitHub).'))
    else:
        _tok = hashlib.sha256(("melding|" + _key).encode()).hexdigest()

        def _melding_call(actie, **extra):
            r = requests.post(_base + "/melding.php", data={"t": _tok, "a": actie, **extra}, timeout=30)
            d = r.json()
            if not d.get("ok"):
                raise RuntimeError("melding.php gaf geen ok")
            return d

        def _tijd(ts):
            return datetime.fromtimestamp(int(ts), ZoneInfo("Europe/Amsterdam")).strftime("%d-%m-%Y %H:%M") if ts else ""

        try:
            _rijen = _melding_call("lijst")["rijen"]
        except Exception:
            _rijen = None
            st.warning(t('De aanmeldingen konden niet worden opgehaald. Staat melding.php al op de server (webshop full run), en klopt WEBSHOP_DATA_KEY in de Streamlit-secrets?'))

        if _rijen is not None:
            if not _rijen:
                st.info(t('Er zijn nog geen aanmeldingen.'))
            else:
                _n_bev = sum(1 for r in _rijen if r["bevestigd_op"])
                st.write(t('{0} aanmeldingen, waarvan {1} bevestigd.', len(_rijen), _n_bev))
                _df = pd.DataFrame([{
                    "Wissen": False,
                    "E-mail": r["email"],
                    "Plaats": r["plaats"],
                    "Ook plaatsen vlakbij": bool(r["omgeving"]),
                    "Status": "bevestigd" if r["bevestigd_op"] else "wacht op bevestiging",
                    "Aangemeld": _tijd(r["aangemeld_op"]),
                    "Laatste mail": _tijd(r["laatste_mail"]),
                    "id": r["id"],
                } for r in _rijen])
                _bewerkt = st.data_editor(
                    _df, hide_index=True, width="stretch", key="meldingen_editor",
                    disabled=["E-mail", "Status", "Aangemeld", "Laatste mail", "id"],
                    column_config={"id": None},
                )
                _wis = [int(r["id"]) for _, r in _bewerkt.iterrows() if r["Wissen"]]
                _wijzig = []
                for (_, o), (_, n) in zip(_df.iterrows(), _bewerkt.iterrows()):
                    if not n["Wissen"] and (str(n["Plaats"]).strip() != o["Plaats"] or bool(n["Ook plaatsen vlakbij"]) != bool(o["Ook plaatsen vlakbij"])):
                        _wijzig.append({"id": int(n["id"]), "plaats": str(n["Plaats"]).strip(), "omgeving": bool(n["Ook plaatsen vlakbij"])})
                _ok_wis = True
                if _wis:
                    _ok_wis = st.checkbox(t('Ja, wis {0} adres(sen) definitief; dit kan niet ongedaan worden gemaakt.', len(_wis)), key="meldingen_wis_ok")
                if st.button(t('Wijzigingen opslaan'), type="primary", key="meldingen_opslaan", disabled=not (_wis or _wijzig) or not _ok_wis):
                    try:
                        _d = _melding_call("opslaan", wijzig=json.dumps(_wijzig), wis=json.dumps(_wis))
                        st.toast(t('Opgeslagen: {0} gewijzigd, {1} gewist, {2} niet gelukt.', _d["gewijzigd"], _d["gewist"], _d["fouten"]))
                        st.rerun()
                    except Exception:
                        st.error(t('Opslaan is niet gelukt. Probeer het nog eens.'))
