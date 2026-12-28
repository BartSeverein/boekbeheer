"""
common.py — Gedeelde functies voor alle dashboard-pagina's (app.py + pages/*.py).
"""

import os
import time
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg2
import requests
import streamlit as st
from dotenv import load_dotenv

load_dotenv()  # leest .env, ook als die in de bovenliggende (project)map staat

AMSTERDAM_TZ = ZoneInfo("Europe/Amsterdam")


import base64
import datetime as dt
import hashlib
import json
import os
import random
import re
import secrets
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from difflib import SequenceMatcher
from html.parser import HTMLParser
from zoneinfo import ZoneInfo

import pandas as pd
import psycopg2
import psycopg2.extras
import requests
import streamlit as st
from dotenv import load_dotenv

from categories import CATEGORY1_OPTIONS, CATEGORY2_OPTIONS, SUB_PARENT
from i18n import t
import cover_check

load_dotenv()  # leest .env, ook als die in de bovenliggende (project)map staat

AMSTERDAM_TZ = ZoneInfo("Europe/Amsterdam")


def na(value):
    """Toont 'N.v.t.' voor None/NaN; anders de waarde zelf ongewijzigd."""
    if value is None:
        return "N.v.t."
    try:
        if pd.isna(value):
            return "N.v.t."
    except (TypeError, ValueError):
        pass
    return value


def _dict_connect():
    """Verbinding die rijen als dict teruggeeft (handig voor tabellen met veel kolommen)."""
    return psycopg2.connect(get_db_url(), cursor_factory=psycopg2.extras.RealDictCursor)


# ---------- Authenticatie ----------

def _hash_password(password, salt=None):
    if salt is None:
        salt = secrets.token_hex(16)
    digest = hashlib.sha256((salt + password).encode("utf-8")).hexdigest()
    return digest, salt


def get_user_count():
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM app_users")
            return cur.fetchone()[0]
    finally:
        conn.close()


_LANGUAGE_COLUMN_OK = False


def ensure_language_column():
    """Zorgt (eenmalig per sessie van de server) dat app_users de kolom 'language' heeft; 'nl' of 'en'."""
    global _LANGUAGE_COLUMN_OK
    if _LANGUAGE_COLUMN_OK:
        return
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("ALTER TABLE app_users ADD COLUMN IF NOT EXISTS language TEXT DEFAULT 'nl'")
        conn.commit()
        _LANGUAGE_COLUMN_OK = True
    finally:
        conn.close()


def _get_user_by_short_name(short_name):
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT * FROM app_users WHERE short_name = %(s)s AND is_active = TRUE",
                {"s": short_name},
            )
            return cur.fetchone()
    finally:
        conn.close()


def _attempt_login(short_name, password):
    user = _get_user_by_short_name(short_name)
    if not user:
        return None
    digest, _ = _hash_password(password, user["password_salt"])
    if digest != user["password_hash"]:
        return None
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE app_users SET last_login_at = now() WHERE id = %(id)s", {"id": user["id"]}
            )
        conn.commit()
    finally:
        conn.close()
    return dict(user)


def update_last_seen(short_name):
    if not short_name or short_name == "onbekend":
        return
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE app_users SET last_seen_at = now() WHERE short_name = %(s)s", {"s": short_name}
            )
        conn.commit()
    finally:
        conn.close()


def get_active_users(exclude_short_name, window_minutes=5):
    """Korte namen van andere gebruikers die de afgelopen 'window_minutes' nog een pagina laadden."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT short_name FROM app_users
                WHERE short_name != %(exclude)s
                  AND last_seen_at IS NOT NULL
                  AND last_seen_at > now() - (%(minutes)s || ' minutes')::interval
                ORDER BY short_name
                """,
                {"exclude": exclude_short_name or "", "minutes": window_minutes},
            )
            return [row[0] for row in cur.fetchall()]
    finally:
        conn.close()


def _join_dutch_list(names):
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    return ", ".join(names[:-1]) + t(" en ") + names[-1]



# ---------- Ingelogd blijven (cookie) ----------

AUTH_COOKIE = "bb_auth"
AUTH_COOKIE_DAYS = 30


def _cookie_key(user):
    """Sleutel per gebruiker, afgeleid van het opgeslagen wachtwoord: een wachtwoordwijziging maakt alle cookies ongeldig."""
    return (str(user["password_hash"]) + str(user["password_salt"])).encode("utf-8")


def _make_auth_token(user):
    import hmac
    expires = int(time.time()) + AUTH_COOKIE_DAYS * 86400
    msg = f"{user['id']}.{expires}"
    sig = hmac.new(_cookie_key(user), msg.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{msg}.{sig}"


def _get_user_by_id(user_id):
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT * FROM app_users WHERE id = %(i)s AND is_active = TRUE", {"i": user_id})
            return cur.fetchone()
    finally:
        conn.close()


def _user_from_cookie():
    """Geeft de gebruiker terug als de browser een geldige 'ingelogd blijven'-cookie meestuurt, anders None."""
    import hmac
    try:
        token = st.context.cookies.get(AUTH_COOKIE)
        if not token:
            return None
        user_id, expires, sig = token.split(".")
        if int(expires) < time.time():
            return None
        user = _get_user_by_id(int(user_id))
        if not user:
            return None
        expected = hmac.new(_cookie_key(user), f"{user_id}.{expires}".encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(expected, sig):
            return None
        return dict(user)
    except Exception:
        return None


def _write_cookie_js(value, max_age):
    """Zet of verwijdert de cookie in de browser (via een onzichtbaar stukje JavaScript)."""
    try:
        import streamlit.components.v1 as components
        components.html(
            "<script>try{var d=window.parent.document;"
            f"d.cookie='{AUTH_COOKIE}={value}; max-age={max_age}; path=/; SameSite=Lax'"
            "+(window.parent.location.protocol==='https:'?'; Secure':'');}catch(e){}</script>",
            height=0,
        )
    except Exception:
        pass


def require_login():
    """
    Toont een inlogscherm als er nog niemand is ingelogd (of nog geen gebruikers
    bestaan — dan mag iedereen erbij, tot de eerste gebruiker is aangemaakt via
    Gebruikersbeheer). Geeft de ingelogde gebruiker (dict) terug, of None in de
    opstartfase zonder gebruikers.
    """
    if not st.session_state.get("user") and not st.session_state.get("_uitgelogd"):
        cookie_user = _user_from_cookie()
        if cookie_user:
            st.session_state["user"] = cookie_user

    if st.session_state.get("user"):
        user = st.session_state["user"]
        # 'Laatst gezien' en 'Ook ingelogd' hoeven niet bij elke klik: elke databasevraag kost een nieuwe verbinding (een kwart tot een
        # halve seconde). Eens per minuut is genoeg, want 'actief' betekent hier de laatste vijf minuten.
        if time.time() - st.session_state.get("_gezien_om", 0) > 60:
            update_last_seen(user["short_name"])
            st.session_state["_actief_anderen"] = get_active_users(user["short_name"])
            st.session_state["_gezien_om"] = time.time()
        if st.session_state.pop("_zet_cookie", False):
            _write_cookie_js(_make_auth_token(user), AUTH_COOKIE_DAYS * 86400)
        with st.sidebar:
            st.caption(t("Ingelogd als **{0}**", user['full_name']))
            other_active = st.session_state.get("_actief_anderen") or []
            if other_active:
                st.caption(t("Ook ingelogd: {0}", _join_dutch_list(other_active)))
            if st.button(t("Uitloggen"), key="logout_button"):
                del st.session_state["user"]
                st.session_state["_uitgelogd"] = True
                st.rerun()
            if user.get("role") == "beheerder":
                st.caption(f"Streamlit {st.__version__}")
        return user

    if get_user_count() == 0:
        st.info(
            t("Er zijn nog geen gebruikers aangemaakt. Ga naar 'Gebruikersbeheer' om de "
            "eerste gebruiker aan te maken — tot die tijd is de app open voor iedereen "
            "met de link.")
        )
        return None

    if st.session_state.get("_uitgelogd"):
        _write_cookie_js("", 0)
    # Het inlogscherm is tweetalig: de taal van de gebruiker is pas bekend na het inloggen
    st.title("🔒 Login")
    with st.form("login_form"):
        short_name = st.text_input("Gebruikersnaam / Username")
        password = st.text_input("Wachtwoord / Password", type="password")
        st.caption("Beide velden zijn hoofdlettergevoelig / Both fields are case-sensitive")
        submitted = st.form_submit_button("Login")
    if submitted:
        user = _attempt_login(short_name.strip(), password)
        if user:
            st.session_state["user"] = user
            st.session_state["_zet_cookie"] = True
            st.session_state.pop("_uitgelogd", None)
            st.rerun()
        else:
            st.error("Onjuiste gebruikersnaam of wachtwoord. / Incorrect username or password.")
    st.stop()


def current_user_short_name():
    user = st.session_state.get("user")
    return user["short_name"] if user else "onbekend"


# ---------- Gebruikersbeheer ----------

def get_users_with_stats():
    """Lijst van gebruikers met hun leesbare wachtwoord, rol, taal, laatste locatie, laatste login en activiteitentellingen."""
    ensure_language_column()
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT
                    u.id, u.full_name, u.short_name, u.email, u.password_plain, u.role,
                    COALESCE(u.language, 'nl') AS language,
                    u.last_location, u.last_login_at,
                    COALESCE(SUM(CASE WHEN l.action = 'created' THEN 1 ELSE 0 END), 0) AS aantal_toegevoegd,
                    COALESCE(SUM(CASE WHEN l.action = 'edited' THEN 1 ELSE 0 END), 0) AS aantal_aangepast,
                    COALESCE(SUM(CASE WHEN l.action = 'created' AND l.occurred_at >= now() - interval '7 days' THEN 1 ELSE 0 END), 0) AS aantal_toegevoegd_7d
                FROM app_users u
                LEFT JOIN book_activity_log l ON l.user_short_name = u.short_name
                GROUP BY u.id, u.full_name, u.short_name, u.email, u.password_plain, u.role, u.language,
                    u.last_location, u.last_login_at
                ORDER BY u.full_name ASC
                """
            )
            return cur.fetchall()
    finally:
        conn.close()


def get_books_added_log():
    """Alle 'toegevoegd'-registraties als lijst van (korte naam, tijdstip in Nederlandse tijd), voor de grafieken in Gebruikersbeheer."""
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_short_name, (occurred_at AT TIME ZONE 'Europe/Amsterdam') AS tijdstip
                FROM book_activity_log
                WHERE action = 'created' AND user_short_name IS NOT NULL
                """
            )
            return cur.fetchall()
    finally:
        conn.close()


# Streefaantal toegevoegde boeken per week; voor de maandweergave is het daarvan omgerekend (geen streeflijn bij dagen).
BOOKS_ADDED_TARGET_PER_WEEK = 175
BOOKS_ADDED_TARGETS = {"Week": BOOKS_ADDED_TARGET_PER_WEEK,
                       "Maand": round(BOOKS_ADDED_TARGET_PER_WEEK * 52 / 12)}


def render_books_added_admin_chart(users, key_prefix):
    """
    'Boeken toegevoegd' zoals de beheerder die ziet: gestapelde staven per gebruiker (vaste blauwtinten per persoon),
    per dag, week of maand (standaard week), met een groene lijn bij het streefgetal en de totalen eronder.
    Gebruikt op Home en in Gebruikersbeheer; alleen aanroepen voor de beheerder.
    """
    import plotly.express as px

    st.subheader(t('Boeken toegevoegd'))
    periode = st.radio(t('Per'), ["Dag", "Week", "Maand"], index=1, horizontal=True, key=f"{key_prefix}_added_period", format_func=t)

    log_rows = get_books_added_log()
    log_df = pd.DataFrame([{"user": r["user_short_name"], "tijdstip": r["tijdstip"]} for r in log_rows], columns=["user", "tijdstip"])
    log_df["tijdstip"] = pd.to_datetime(log_df["tijdstip"])

    nu = pd.Timestamp.now(tz="Europe/Amsterdam").tz_localize(None).normalize()
    if periode == "Dag":
        aantal = 30
        start = nu - pd.Timedelta(days=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.normalize()
        toelichting = "laatste 30 dagen"
    elif periode == "Week":
        aantal = 12
        start = (nu - pd.Timedelta(days=nu.weekday())) - pd.Timedelta(weeks=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.normalize() - pd.to_timedelta(log_df["tijdstip"].dt.weekday, unit="D")
        toelichting = "laatste 12 weken (per maandag)"
    else:
        aantal = 12
        start = nu.replace(day=1) - pd.DateOffset(months=aantal - 1)
        log_df["periode"] = log_df["tijdstip"].dt.to_period("M").dt.to_timestamp()
        toelichting = "laatste 12 maanden"
    index = pd.date_range(start, nu, freq="D" if periode == "Dag" else ("7D" if periode == "Week" else "MS"))

    st.caption(t('Aantal toegevoegde boeken per gebruiker, {0}. Alleen de beheerder ziet deze grafiek.', toelichting))
    # iedereen die ooit iets heeft ingevoerd, ook oud-gebruikers; wie nooit invoert (zoals Lem) blijft weg
    # Lem is hoster en technisch beheerder, geen invoerder: zijn (test)boeken tellen niet mee.
    _full = {u["short_name"]: (u.get("full_name") or "").lower() for u in (users or [])}
    log_df = log_df[~log_df["user"].map(lambda c: (_full.get(c) or str(c)).lower().split(" ")[0] == "lem")]
    _inputters = sorted(log_df["user"].dropna().unique(), key=str.lower)
    if not _inputters:
        st.info(t('Nog geen boeken toegevoegd.'))
        return
    _df = pd.DataFrame({u: log_df[log_df["user"] == u].groupby("periode").size().reindex(index, fill_value=0) for u in _inputters},
                       index=index)

    # vaste kleur per persoon (op voornaam in de gebruikerslijst); anderen krijgen de overige tinten
    _blues = ["#0B3C8C", "#83C9FF", "#1F77D0", "#4FA3E8", "#06245A", "#A9D8FF", "#2E5E9E", "#5BB4F0"]
    _vast = {"bart": "#83C9FF", "lem": "#0B3C8C", "spike": "#1F77D0", "jules": "#4FA3E8"}
    _by_full = {u["short_name"]: (u.get("full_name") or "").lower() for u in (users or [])}
    _vrij = [c for c in _blues if c not in _vast.values()]
    _kleuren = {}
    for c in _df.columns:
        _eerste = (_by_full.get(c) or c).lower().split(" ")[0]
        _kleuren[c] = _vast.get(_eerste) or (_vrij.pop(0) if _vrij else "#7F7F7F")

    _long = _df.reset_index(names="periode").melt(id_vars="periode", var_name="gebruiker", value_name="aantal")
    fig = px.bar(_long, x="periode", y="aantal", color="gebruiker",
                 category_orders={"gebruiker": list(_df.columns)}, color_discrete_map=_kleuren)
    fig.update_traces(hovertemplate="%{x|%d-%m-%Y}<br>%{fullData.name}: %{y}<extra></extra>")
    fig.update_layout(barmode="stack", xaxis_title=None, yaxis_title=None, legend_title_text=None,
                      legend=dict(traceorder="reversed"), bargap=0.15, height=320)
    if periode == "Dag":
        fig.update_xaxes(tickformat="%d-%m", dtick=7 * 86400000)
    elif periode == "Week":
        fig.update_xaxes(tickformat="%d-%m", tickmode="array", tickvals=list(index))
    else:
        fig.update_xaxes(tickformat="%m-%Y", dtick="M1")
    # Bij de dagweergave geen streeflijn: het streefgetal verschilt per dag (weekdag/weekend).
    doel = BOOKS_ADDED_TARGETS.get(periode)
    if doel:
        fig.add_hline(y=doel, line_dash="solid", line_color="green", line_width=2, annotation_text=str(doel),
                      annotation_position="top left", annotation_font_color="green")
        fig.update_yaxes(range=[0, max(doel, int(_df.sum(axis=1).max())) * 1.1])
    st.plotly_chart(fig, width="stretch")
    _tot = ", ".join(f"{u}: {int(_df[u].sum())}" for u in _inputters)
    st.caption(t('Totaal in deze periode') + ": " + _tot + (". " + t('De groene lijn is het streefgetal.') if doel else ""))


TODO_EXTRAS_DDL = """
CREATE TABLE IF NOT EXISTS todo_extras (
    id SERIAL PRIMARY KEY,
    due_date DATE NOT NULL,
    text TEXT NOT NULL,
    created_by TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE todo_extras ENABLE ROW LEVEL SECURITY;
"""


def get_todo_extras():
    """'Stokken achter de deur': handmatig toegevoegde taken voor de dagelijkse to-do-mail, eerstvolgende eerst."""
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(TODO_EXTRAS_DDL)
            cur.execute("SELECT id, due_date, text, created_by FROM todo_extras ORDER BY due_date, id")
            rows = cur.fetchall()
        conn.commit()
        return rows
    finally:
        conn.close()


def add_todo_extra(due_date, text, created_by=None):
    text = (text or "").strip()
    if not text:
        return
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(TODO_EXTRAS_DDL)
            cur.execute(
                "INSERT INTO todo_extras (due_date, text, created_by) VALUES (%(d)s, %(t)s, %(u)s)",
                {"d": due_date, "t": text, "u": created_by},
            )
        conn.commit()
    finally:
        conn.close()


def update_todo_extra(extra_id, due_date, text):
    text = (text or "").strip()
    if not text:
        return
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE todo_extras SET due_date = %(d)s, text = %(t)s WHERE id = %(id)s",
                {"d": due_date, "t": text, "id": int(extra_id)},
            )
        conn.commit()
    finally:
        conn.close()


def delete_todo_extra(extra_id):
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM todo_extras WHERE id = %(id)s", {"id": int(extra_id)})
        conn.commit()
    finally:
        conn.close()


def create_user(full_name, short_name, email, password, language="nl"):
    """Nieuwe gebruikers krijgen altijd de rol 'gebruiker' — 'beheerder' wordt niet via de UI uitgedeeld."""
    ensure_language_column()
    digest, salt = _hash_password(password)
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_users (full_name, short_name, email, password_hash, password_salt, password_plain, role, language)
                VALUES (%(full_name)s, %(short_name)s, %(email)s, %(hash)s, %(salt)s, %(plain)s, 'gebruiker', %(language)s)
                """,
                {
                    "language": language if language in ("nl", "en") else "nl",
                    "full_name": full_name,
                    "short_name": short_name,
                    "email": email,
                    "hash": digest,
                    "salt": salt,
                    "plain": password,
                },
            )
        conn.commit()
    finally:
        conn.close()


def update_user(user_id, full_name, short_name, email, new_password=None, role=None, language=None):
    """'role' alleen meegeven als een beheerder de rol mag/wil wijzigen; anders blijft de rol ongemoeid.
    'language' ('nl' of 'en') alleen meegeven om de taal te wijzigen; is het de ingelogde gebruiker zelf, dan
    gaat de nieuwe taal meteen in."""
    ensure_language_column()
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if new_password:
                digest, salt = _hash_password(new_password)
                cur.execute(
                    """
                    UPDATE app_users
                    SET full_name = %(full_name)s, short_name = %(short_name)s, email = %(email)s,
                        password_hash = %(hash)s, password_salt = %(salt)s, password_plain = %(plain)s
                        {role_clause}{language_clause}
                    WHERE id = %(id)s
                    """.format(
                        role_clause=", role = %(role)s" if role is not None else "",
                        language_clause=", language = %(language)s" if language is not None else "",
                    ),
                    {
                        "full_name": full_name,
                        "short_name": short_name,
                        "email": email,
                        "hash": digest,
                        "salt": salt,
                        "plain": new_password,
                        "role": role,
                        "language": language,
                        "id": user_id,
                    },
                )
            else:
                cur.execute(
                    """
                    UPDATE app_users
                    SET full_name = %(full_name)s, short_name = %(short_name)s, email = %(email)s
                        {role_clause}{language_clause}
                    WHERE id = %(id)s
                    """.format(
                        role_clause=", role = %(role)s" if role is not None else "",
                        language_clause=", language = %(language)s" if language is not None else "",
                    ),
                    {"full_name": full_name, "short_name": short_name, "email": email, "role": role,
                     "language": language, "id": user_id},
                )
        conn.commit()
        me = st.session_state.get("user")
        if language is not None and me and me.get("id") == user_id:
            me["language"] = language
    finally:
        conn.close()


def get_user_last_location(short_name):
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT last_location FROM app_users WHERE short_name = %(s)s", {"s": short_name}
            )
            row = cur.fetchone()
            return row[0] if row else None
    finally:
        conn.close()


def _update_last_location(user_short_name, location):
    if not user_short_name or not location:
        return
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE app_users SET last_location = %(loc)s WHERE short_name = %(s)s",
                {"loc": location, "s": user_short_name},
            )
        conn.commit()
    finally:
        conn.close()


def delete_user(user_id):
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM app_users WHERE id = %(id)s", {"id": user_id})
        conn.commit()
    finally:
        conn.close()


# ---------- Activiteitenlog per boek ----------

FIELD_LABELS = {
    "title": "Titel",
    "author": "Auteur",
    "publisher": "Uitgever",
    "price": "Prijs Boekwinkeltjes",
    "shipping_cost": "Verzendkosten Boekwinkeltjes",
    "shipping_cost_bol": "Prijs Bol",
    "shipping_format": "Verzendformaat",
    "amount": "Voorraad",
    "ean": "ISBN",
    "location": "Locatie",
    "category1": "Categorie 1",
    "category2": "Categorie 2",
    "category3": "Categorie 3",
    "language": "Taal",
    "short_description": "Bijzonderheden",
    "long_description": "Meer info",
    "push_enabled": "Synchronisatie",
    "queued": "Wachtrij",
    "length_cm": "Lengte (cm)",
    "width_cm": "Breedte (cm)",
    "thickness_cm": "Dikte (cm)",
    "weight_g": "Gewicht (g)",
    "weight_estimated": "Gewicht geschat",
}


def _normalize_for_compare(value):
    if value is None:
        return ""
    if isinstance(value, bool):
        return value
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    try:
        return round(float(value), 4)
    except (TypeError, ValueError):
        return str(value).strip()


def log_book_activity(user_short_name, book_id, action, changed_fields=None):
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO book_activity_log (book_id, user_short_name, action, changed_fields)
                VALUES (%(book_id)s, %(user)s, %(action)s, %(changed)s)
                """,
                {
                    "book_id": int(book_id),
                    "user": user_short_name,
                    "action": action,
                    "changed": "|".join(changed_fields) if changed_fields else None,
                },
            )
        conn.commit()
    finally:
        conn.close()


def get_book_activity(book_id):
    """Activiteit voor één boek, meest recent eerst."""
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT user_short_name, action, changed_fields, occurred_at FROM book_activity_log
                WHERE book_id = %(book_id)s
                ORDER BY occurred_at DESC
                """,
                {"book_id": int(book_id)},
            )
            return cur.fetchall()
    finally:
        conn.close()


def render_logo(path):
    """Toont het logo linksboven in de zijbalk, groter dan Streamlit's standaard (24px)."""
    st.logo(str(path))
    st.markdown(
        """
        <style>
        img[data-testid="stLogo"] {
            height: 63px !important;
            width: auto !important;
        }
        div[data-testid="stSidebarHeader"] img {
            height: 63px !important;
            width: auto !important;
        }
        /* Opvallende "bezig"-melding bovenin: alleen zolang Streamlit aan het werk is, en pas na een halve seconde
           (zodat snelle acties niet flitsen). Het standaard rennende mannetje is verborgen. */
        body:has([data-testid="stStatusWidget"])::after {
            content: var(--bezig-tekst, "Even geduld, bezig…");
            position: fixed; top: 0.7rem; left: 50%; transform: translateX(-50%);
            z-index: 999999; padding: 0.55rem 1.4rem 0.55rem 3.7rem; border-radius: 2rem;
            background-color: #7c4dcc; color: #fff; font-weight: 600; font-size: 1rem;
            background-image: url("data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' viewBox='-15 0 30 24'><path d='M0 4Q-6 2 -13 4V20Q-6 18 0 20Z' fill='%23fff' opacity='.9'/><path d='M-11 8Q-6 7 -2.5 8M-11 11.5Q-6 10.5 -2.5 11.5M-11 15Q-6 14 -3 15' stroke='%237c4dcc' stroke-width='1' fill='none' stroke-linecap='round'/><path d='M0 4Q6 2 13 4V20Q6 18 0 20Z' fill='%23fff' opacity='.55'/><g><animateTransform attributeName='transform' type='scale' values='1 1;0.02 1;-1 1' keyTimes='0;0.5;1' dur='1.33s' begin='0s' repeatCount='indefinite'/><animate attributeName='opacity' values='0;1;1;0' keyTimes='0;0.12;0.85;1' dur='1.33s' begin='0s' repeatCount='indefinite'/><path d='M0 4Q6 2 13 4V20Q6 18 0 20Z' fill='%23fff'/><path d='M2.5 8Q7 7 12 8M2.5 11.5Q7 10.5 12 11.5M2.5 15Q7 14 11 15' stroke='%237c4dcc' stroke-width='1' fill='none' stroke-linecap='round'/></g><g><animateTransform attributeName='transform' type='scale' values='1 1;0.02 1;-1 1' keyTimes='0;0.5;1' dur='1.33s' begin='0.44s' repeatCount='indefinite'/><animate attributeName='opacity' values='0;1;1;0' keyTimes='0;0.12;0.85;1' dur='1.33s' begin='0.44s' repeatCount='indefinite'/><path d='M0 4Q6 2 13 4V20Q6 18 0 20Z' fill='%23fff'/><path d='M2.5 8Q7 7 12 8M2.5 11.5Q7 10.5 12 11.5M2.5 15Q7 14 11 15' stroke='%237c4dcc' stroke-width='1' fill='none' stroke-linecap='round'/></g><g><animateTransform attributeName='transform' type='scale' values='1 1;0.02 1;-1 1' keyTimes='0;0.5;1' dur='1.33s' begin='0.88s' repeatCount='indefinite'/><animate attributeName='opacity' values='0;1;1;0' keyTimes='0;0.12;0.85;1' dur='1.33s' begin='0.88s' repeatCount='indefinite'/><path d='M0 4Q6 2 13 4V20Q6 18 0 20Z' fill='%23fff'/><path d='M2.5 8Q7 7 12 8M2.5 11.5Q7 10.5 12 11.5M2.5 15Q7 14 11 15' stroke='%237c4dcc' stroke-width='1' fill='none' stroke-linecap='round'/></g><path d='M0 3.5V20.5' stroke='%23fff' stroke-width='1.2'/></svg>");
            background-repeat: no-repeat; background-position: 1rem center; background-size: 2.2rem 1.8rem;
            box-shadow: 0 4px 14px rgba(0,0,0,0.35);
            opacity: 0; pointer-events: none; white-space: nowrap;
            animation: bezig-in 0.2s ease-out 0.8s forwards, bezig-puls 1.4s ease-in-out 1s infinite;
        }
        /* Kort menu: zolang het menu is ingeklapt (Streamlit toont dan tien regels en 'View more'), alleen de eerste zeven
           pagina's tonen; de rest komt tevoorschijn met 'View more'. Ingeklapt = er is een 'View more'-knop en geen elfde regel.
           Geen officiële instelling: herkent Streamlit deze namen na een update niet meer, dan is het menu weer als vanouds. */
        [data-testid="stSidebarNav"]:has([data-testid="stSidebarNavViewButton"])
            [data-testid="stSidebarNavItems"]:not(:has(li:nth-of-type(11))) li:nth-of-type(n+8) { display: none !important; }
        /* Bij het wisselen van pagina tekent Streamlit het menu heel even voluit, nog zonder de knop, en klapt het dan in.
           Dat flitsen voorkomen: staat het hele menu er (dertien regels of meer) maar is er nog geen knop, dan ook alleen de
           eerste zeven tonen. Met dertien of meer pagina's komt die knop er altijd, dus er raakt niets onbereikbaar. */
        [data-testid="stSidebarNav"]:not(:has([data-testid="stSidebarNavViewButton"]))
            [data-testid="stSidebarNavItems"]:has(li:nth-of-type(13)) li:nth-of-type(n+8) { display: none !important; }
        /* De knop eronder: 'View 3 more' klopt niet meer met het korte menu, dus een eigen tekst (zonder getal). */
        [data-testid="stSidebarNavViewButton"], [data-testid="stSidebarNavViewButton"] * { font-size: 0 !important; }
        [data-testid="stSidebarNavViewButton"]::after { content: "Meer menu"; font-size: 0.875rem !important; }
        [data-testid="stSidebarNav"]:has([data-testid="stSidebarNavItems"] li:nth-of-type(11))
            [data-testid="stSidebarNavViewButton"]::after { content: "Minder menu"; }
        /* Het standaard rennende mannetje van Streamlit is niet nodig. */
        [data-testid="stStatusWidget"] { visibility: hidden !important; }
        @keyframes bezig-in { to { opacity: 1; } }
        @keyframes bezig-puls { 50% { background-color: #a47be0; } }
        </style>
        """,
        unsafe_allow_html=True,
    )
    from i18n import is_english
    if is_english():
        st.markdown('<style>:root { --bezig-tekst: "Reading..."; }</style>', unsafe_allow_html=True)


def _get_secret(name):
    try:
        if name in st.secrets:
            return st.secrets[name]
    except Exception:
        pass
    return os.environ.get(name)


def trigger_github_workflow(workflow_file, ref="main"):
    """
    Start een GitHub Actions workflow op afstand (workflow_dispatch) via de
    GitHub REST API. Vereist GITHUB_REPO ('eigenaar/repo-naam') en GITHUB_TOKEN
    (personal access token met workflow-rechten) in secrets/.env.
    Geeft (True, bericht) bij succes, (False, foutbericht) bij een probleem.
    """
    repo = _get_secret("GITHUB_REPO")
    token = _get_secret("GITHUB_TOKEN")

    if not repo or not token:
        return False, t("GITHUB_REPO en/of GITHUB_TOKEN zijn niet ingesteld in de secrets.")

    url = f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_file}/dispatches"
    try:
        resp = requests.post(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
            },
            json={"ref": ref},
            timeout=15,
        )
    except requests.RequestException as e:
        return False, f"Netwerkfout: {e}"

    # GitHub documenteert 204 (geen inhoud) als antwoord. In december 2025 gaf het een paar uur een 200 met een
    # beschrijving van de gestarte run terug; dan was de workflow ook gewoon gestart. Beide tellen dus als gelukt.
    if resp.status_code in (200, 204):
        return True, t("Gestart! Dit duurt een paar minuten — check het Actions-tabblad op GitHub voor de voortgang.")
    return False, t('GitHub gaf een fout terug ({0}): {1}', resp.status_code, resp.text[:300])


def get_db_url():
    try:
        if "SUPABASE_DB_URL" in st.secrets:
            return st.secrets["SUPABASE_DB_URL"]
    except Exception:
        pass  # geen secrets.toml aanwezig (normaal bij lokaal draaien) -> geen probleem
    return os.environ["SUPABASE_DB_URL"]


_BOOK_COLS_LIGHT = None   # kolomnamen van books zonder de lange beschrijving (eenmalig opgehaald)


@st.cache_data(ttl=900, max_entries=1)
def _load_books_full():
    """Alle boeken mét lange beschrijving (alleen voor de back-upvergelijking)."""
    conn = psycopg2.connect(get_db_url())
    try:
        return pd.read_sql("SELECT * FROM books", conn)
    finally:
        conn.close()


@st.cache_resource
def _books_store():
    """Eén gedeelde bewaarplaats voor alle sessies: de boekentabel, wanneer die is geladen en welke boeken ververst moeten."""
    import threading
    return {"df": None, "loaded": 0.0, "dirty": set(), "all_dirty": True, "lock": threading.Lock()}


BOOKS_MAX_AGE_SECONDS = 900   # na zo lang wordt toch alles opnieuw geladen (vangt wijzigingen door de sync op)


def _books_light_columns(conn):
    global _BOOK_COLS_LIGHT
    if _BOOK_COLS_LIGHT is None:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = 'books' AND column_name <> 'long_description' ORDER BY ordinal_position"
            )
            _BOOK_COLS_LIGHT = [r[0] for r in cur.fetchall()]
    return _BOOK_COLS_LIGHT


def load_books(full=False):
    """
    Alle boeken. Standaard ZONDER de lange beschrijving: die is het zwaarst en bijna niemand heeft hem nodig. Boekdetails
    haalt de lange tekst van één boek apart op (get_long_description); de back-upvergelijking gebruikt full=True.

    De tabel wordt één keer geladen en door alle sessies gedeeld. Na het opslaan van één boek hoeft niet alles opnieuw uit de
    database: load_books.clear([id, ...]) markeert alleen die boeken, en de eerstvolgende aanroep haalt alleen die rijen op
    en vervangt ze. load_books.clear() zonder id's (of na BOOKS_MAX_AGE_SECONDS) laadt alles opnieuw.
    """
    if full:
        return _load_books_full().copy()
    store = _books_store()
    with store["lock"]:
        conn = None
        try:
            stale = store["df"] is None or store["all_dirty"] or (time.time() - store["loaded"]) > BOOKS_MAX_AGE_SECONDS
            if stale or store["dirty"]:
                conn = psycopg2.connect(get_db_url())
                cols = _books_light_columns(conn)
                if not cols:
                    stale, select = True, "*"
                else:
                    select = ", ".join('"' + c + '"' for c in cols)
                if stale:
                    store["df"] = pd.read_sql(f"SELECT {select} FROM books", conn)
                    store["loaded"] = time.time()
                    store["all_dirty"] = False
                    store["dirty"] = set()
                else:
                    ids = sorted(store["dirty"])
                    part = pd.read_sql(f"SELECT {select} FROM books WHERE id = ANY(%(ids)s)", conn, params={"ids": ids})
                    keep = store["df"][~store["df"]["id"].isin(ids)]
                    store["df"] = pd.concat([keep, part], ignore_index=True) if not part.empty else keep.reset_index(drop=True)
                    store["dirty"] = set()
            return store["df"].copy()
        finally:
            if conn is not None:
                conn.close()


def _clear_books(ids=None):
    """Zonder id's: alles opnieuw laden. Met een lijst id's (of één id): alleen die boeken opnieuw ophalen."""
    store = _books_store()
    with store["lock"]:
        _load_books_full.clear()
        if ids is None:
            store["all_dirty"] = True
        else:
            if isinstance(ids, (int, str)) or hasattr(ids, "item"):
                ids = [ids]
            store["dirty"].update(int(i) for i in ids)


load_books.clear = _clear_books


def get_long_description(book_id):
    """De lange beschrijving van één boek (zie load_books)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT long_description FROM books WHERE id = %(id)s", {"id": int(book_id)})
            row = cur.fetchone()
        return (row[0] if row else None) or ""
    finally:
        conn.close()


WEBSHOP_ID_BASE = 3_000_000_000   # zelfde als in webshop/orders.py: orders.id = -(BASE + webshopnummer * 1000 + eenheid_nr)
WEBSHOP_FIRST_REAL_ORDER = 2050   # webshopbestellingen met een lager nummer waren tests en tellen nergens mee


def _webshop_order_number(order_id):
    """Het webshopbestelnummer (bijvoorbeeld 2050) dat in een orders.id van de webshop zit."""
    return (-int(order_id) - WEBSHOP_ID_BASE) // 1000


# Kolommen van orders die alleen Orderdetails en Back-up bekijken nodig hebben (adres, contact, opmerking): Home en de rest
# laden ze niet, want elke sessie krijgt een eigen kopie van deze hele tabel in het geheugen.
_ORDER_COLS_HEAVY = {"buyer_email", "buyer_phone", "buyer_street", "buyer_number", "buyer_number_extra", "buyer_zip_code",
                     "buyer_city", "buyer_country", "buyer_company", "buyer_language", "note", "last_synced_at"}
_ORDER_COLS_LIGHT = None


@st.cache_data(ttl=900, max_entries=3)
def load_orders(include_tests=False, full=False):
    """Alle orders. Standaard zonder adres- en contactgegevens van de koper (zie _ORDER_COLS_HEAVY); full=True geeft alles."""
    global _ORDER_COLS_LIGHT
    conn = psycopg2.connect(get_db_url())
    try:
        query = "SELECT * FROM orders"
        if not full:
            if _ORDER_COLS_LIGHT is None:
                with conn.cursor() as cur:
                    cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = current_schema() "
                                "AND table_name = 'orders' ORDER BY ordinal_position")
                    _ORDER_COLS_LIGHT = [r[0] for r in cur.fetchall() if r[0] not in _ORDER_COLS_HEAVY]
            if _ORDER_COLS_LIGHT:
                query = "SELECT " + ", ".join('"' + col + '"' for col in _ORDER_COLS_LIGHT) + " FROM orders"
        orders = pd.read_sql(query, conn)
    finally:
        conn.close()
    if not orders.empty and not include_tests:
        is_test = (orders["platform"].fillna("BW") == "Webshop") & (orders["id"] < 0) & (
            orders["id"].map(lambda i: _webshop_order_number(i) < WEBSHOP_FIRST_REAL_ORDER))
        orders = orders[~is_test].reset_index(drop=True)
    if not orders.empty:
        orders["order_date"] = pd.to_datetime(orders["order_date"], errors="coerce")
        orders["revenue"] = orders["book_price"].fillna(0) + orders["book_shipping_cost"].fillna(0)
    return orders


@st.cache_data(ttl=900, max_entries=2)
def get_ordered_book_ids():
    """Verzameling book_id's waarvoor ooit een bestelling is geweest (klein, in plaats van de hele orders-tabel te laden)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT DISTINCT book_id FROM orders WHERE book_id IS NOT NULL")
            return {int(r[0]) for r in cur.fetchall()}
    finally:
        conn.close()


BOL_CONDITION_LABELS = {"NEW": "nieuw", "AS_NEW": "als nieuw", "GOOD": "goed", "REASONABLE": "redelijk", "MODERATE": "matig"}
NO_SALE_STATUSES = ("CANCELLED", "CANCELLATION_REQUESTED", "no_response", "sold_or_unavailable", "return_received")


@st.cache_data(ttl=300, max_entries=30)
def get_book_bol_and_sales(book_id, ean):
    """
    Voor het detailblok van een boek: {'offer_id', 'condition', 'sales'}. 'condition' is de conditie op Bol in woorden (of None),
    'sales' een lijst (datum, platform, prijs) van de verkopen van dit boek, oudste eerst. Geannuleerde orders, orders zonder
    reactie en retouren tellen niet mee.
    """
    result = {"offer_id": None, "condition": None, "sales": []}
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if ean and str(ean).strip() not in ("", "0"):
                try:
                    cur.execute("SELECT offer_id, condition_category, condition_state FROM bol_offer_mapping WHERE TRIM(ean) = %(e)s",
                                {"e": str(ean).strip()})
                    row = cur.fetchone()
                except psycopg2.Error:   # conditiekolommen bestaan nog niet
                    conn.rollback()
                    cur.execute("SELECT offer_id, NULL, NULL FROM bol_offer_mapping WHERE TRIM(ean) = %(e)s", {"e": str(ean).strip()})
                    row = cur.fetchone()
                if row:
                    result["offer_id"] = row[0]
                    category, state = (row[1] or "").upper(), (row[2] or "").upper()
                    if category == "NEW":
                        result["condition"] = "nieuw"
                    elif category or state:
                        result["condition"] = "tweedehands" + (f", {BOL_CONDITION_LABELS.get(state, state.lower())}" if state else "")
            cur.execute(
                "SELECT order_date, COALESCE(platform, 'BW'), book_price FROM orders WHERE book_id = %(id)s "
                "AND COALESCE(status, '') <> ALL(%(skip)s) ORDER BY order_date",
                {"id": int(book_id), "skip": list(NO_SALE_STATUSES)})
            for order_date, platform, price in cur.fetchall():
                date = pd.to_datetime(order_date, errors="coerce")
                result["sales"].append((None if pd.isna(date) else date.strftime("%d-%m-%Y"), platform,
                                        float(price) if price is not None else None))
    finally:
        conn.close()
    return result


@st.cache_data(ttl=300, max_entries=2)
def load_revenue_history():
    """Handmatig aangeleverde bruto omzet per maand en platform (tabel revenue_history), met kolommen month, platform, amount.
    Leeg als de tabel nog niet bestaat."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('revenue_history')")
            if cur.fetchone()[0] is None:
                return pd.DataFrame(columns=["month", "platform", "amount"])
        data = pd.read_sql("SELECT month, platform, amount FROM revenue_history", conn)
    finally:
        conn.close()
    data["amount"] = data["amount"].astype(float)
    return data


def load_sales_history():
    """Handmatig aangeleverde verkochte aantallen per dag en platform (tabel sales_history), met kolommen day, platform, quantity.
    Leeg als de tabel nog niet bestaat."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('sales_history')")
            if cur.fetchone()[0] is None:
                return pd.DataFrame(columns=["day", "platform", "quantity"])
        data = pd.read_sql("SELECT day, platform, quantity FROM sales_history", conn)
    finally:
        conn.close()
    return data


# ---------- Dagcode voor klanten ----------
# Dezelfde berekening als webshop/common.py (daily_code, add_one_month) en webshop/php/lib.php (day_code, add_month_ymd): wijzig je er één, wijzig dan alle drie.
DAILY_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


def daily_code_for(data_key, day):
    """De dagcode (4 tekens) voor een datum (datetime.date)."""
    import hashlib
    import hmac
    key = hashlib.sha256(("daycode|" + data_key).encode()).digest()
    digest = hmac.new(key, ("day|" + day.isoformat()).encode(), hashlib.sha256).digest()
    return "".join(DAILY_ALPHABET[b & 31] for b in digest[:4])


def add_one_month(day):
    """Dezelfde dag een maand later (31 jan -> 28 of 29 feb)."""
    import calendar
    year, month = (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
    return dt.date(year, month, min(day.day, calendar.monthrange(year, month)[1]))


def active_daily_codes(data_key, today=None):
    """De dagcodes die nu nog geldig zijn, nieuwste eerst: lijst van (datum, code, geldig_tot)."""
    today = today or dt.datetime.now(AMSTERDAM_TZ).date()
    out = []
    for back in range(0, 32):
        day = today - dt.timedelta(days=back)
        until = add_one_month(day)
        if today <= until:
            out.append((day, daily_code_for(data_key, day), until))
    return out


def load_data():
    """
    Historisch gemakslaagje: geeft (boeken, orders) samen terug. Boeken en orders
    hebben ELK hun eigen cache (load_books()/load_orders()) — zo hoeft het bewaren
    van een boekwijziging niet ook de (los daarvan onveranderde, en vaak veel
    grotere) orders-tabel opnieuw uit de database te laden.
    """
    return load_books(), load_orders()


@st.cache_data(ttl=300, max_entries=50)
def get_all_image_urls(book_id, size="medium"):
    """Geeft alle afbeelding-URL's voor een boek terug, in volgorde (eerste = aangenomen hoofdafbeelding)."""
    column = {"large": "url_large", "medium": "url_medium", "small": "url_small"}[size]
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                f"""
                SELECT {column} AS url FROM book_images
                WHERE book_id = %(book_id)s AND image_id != -1
                ORDER BY position ASC
                """,
                {"book_id": int(book_id)},
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows if r[0]]


def format_isbn(value):
    """Toont 'geen' voor een ontbrekend/nul-ISBN in plaats van een kale 0."""
    if value is None or pd.isna(value):
        return "geen"
    s = str(value).strip()
    if s in ("", "0", "0.0"):
        return "geen"
    return s


def format_price(value):
    """Formatteert een bedrag als '12,50' — komma als decimaalteken, altijd 2 decimalen."""
    if value is None or pd.isna(value):
        return "–"
    return f"{float(value):.2f}".replace(".", ",")


ORDER_STATUS_LABELS = {
    "new_order": "Nieuwe bestelling",
    "wait_for_customer": "Wachten op reactie klant",
    "wait_for_payment": "Wachten op betaling",
    "wait_for_shipping": "Wachten op verzending",
    "wait_for_pickup": "Wordt afgehaald",
    "shipped_wait_for_payment": "Verzonden, wachten op betaling",
    "shipped_paid": "Verstuurd en betaald",
    "picked_up_paid": "Afgehaald en betaald",
    "sold_or_unavailable": "Reeds verkocht / boek onvindbaar",
    "no_response": "Geen reactie / geannuleerd",
    "paymentlink_mailed": "Betaallink verstuurd",
    "return_received": "Boek retour ontvangen",
    "lost_in_transit": "Verzonden, maar boek vermist geraakt",
    # Bol-orderstatussen, naar dezelfde Nederlandse termen als Boekwinkeltjes
    "OPEN": "Wachten op verzending",
    "HANDLED": "Verstuurd en betaald",
    "SHIPPED": "Verstuurd en betaald",
    "CANCELLED": "Geannuleerd",
    "CANCELLATION_REQUESTED": "Annuleringsaanvraag",
}


def format_order_status(value):
    """Zet een ruwe orderstatuscode om naar een net Nederlands woord/zin."""
    if not value or pd.isna(value):
        return t("Onbekend")
    return t(ORDER_STATUS_LABELS.get(value, value))


PAYMENT_STATUS_LABELS = {
    "paid": "Betaald",
    "open": "Niet betaald",
    "refunded": "Terugbetaald",
}


def format_payment_status(value):
    """Zet de ruwe betaalstatus (paid/open/refunded) om naar een net Nederlands woord."""
    if not value or pd.isna(value):
        return t("Onbekend")
    return t(PAYMENT_STATUS_LABELS.get(value, value))


def format_datetime_nl(value):
    """
    Zet een (UTC-)timestamp om naar Europese tijd (CEST in de zomer, CET in de
    winter) en formatteert 'm als 'dd-mm-jjjj uu:mm:ss'.
    """
    if value is None or pd.isna(value):
        return "–"
    ts = pd.Timestamp(value)
    if ts.tzinfo is None:
        ts = ts.tz_localize("UTC")
    ts = ts.tz_convert(AMSTERDAM_TZ)
    return ts.strftime("%d-%m-%Y %H:%M:%S")


def format_order_datetime(value):
    """
    Besteldatum als 'dd-mm-jjjj uu:mm:ss'. Heeft de waarde een tijdzone, dan wordt die omgezet naar Nederlandse tijd;
    heeft hij geen tijdzone (zoals Boekwinkeltjes die meestal geeft), dan wordt de tijd ongewijzigd getoond.
    """
    if value is None:
        return "–"
    try:
        if pd.isna(value):
            return "–"
    except (TypeError, ValueError):
        pass
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return str(value)
    if ts.tzinfo is not None:
        ts = ts.tz_convert(AMSTERDAM_TZ)
    return ts.strftime("%d-%m-%Y %H:%M:%S")


def set_main_image_url(book_id, url):
    """Zet het main_image_url-veld van een boek handmatig (overschrijft de og:image-detectie)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE books SET main_image_url = %(url)s WHERE id = %(id)s",
                {"url": url, "id": int(book_id)},
            )
        conn.commit()
    finally:
        conn.close()


@st.cache_data(ttl=300, max_entries=5)
def get_known_publishers():
    """Alfabetisch gesorteerde lijst van bekende uitgevers (ruwe waarde)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM known_publishers ORDER BY value ASC")
            rows = cur.fetchall()
    finally:
        conn.close()
    return [r[0] for r in rows]


def add_known_publisher(value):
    """Voegt een nieuwe uitgever toe aan de bekende-lijst (negeert duplicaten)."""
    value = (value or "").strip()
    if not value:
        return
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "INSERT INTO known_publishers (value) VALUES (%(value)s) ON CONFLICT (value) DO NOTHING",
                {"value": value},
            )
        conn.commit()
    finally:
        conn.close()


def replace_known_publishers(values):
    """
    Vervangt de volledige bekende-uitgeverslijst door 'values' (dubbelen en lege
    waarden worden genegeerd). Gebruikt door de beheerpagina om in één keer
    toevoegingen, wijzigingen en verwijderingen door te voeren.
    """
    cleaned = sorted({v.strip() for v in values if v and v.strip()})
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM known_publishers")
            if cleaned:
                cur.executemany(
                    "INSERT INTO known_publishers (value) VALUES (%s)",
                    [(v,) for v in cleaned],
                )
        conn.commit()
    finally:
        conn.close()


EDITABLE_BOOK_FIELDS = [
    "title",
    "author",
    "publisher",
    "price",
    "shipping_cost",
    "shipping_cost_bol",
    "shipping_format",
    "amount",
    "location",
    "category1",
    "category2",
    "category3",
    "language",
    "ean",
    "short_description",
    "long_description",
    "push_enabled",
    "queued",
    "length_cm",
    "width_cm",
    "thickness_cm",
    "weight_g",
    "weight_estimated",
]


# Verzendformaat: het verplichte Boekwinkeltjes-veld 'shippingFormat'. Waarden zoals in hun eigen keuzelijst.
SHIPPING_FORMAT_LABELS = {
    0: "Alleen afhalen mogelijk",
    1: "Brievenbuspakje",
    2: "Klein pakket",
    3: "Normaal pakket",
    4: "Groot of zwaar pakket",
}


def shipping_format_label(value):
    """1 -> 'Brievenbuspakje'; leeg of onbekend -> 'nog niet ingesteld'."""
    try:
        if value is None or pd.isna(value):
            return t("nog niet ingesteld")
        if int(value) in SHIPPING_FORMAT_LABELS:
            return t(SHIPPING_FORMAT_LABELS[int(value)])
        return t("onbekend ({0})", int(value))
    except (TypeError, ValueError):
        return t("nog niet ingesteld")


def shipping_format_for_new_cost(cost, briefpost, pakketpost):
    """
    Het verzendformaat dat bij een verzendkostenbedrag hoort, voor boeken die we zelf aanmaken of wijzigen:
    precies de briefpost-kosten -> Brievenbuspakje (1), precies de pakketpost-kosten -> Normaal pakket (3).
    Een ander bedrag (vrije invoer): niet hoger dan briefpost -> Brievenbuspakje, hoger -> Normaal pakket.
    Zonder bedrag -> None. Een boek zonder verzendformaat kan niet worden verkocht, dus liever een
    voorspelbare keuze dan een leeg veld.
    """
    try:
        if cost is None or pd.isna(cost):
            return None
        cost = round(float(cost), 2)
    except (TypeError, ValueError):
        return None
    heavy = get_heavy_shipping_cost()
    if heavy and cost == heavy and heavy != round(float(pakketpost), 2):
        return 4   # Groot of zwaar pakket
    if cost == round(float(pakketpost), 2):
        return 3
    if cost <= round(float(briefpost), 2):
        return 1
    return 3


def count_books_without_shipping_format(books):
    """
    Hoeveel boeken (met echte Boekwinkeltjes-id, waarvan de synchronisatie aanstaat) hebben nog geen
    verzendformaat? Die kunnen op Boekwinkeltjes niet worden verkocht. Ontbreekt de kolom nog helemaal
    (de sync heeft hem nog niet aangemaakt), dan tellen alle boeken mee.
    """
    if books is None or len(books) == 0:
        return 0
    eligible = books[books["id"] > 0]
    if "pending_create" in eligible.columns:
        # Zelfde regel als de workflow: boeken die nog op hun eerste aanmaak bij Boekwinkeltjes wachten tellen niet mee.
        eligible = eligible[~eligible["pending_create"].fillna(False).astype(bool)]
    if "amount" in eligible.columns:
        # Verkochte boeken (voorraad 0) staan niet meer te koop; een ontbrekend verzendformaat is daar geen probleem.
        eligible = eligible[eligible["amount"].fillna(0) > 0]
    if "push_enabled" in eligible.columns:
        eligible = eligible[eligible["push_enabled"].fillna(True).astype(bool)]
    if "shipping_format" not in eligible.columns:
        return int(len(eligible))
    return int(eligible["shipping_format"].isna().sum())


_SHIPPING_FORMAT_COLUMN_CHECKED = False


_BOL_RESTOCK_COLUMN_CHECKED = False


def _add_column_if_missing(cur, table, column, ddl):
    """Maakt een kolom alleen aan als hij ontbreekt. Een ALTER TABLE ... IF NOT EXISTS vraagt namelijk altijd een exclusief slot
    op de tabel, ook als er niets te wijzigen valt, en dat kan met een lopende sync tot een deadlock leiden."""
    cur.execute(
        "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() AND table_name = %s AND column_name = %s",
        (table, column))
    if cur.fetchone() is None:
        cur.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} {ddl}")


def _ensure_bol_restock_column(cur):
    """Zorgt dat books.bol_restock bestaat (de vlag 'voorraad is in de app van 0 omhoog gezet, zet het ook bij Bol weer klaar')."""
    global _BOL_RESTOCK_COLUMN_CHECKED
    if not _BOL_RESTOCK_COLUMN_CHECKED:
        cur.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'books' AND column_name = 'bol_restock'"
        )
        if cur.fetchone() is None:
            cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS bol_restock BOOLEAN DEFAULT FALSE")
        _BOL_RESTOCK_COLUMN_CHECKED = True


def _ensure_shipping_format_column(cur):
    """Zorgt dat books.shipping_format bestaat (één keer per programma-run), ook als de sync dat nog niet deed."""
    global _SHIPPING_FORMAT_COLUMN_CHECKED
    if not _SHIPPING_FORMAT_COLUMN_CHECKED:
        # Eerst kijken of de kolom er al is: een ALTER TABLE vraagt altijd een exclusief slot op de tabel en
        # kan dan blijven wachten achter een lopende sync.
        cur.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'books' AND column_name = 'shipping_format'"
        )
        if cur.fetchone() is None:
            cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS shipping_format INTEGER")
        _SHIPPING_FORMAT_COLUMN_CHECKED = True


_WEIGHT_COLUMN_CHECKED = False


def _ensure_weight_column(cur):
    """Zorgt dat books.weight_g bestaat (één keer per programma-run); zie ook boeken_gewicht.sql."""
    global _WEIGHT_COLUMN_CHECKED
    if not _WEIGHT_COLUMN_CHECKED:
        cur.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'books' AND column_name = 'weight_g'"
        )
        if cur.fetchone() is None:
            cur.execute("ALTER TABLE books ADD COLUMN IF NOT EXISTS weight_g INTEGER")
        _add_column_if_missing(cur, "books", "weight_estimated", "BOOLEAN")
        _WEIGHT_COLUMN_CHECKED = True


def _strip_title_author(fields):
    """Spaties voor en na de titel en de auteursnaam gaan er altijd af, bij elke manier van opslaan (ook bulk)."""
    for key in ("title", "author"):
        if isinstance(fields.get(key), str):
            fields[key] = fields[key].strip()
    return fields


def save_book_edits(book_id, fields, user_short_name=None, previous_values=None):
    """
    Slaat handmatige wijzigingen aan een bestaand boek op in Supabase en zet
    pending_push = TRUE, zodat de eerstvolgende sync (of de knop 'Sync boeken
    nu') ze naar Boekwinkeltjes doorstuurt.
    'fields' is een dict met alleen de kolommen uit EDITABLE_BOOK_FIELDS die je
    wilt bijwerken. 'previous_values' zijn (optioneel) de waarden zoals de
    gebruiker ze zag toen het formulier opende — als je die meegeeft, wordt
    daartegen vergeleken (in plaats van een verse databasequery), zodat een
    tussentijdse sync nooit een vals-positieve wijziging kan opleveren.
    """
    fields = _strip_title_author({k: v for k, v in fields.items() if k in EDITABLE_BOOK_FIELDS})
    if not fields:
        return
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            _ensure_shipping_format_column(cur)
            if "weight_g" in fields:
                _ensure_weight_column(cur)
            cols = list(fields.keys())
            if previous_values is not None:
                current_values = {col: previous_values.get(col) for col in cols}
            else:
                # Terugvaloptie: een verse databasewaarde ophalen om tegen te vergelijken
                cur.execute(f"SELECT {', '.join(cols)} FROM books WHERE id = %(id)s", {"id": int(book_id)})
                current_row = cur.fetchone()
                current_values = dict(zip(cols, current_row)) if current_row else {}

            changed_cols = [
                col
                for col in cols
                if _normalize_for_compare(current_values.get(col)) != _normalize_for_compare(fields[col])
            ]

            # Het verzendformaat volgt de verzendkosten: als die veranderen, of als het boek nog geen
            # verzendformaat heeft (zonder kan het niet worden verkocht). Een verzendformaat dat al staat
            # en waarvan de kosten niet veranderen, blijft zoals het is (bijv. 'Klein pakket' dat op
            # Boekwinkeltjes zelf is gekozen).
            db_fields = dict(fields)
            if "shipping_cost" in fields and "shipping_format" not in fields:
                cur.execute("SELECT shipping_format FROM books WHERE id = %(id)s", {"id": int(book_id)})
                row = cur.fetchone()
                current_format = row[0] if row else None
                if "shipping_cost" in changed_cols or current_format is None:
                    new_format = shipping_format_for_new_cost(fields["shipping_cost"], *get_shipping_costs())
                    if new_format is not None:
                        db_fields["shipping_format"] = new_format

            # numpy/pandas-waarden (bijv. numpy.int64) kent psycopg2 niet: Postgres leest ze als 'numpy.int64(1)' -> InvalidSchemaName
            db_fields = {k: (v.item() if hasattr(v, "item") and not isinstance(v, (str, bytes)) else v) for k, v in db_fields.items()}
            set_clause = ", ".join(f"{col} = %({col})s" for col in db_fields)
            if "amount" in db_fields:
                # Gaat de voorraad in de app van 0 (of leeg) omhoog, dan zet de sync het boek ook bij Bol weer klaar.
                # In een UPDATE gelden rechts van '=' de oude waarden, dus dit kijkt naar de voorraad van vóór deze wijziging.
                _ensure_bol_restock_column(cur)
                set_clause += (", bol_restock = CASE WHEN COALESCE(books.amount, 0) <= 0 AND COALESCE(%(amount)s, 0) > 0 "
                               "THEN TRUE ELSE COALESCE(books.bol_restock, FALSE) END")
            # Het gewicht is alleen voor onszelf (Boekwinkeltjes kent het niet): daarvoor hoeft niets te worden doorgestuurd.
            push_sql = "" if set(db_fields) <= {"weight_g", "weight_estimated"} else ", pending_push = TRUE"
            cur.execute(
                f"""
                UPDATE books
                SET {set_clause}{push_sql}, local_updated_at = %(now)s
                WHERE id = %(id)s
                """,
                {**db_fields, "now": pd.Timestamp.utcnow(), "id": int(book_id)},
            )
        conn.commit()
    finally:
        conn.close()


    if user_short_name and changed_cols:
        changed_labels = [FIELD_LABELS.get(c, c) for c in changed_cols]
        log_book_activity(user_short_name, book_id, "edited", changed_fields=changed_labels)

    if user_short_name and fields.get("location"):
        _update_last_location(user_short_name, fields["location"])


def create_new_book_draft(fields, user_short_name=None):
    """
    Maakt lokaal een nieuw, nog-niet-bij-Boekwinkeltjes-bestaand boek aan met
    een tijdelijk negatief id (pending_create = TRUE). De eerstvolgende sync
    (of 'Sync boeken nu') maakt 'm echt aan en vervangt het tijdelijke id door
    het echte. Geeft het tijdelijke id terug.
    """
    fields = _strip_title_author({k: v for k, v in fields.items() if k in EDITABLE_BOOK_FIELDS})
    # Zonder verzendformaat kan Boekwinkeltjes het boek niet verkopen: afleiden uit de verzendkosten.
    if fields.get("shipping_format") is None and fields.get("shipping_cost") is not None:
        derived_format = shipping_format_for_new_cost(fields["shipping_cost"], *get_shipping_costs())
        if derived_format is not None:
            fields["shipping_format"] = derived_format
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if "shipping_format" in fields:
                _ensure_shipping_format_column(cur)
            if "weight_g" in fields:
                _ensure_weight_column(cur)
            cur.execute("SELECT COALESCE(MIN(id), 0) FROM books")
            row = cur.fetchone()
            lowest = row[0] if row else 0
            temp_id = min(lowest, 0) - 1

            columns = ["id", "pending_create", "pending_push", "created_via_app"] + list(fields.keys())
            placeholders = ["%(id)s", "TRUE", "FALSE", "TRUE"] + [f"%({k})s" for k in fields.keys()]
            cur.execute(
                f"INSERT INTO books ({', '.join(columns)}) VALUES ({', '.join(placeholders)})",
                {**fields, "id": temp_id},
            )
        conn.commit()
    finally:
        conn.close()

    if user_short_name:
        log_book_activity(user_short_name, temp_id, "created")
        if fields.get("location"):
            _update_last_location(user_short_name, fields["location"])

    return temp_id


def image_identity_urls(img):
    """
    Alle links waaraan je een foto kunt herkennen: de echte links naar Boekwinkeltjes (die blijven
    gelijk, ook als het lokale bestand wordt opgeruimd) en wat er getoond wordt (kan een
    data-URI zijn, voor oudere voorkanten die zo zijn opgeslagen).
    """
    urls = list(img.get("real_urls") or [])
    urls += [img.get("url_large"), img.get("url_medium"), img.get("url_small")]
    return [u for u in urls if u]


def star_url_for(img):
    """
    Wat in books.main_image_url hoort als je een foto met de ster aanwijst: een echte link naar
    Boekwinkeltjes, nooit een data-URI. Een data-URI is de hele afbeelding als tekst, en zet dan
    honderden kB in de boekenrij. None als de foto nog geen echte link heeft (nog niet verwerkt
    door Boekwinkeltjes); die kan dan nog niet worden aangewezen.
    """
    for url in img.get("real_urls") or []:
        if url:
            return url
    return None


def find_main_image_index(images, main_image_url):
    """Welke foto in de lijst is de hoofdafbeelding? De eerste die bij main_image_url past, anders de eerste."""
    if main_image_url:
        for i, img in enumerate(images):
            if main_image_url in image_identity_urls(img):
                return i
    return 0


# ---------- Plaatshouders ("geen omslag beschikbaar") ----------
# Voorbeelden staan op twee plekken: in de repo (dashboard/assets/placeholders/, vast) en in de tabel placeholder_images
# (toegevoegd vanuit de app; de schijf van Streamlit Cloud bewaart niets, daarom de database).
def _ensure_placeholder_table(cur):
    cur.execute(
        "CREATE TABLE IF NOT EXISTS placeholder_images (id BIGSERIAL PRIMARY KEY, name TEXT NOT NULL, image_data BYTEA NOT NULL, "
        "content_type TEXT, added_at TIMESTAMPTZ DEFAULT now())")
    cur.execute("ALTER TABLE placeholder_images ENABLE ROW LEVEL SECURITY")


@st.cache_data(ttl=600, max_entries=5)
def _load_placeholder_rows():
    """De plaatshouders uit de database als lijst {'id', 'name', 'data', 'content_type'}; leeg als de tabel nog niet bestaat."""
    try:
        conn = psycopg2.connect(get_db_url())
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT to_regclass('placeholder_images')")
                if cur.fetchone()[0] is None:
                    return []
                cur.execute("SELECT id, name, image_data, content_type FROM placeholder_images ORDER BY id")
                return [{"id": r[0], "name": r[1], "data": bytes(r[2]), "content_type": r[3] or "image/png"} for r in cur.fetchall()]
        finally:
            conn.close()
    except Exception:
        return []


_placeholder_state = {}


def check_cover_image(data):
    """Als cover_check.check_cover_image, maar ook met de plaatshouders die vanuit de app zijn toegevoegd."""
    rows = _load_placeholder_rows()
    signature = tuple(r["id"] for r in rows)
    if _placeholder_state.get("signature") != signature:   # vingerafdrukken alleen opnieuw berekenen als de lijst is veranderd
        cover_check.set_extra_references([(r["name"], r["data"]) for r in rows])
        _placeholder_state["signature"] = signature
    return cover_check.check_cover_image(data)


def list_placeholder_images():
    """Alle voorbeelden: [{'source': 'repo'|'app', 'id', 'name', 'data', 'content_type'}]; die uit de repo kun je hier niet weghalen."""
    result = []
    try:
        for name in sorted(os.listdir(cover_check.PLACEHOLDER_DIR)):
            if name.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
                with open(os.path.join(cover_check.PLACEHOLDER_DIR, name), "rb") as fh:
                    result.append({"source": "repo", "id": None, "name": name, "data": fh.read(), "content_type": "image/png"})
    except OSError:
        pass
    return result + [{"source": "app", **r} for r in _load_placeholder_rows()]


def add_placeholder_image(name, data, content_type):
    """
    Voegt een voorbeeld van een plaatshouder toe. Geeft (gelukt, melding) terug. Een onleesbaar of te klein plaatje, of een
    plaatje dat al als plaatshouder wordt herkend, wordt niet toegevoegd.
    """
    verdict = check_cover_image(data)
    if verdict == "unreadable":
        return False, t("Dit bestand is geen leesbaar plaatje.")
    if verdict == "too_small":
        return False, "Dit plaatje is te klein om als voorbeeld te dienen."
    if verdict == "placeholder":
        return False, t("Dit plaatje wordt al als plaatshouder herkend; toevoegen is niet nodig.")
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            _ensure_placeholder_table(cur)
            cur.execute("INSERT INTO placeholder_images (name, image_data, content_type) VALUES (%(n)s, %(d)s, %(c)s)",
                        {"n": name, "d": psycopg2.Binary(data), "c": content_type})
        conn.commit()
    finally:
        conn.close()
    _load_placeholder_rows.clear()
    get_all_images.clear()
    return True, ""


def delete_placeholder_image(image_id):
    """Haalt een vanuit de app toegevoegd voorbeeld weer weg."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM placeholder_images WHERE id = %(id)s", {"id": int(image_id)})
        conn.commit()
    finally:
        conn.close()
    _load_placeholder_rows.clear()
    get_all_images.clear()


MAX_WEB_EXTRA = 2   # naast de voorkant gaan er hoogstens twee foto's extra naar de webshop


@st.cache_data(ttl=600, max_entries=5)
def _has_web_extra_column():
    """Bestaat de kolom web_extra al? (foto_webshop.sql in Supabase.) Zonder die kolom werkt alles als vroeger."""
    try:
        conn = psycopg2.connect(get_db_url())
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.columns WHERE table_name IN ('book_images', 'book_uploaded_images') "
                    "AND column_name = 'web_extra'"
                )
                return cur.fetchone()[0] == 2
        finally:
            conn.close()
    except Exception:
        return False


def set_web_extra(book_id, source, ref_id, value):
    """
    Zet een foto wel/niet 'ook op de webshop'. Geeft (gelukt, melding) terug. Hoogstens MAX_WEB_EXTRA foto's per boek; de
    voorkant (eerste foto) staat er altijd al op en kan niet worden aangewezen.
    """
    if not _has_web_extra_column():
        return False, t("De database mist nog de kolom web_extra (voer foto_webshop.sql uit in Supabase).")
    images = get_all_images(book_id)
    if images and images[0]["source"] == source and images[0]["ref_id"] == ref_id:
        return False, t("De voorkant staat altijd op de webshop.")
    if value and sum(1 for i in images[1:] if i.get("web_extra")) >= MAX_WEB_EXTRA:
        return False, t("Er staan al {0} extra foto's op de webshop. Haal eerst een andere weg.", MAX_WEB_EXTRA)
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if source == "uploaded":
                cur.execute("UPDATE book_uploaded_images SET web_extra = %(v)s WHERE id = %(id)s AND book_id = %(b)s",
                            {"v": bool(value), "id": ref_id, "b": int(book_id)})
            else:
                cur.execute("UPDATE book_images SET web_extra = %(v)s WHERE image_id = %(id)s AND book_id = %(b)s",
                            {"v": bool(value), "id": ref_id, "b": int(book_id)})
        conn.commit()
    finally:
        conn.close()
    get_all_images.clear()
    return True, ""


@st.cache_data(ttl=600, max_entries=5)
def _has_front_column():
    """Bestaan de kolommen voor de eigen voorkantkeuze al? (voorkant_keuze.sql in Supabase.)"""
    try:
        conn = psycopg2.connect(get_db_url())
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.columns WHERE (table_name = 'book_images' AND column_name = 'is_front') "
                    "OR (table_name = 'books' AND column_name = 'front_checked_at')"
                )
                return cur.fetchone()[0] == 2
        finally:
            conn.close()
    except Exception:
        return False


def set_front_image(book_id, image_id):
    """
    Wijst een foto aan als voorkant voor de webshop en Bol (image_id=None: weer de eerste foto) en noteert dat de voorkant
    van dit boek is nagekeken. Verandert niets bij Boekwinkeltjes. Geeft (gelukt, melding) terug.
    """
    if not _has_front_column():
        return False, t("De database mist nog de kolommen voor de voorkantkeuze (voer voorkant_keuze.sql uit in Supabase).")
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("UPDATE book_images SET is_front = FALSE WHERE book_id = %(b)s AND is_front", {"b": int(book_id)})
            if image_id is not None:
                cur.execute("UPDATE book_images SET is_front = TRUE WHERE book_id = %(b)s AND image_id = %(i)s",
                            {"b": int(book_id), "i": int(image_id)})
            cur.execute("UPDATE books SET front_checked_at = now() WHERE id = %(b)s", {"b": int(book_id)})
        conn.commit()
    finally:
        conn.close()
    get_all_images.clear()
    return True, ""


REVIEW_COLUMNS = {"front": "front_checked_at", "extra": "web_photos_checked_at"}
REVIEW_MIN_IMAGES = {"front": 2, "extra": 4}   # met drie foto's of minder staan ze toch allemaal op de webshop


@st.cache_resource
def _ensure_web_photos_checked_column():
    """Maakt (eenmalig) de kolom aan waarin staat wanneer de extra webshopfoto's van een boek zijn nagekeken."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            _add_column_if_missing(cur, "books", "web_photos_checked_at", "TIMESTAMPTZ")
        conn.commit()
    finally:
        conn.close()
    return True


def mark_front_checked(book_id, checked=True, mode="front"):
    """Noteert dat de voorkant (mode='front') of de extra webshopfoto's (mode='extra') van dit boek zijn nagekeken."""
    if not _has_front_column():
        return False, t("De database mist nog de kolommen voor de voorkantkeuze (voer voorkant_keuze.sql uit in Supabase).")
    column = REVIEW_COLUMNS[mode]
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE books SET {column} = " + ("now()" if checked else "NULL") + " WHERE id = %(b)s", {"b": int(book_id)})
        conn.commit()
    finally:
        conn.close()
    return True, ""


def mark_fronts_checked(book_ids, mode="front"):
    """Noteert in één keer dat de voorkant (of, met mode='extra', de extra webshopfoto's) van al deze boeken is nagekeken."""
    ids = [int(i) for i in book_ids]
    if not ids or not _has_front_column():
        return
    column = REVIEW_COLUMNS[mode]
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(f"UPDATE books SET {column} = now() WHERE id = ANY(%(ids)s)", {"ids": ids})
        conn.commit()
    finally:
        conn.close()


def set_web_extra_quick(book_id, image_id, value):
    """
    Zet een foto van Boekwinkeltjes wel/niet 'ook op de webshop', voor de pagina Afbeeldingen (één lichte schrijfactie).
    Hoogstens MAX_WEB_EXTRA per boek; de voorkant telt niet mee. Geeft (gelukt, melding) terug.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if value:
                cur.execute("SELECT COUNT(*) FROM book_images WHERE book_id = %(b)s AND web_extra AND NOT is_front AND image_id NOT IN (-1, %(i)s)",
                            {"b": int(book_id), "i": int(image_id)})
                if cur.fetchone()[0] >= MAX_WEB_EXTRA:
                    return False, t("Er zijn al {0} extra foto's gekozen. Haal eerst een andere weg.", MAX_WEB_EXTRA)
            cur.execute("UPDATE book_images SET web_extra = %(v)s WHERE book_id = %(b)s AND image_id = %(i)s",
                        {"v": bool(value), "b": int(book_id), "i": int(image_id)})
        conn.commit()
    finally:
        conn.close()
    get_all_images.clear()
    return True, ""


def get_front_review_books(only_unchecked=True, only_bol=False, search="", limit=15, offset=0, mode="front"):
    """
    Boeken voor de pagina 'Afbeeldingen': op voorraad, met genoeg foto's bij Boekwinkeltjes om iets te kiezen (voorkant: twee,
    extra webshopfoto's: vier). Geeft (boeken, totaal) terug; elk boek is {'id', 'title', 'author', 'checked', 'on_bol',
    'images': [{'image_id', 'src', 'is_front', 'web_extra'}]} met de foto's in de volgorde van Boekwinkeltjes. Nieuwste eerst.
    """
    if mode == "extra":
        _ensure_web_photos_checked_column()
    column = REVIEW_COLUMNS[mode]
    where = ["COALESCE(b.amount, 0) > 0", "b.id > 0",
             f"b.id IN (SELECT book_id FROM book_images WHERE image_id <> -1 GROUP BY book_id HAVING COUNT(*) >= {REVIEW_MIN_IMAGES[mode]})"]
    params = {"limit": int(limit), "offset": int(offset)}
    if only_unchecked:
        where.append(f"b.{column} IS NULL")
    on_bol = "EXISTS (SELECT 1 FROM bol_offer_mapping m WHERE TRIM(m.ean) = TRIM(b.ean) AND COALESCE(m.bol_stock, 0) > 0)"
    if only_bol:
        where.append(on_bol)
    if search.strip():
        where.append("(b.title ILIKE %(q)s OR b.author ILIKE %(q)s OR CAST(b.id AS TEXT) = %(exact)s)")
        params["q"] = f"%{search.strip()}%"
        params["exact"] = search.strip()
    where_sql = " AND ".join(where)
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM books b WHERE {where_sql}", params)
            total = cur.fetchone()[0]
            cur.execute(
                f"SELECT b.id, b.title, b.author, b.{column} IS NOT NULL, {on_bol} FROM books b WHERE {where_sql} "
                "ORDER BY b.listing_date DESC NULLS LAST, b.id DESC LIMIT %(limit)s OFFSET %(offset)s", params)
            books = [{"id": r[0], "title": r[1], "author": r[2], "checked": r[3], "on_bol": r[4], "images": []} for r in cur.fetchall()]
            if books:
                by_id = {b["id"]: b for b in books}
                cur.execute(
                    """
                    SELECT book_id, image_id, url_medium, url_small, url_large, is_front, web_extra,
                           CASE WHEN url_medium IS NULL AND url_small IS NULL AND url_large IS NULL
                                THEN COALESCE(image_medium_data, image_large_data) END
                    FROM book_images WHERE book_id = ANY(%(ids)s) AND image_id <> -1 ORDER BY book_id, position, image_id
                    """, {"ids": list(by_id)})
                for book_id, image_id, url_medium, url_small, url_large, is_front, web_extra, data in cur.fetchall():
                    src = url_medium or url_small or url_large
                    if not src and data:
                        src = f"data:image/jpeg;base64,{base64.b64encode(bytes(data)).decode('ascii')}"
                    by_id[book_id]["images"].append({"image_id": image_id, "src": src, "is_front": bool(is_front),
                                                     "web_extra": bool(web_extra)})
    finally:
        conn.close()
    return books, total


@st.cache_data(ttl=300, max_entries=6)
def get_all_images(book_id):
    """
    Geeft alle afbeeldingen van een boek terug als dicts met url_large/url_medium/url_small,
    plus 'source' ('uploaded' of 'confirmed') en 'ref_id' (nodig om de afbeelding te
    kunnen verwijderen via delete_book_image), in volgorde. Bevat zowel bevestigde
    Boekwinkeltjes-afbeeldingen (URL, of lokaal binair opgeslagen als we ze zelf hebben
    geüpload en teruggehaald) als eigen geüploade originelen die nog niet bevestigd/
    verwerkt zijn (als data-URI).
    """
    book_id = int(book_id)
    results = []
    has_extra = _has_web_extra_column()
    extra_up = "web_extra" if has_extra else "FALSE"
    extra_bi = "web_extra" if has_extra else "FALSE"
    front_bi = "is_front" if _has_front_column() else "FALSE"
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            # Eigen geüploade originelen die nog niet (bevestigd) gepusht zijn
            cur.execute(
                """
                SELECT id, image_data, content_type, pushed_to_boekwinkeltjes, """ + extra_up + """ FROM book_uploaded_images
                WHERE book_id = %(book_id)s
                ORDER BY position ASC, id ASC
                """,
                {"book_id": book_id},
            )
            for row_id, image_data, content_type, pushed, up_extra in cur.fetchall():
                raw_bytes = bytes(image_data)
                data_uri = f"data:{content_type};base64,{base64.b64encode(raw_bytes).decode('ascii')}"
                results.append(
                    {
                        "url_large": data_uri,
                        "url_medium": data_uri,
                        "url_small": data_uri,
                        "real_urls": [],  # nog niet door Boekwinkeltjes verwerkt: er is nog geen echte link
                        "source": "uploaded",
                        "ref_id": row_id,
                        "pushed": bool(pushed),
                        "web_extra": bool(up_extra),
                        "is_placeholder": check_cover_image(raw_bytes) == "placeholder",
                    }
                )

            # Bevestigde afbeeldingen: lokaal binair opgeslagen (eigen upload, teruggehaald)
            # of anders de URL van Boekwinkeltjes zelf (bestaande boeken)
            cur.execute(
                """
                SELECT image_id, url_large, url_medium, url_small, image_large_data, image_medium_data, """ + extra_bi + """, """ + front_bi + """
                FROM book_images
                WHERE book_id = %(book_id)s AND image_id != -1
                ORDER BY position ASC
                """,
                {"book_id": book_id},
            )
            for image_id, url_large, url_medium, url_small, large_data, medium_data, bi_extra, bi_front in cur.fetchall():
                real_urls = [u for u in (url_large, url_medium, url_small) if u]
                if large_data or medium_data:
                    large_src = (
                        f"data:image/jpeg;base64,{base64.b64encode(bytes(large_data)).decode('ascii')}"
                        if large_data
                        else None
                    )
                    medium_src = (
                        f"data:image/jpeg;base64,{base64.b64encode(bytes(medium_data)).decode('ascii')}"
                        if medium_data
                        else None
                    )
                    results.append(
                        {
                            "url_large": large_src or medium_src,
                            "url_medium": medium_src or large_src,
                            "url_small": medium_src or large_src,
                            "real_urls": real_urls,
                            "source": "confirmed",
                            "ref_id": image_id,
                            "web_extra": bool(bi_extra),
                            "is_front": bool(bi_front),
                        }
                    )
                else:
                    results.append(
                        {
                            "url_large": url_large,
                            "url_medium": url_medium,
                            "url_small": url_small,
                            "real_urls": real_urls,
                            "source": "confirmed",
                            "ref_id": image_id,
                            "web_extra": bool(bi_extra),
                            "is_front": bool(bi_front),
                        }
                    )
    finally:
        conn.close()

    # Welke eigen upload is de hoofdfoto? De eerste in de volgorde, want die krijgt Boekwinkeltjes als eerste. Een
    # andere kiezen kan alleen zolang er nog niets van dit boek bij Boekwinkeltjes staat (geen gepushte of
    # bevestigde foto's): daarna is de eerste foto daar al bepaald.
    uploaded = [img for img in results if img["source"] == "uploaded"]
    has_confirmed = any(img["source"] == "confirmed" for img in results)
    can_be_main = bool(uploaded) and not has_confirmed and not any(img["pushed"] for img in uploaded)
    for index, img in enumerate(uploaded):
        img["can_be_main"] = can_be_main
        img["is_main"] = can_be_main and index == 0
    return results


def delete_book_image(book_id, source, ref_id):
    """Verwijdert één afbeelding van een boek — 'source' is 'uploaded' of 'confirmed'
    (zoals teruggegeven door get_all_images), 'ref_id' de bijbehorende id daaruit."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            if source == "uploaded":
                cur.execute(
                    "DELETE FROM book_uploaded_images WHERE id = %(id)s AND book_id = %(book_id)s",
                    {"id": ref_id, "book_id": int(book_id)},
                )
            else:
                cur.execute(
                    "DELETE FROM book_images WHERE book_id = %(book_id)s AND image_id = %(id)s",
                    {"book_id": int(book_id), "id": ref_id},
                )
        conn.commit()
    finally:
        conn.close()


def save_uploaded_images(book_id, images):
    """
    Slaat zelf geüploade afbeeldingen lokaal op, klaar om bij de eerstvolgende
    sync naar Boekwinkeltjes gepusht te worden.
    'images' is een lijst van dicts: {"data": bytes, "content_type": str, "is_main": bool}.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            # Nieuwe foto's komen NA de bestaande: de volgorde (position) bepaalt welke foto Boekwinkeltjes als
            # eerste krijgt en dus als hoofdfoto toont. Zonder dit begon elke nieuwe reeks weer bij 0.
            cur.execute(
                "SELECT COALESCE(MAX(position), -1) + 1 FROM book_uploaded_images WHERE book_id = %(book_id)s",
                {"book_id": int(book_id)},
            )
            start_position = cur.fetchone()[0]
            for offset, img in enumerate(images):
                position = start_position + offset
                extra = bool(img.get("web_extra")) and _has_web_extra_column()
                cur.execute(
                    "INSERT INTO book_uploaded_images (book_id, image_data, content_type, is_main, position, "
                    "pushed_to_boekwinkeltjes" + (", web_extra" if extra else "") + ") "
                    "VALUES (%(book_id)s, %(data)s, %(ct)s, %(main)s, %(pos)s, FALSE" + (", TRUE" if extra else "") + ")",
                    {
                        "book_id": int(book_id),
                        "data": psycopg2.Binary(img["data"]),
                        "ct": img["content_type"],
                        "main": img["is_main"],
                        "pos": position,
                    },
                )
        conn.commit()
    finally:
        conn.close()


def front_upload_allowed(images):
    """
    Mag er nog een voorkant worden gekozen? Alleen zolang er nog niets van dit boek bij Boekwinkeltjes staat: de eerste
    foto daar wordt de hoofdfoto en de API kan dat achteraf niet wijzigen. 'images' is de lijst van get_all_images.
    """
    for img in images:
        if img.get("source") == "confirmed" or img.get("pushed"):
            return False
    return True


def save_front_image(book_id, image):
    """
    Slaat een nieuwe voorkant op als EERSTE foto van het boek (de bestaande eigen uploads schuiven een plaats op en
    zijn geen hoofdfoto meer). Dat kan alleen zolang er nog niets van dit boek bij Boekwinkeltjes staat (geen gepushte
    of bevestigde foto's). Geeft True terug als het gelukt is, anders False (en wordt er niets gewijzigd).
    'image' is {"data": bytes, "content_type": str}.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM book_uploaded_images WHERE book_id = %(book_id)s AND pushed_to_boekwinkeltjes = TRUE",
                {"book_id": int(book_id)},
            )
            already_pushed = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM book_images WHERE book_id = %(book_id)s AND image_id != -1",
                {"book_id": int(book_id)},
            )
            already_confirmed = cur.fetchone()[0]
            if already_pushed or already_confirmed:
                return False
            cur.execute(
                "UPDATE book_uploaded_images SET position = position + 1, is_main = FALSE WHERE book_id = %(book_id)s",
                {"book_id": int(book_id)},
            )
            cur.execute(
                """
                INSERT INTO book_uploaded_images (book_id, image_data, content_type, is_main, position, pushed_to_boekwinkeltjes)
                VALUES (%(book_id)s, %(data)s, %(ct)s, TRUE, 0, FALSE)
                """,
                {"book_id": int(book_id), "data": psycopg2.Binary(image["data"]), "ct": image["content_type"]},
            )
        conn.commit()
        return True
    finally:
        conn.close()


def order_main_first(images, main_index):
    """
    Zet de gekozen hoofdfoto vooraan en markeert alleen die als hoofdfoto. De volgorde bepaalt wat
    Boekwinkeltjes als eerste krijgt, en dus als hoofdfoto toont; de vlag is_main alleen is daarvoor niet
    genoeg. Een ongeldige keuze valt terug op de eerste foto.
    """
    if not images:
        return []
    if not (isinstance(main_index, int) and 0 <= main_index < len(images)):
        main_index = 0
    ordered = [images[main_index]] + [img for i, img in enumerate(images) if i != main_index]
    return [{**img, "is_main": i == 0} for i, img in enumerate(ordered)]


def set_uploaded_main(book_id, upload_id):
    """
    Maakt een eigen upload de hoofdfoto door hem vooraan te zetten. Dat werkt alleen zolang er nog niets van dit boek
    bij Boekwinkeltjes staat (geen gepushte of bevestigde foto's): daarna is de eerste foto daar al bepaald.
    Geeft True terug als het gelukt is, anders False (en wordt er niets gewijzigd).
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM book_uploaded_images WHERE id = %(id)s AND book_id = %(book_id)s",
                {"id": int(upload_id), "book_id": int(book_id)},
            )
            if cur.fetchone()[0] == 0:
                return False
            cur.execute(
                "SELECT COUNT(*) FROM book_uploaded_images WHERE book_id = %(book_id)s AND pushed_to_boekwinkeltjes = TRUE",
                {"book_id": int(book_id)},
            )
            already_pushed = cur.fetchone()[0]
            cur.execute(
                "SELECT COUNT(*) FROM book_images WHERE book_id = %(book_id)s AND image_id != -1",
                {"book_id": int(book_id)},
            )
            already_confirmed = cur.fetchone()[0]
            if already_pushed or already_confirmed:
                return False
            cur.execute(
                """
                WITH ordered AS (
                    SELECT id, ROW_NUMBER() OVER (ORDER BY (id = %(id)s) DESC, position, id) - 1 AS new_position
                    FROM book_uploaded_images WHERE book_id = %(book_id)s
                )
                UPDATE book_uploaded_images u
                SET position = o.new_position, is_main = (u.id = %(id)s)
                FROM ordered o WHERE u.id = o.id
                """,
                {"id": int(upload_id), "book_id": int(book_id)},
            )
        conn.commit()
        return True
    finally:
        conn.close()


def find_placeholder_uploads():
    """
    Zoekt eigen uploads die nog NIET naar Boekwinkeltjes zijn gestuurd en een plaatshouder blijken te zijn
    ("BOOK COVER NOT AVAILABLE"). Geeft een lijst dicts {upload_id, book_id, title, ean}. Alleen kleine plaatjes
    worden opgehaald (een plaatshouder is klein), zodat dit niet alle foto's door de lijn trekt.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.book_id, b.title, b.ean, u.image_data
                FROM book_uploaded_images u JOIN books b ON b.id = u.book_id
                WHERE u.pushed_to_boekwinkeltjes = FALSE AND octet_length(u.image_data) < 200000
                ORDER BY u.book_id, u.position
                """
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    return [
        {"upload_id": r[0], "book_id": r[1], "title": r[2], "ean": r[3]}
        for r in rows
        if check_cover_image(bytes(r[4])) == "placeholder"
    ]


def delete_placeholder_uploads(upload_ids):
    """
    Verwijdert de opgegeven eigen uploads, maar alleen als ze nog niet gepusht zijn én nog steeds een plaatshouder
    zijn (dat wordt hier opnieuw gecontroleerd). Geeft het aantal verwijderde foto's terug.
    """
    ids = [int(i) for i in upload_ids]
    if not ids:
        return 0
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, image_data FROM book_uploaded_images WHERE id = ANY(%(ids)s) AND pushed_to_boekwinkeltjes = FALSE",
                {"ids": ids},
            )
            confirmed = [row[0] for row in cur.fetchall() if check_cover_image(bytes(row[1])) == "placeholder"]
            if not confirmed:
                return 0
            cur.execute(
                "DELETE FROM book_uploaded_images WHERE id = ANY(%(ids)s) AND pushed_to_boekwinkeltjes = FALSE",
                {"ids": confirmed},
            )
            deleted = cur.rowcount
        conn.commit()
        return deleted
    finally:
        conn.close()


@st.cache_resource(ttl=600)
def _boekwinkeltjes_login_session():
    """
    Logt in op de WEBSITE van Boekwinkeltjes (niet de officiële verkoper-API,
    die daar los van staat) en geeft een ingelogde requests.Session terug.
    Gebruikt BOEKWINKELTJES_USERNAME en BOEKWINKELTJES_PASSWORD uit secrets/.env
    (dit is het gewone inlogaccount, niet de API-sleutel). Onofficieel/niet-
    gegarandeerd: dit kan stoppen met werken als de website hun inlogformulier
    wijzigt. Geeft (session, None) bij succes, (None, foutmelding) bij een fout.

    Gecached met cache_resource (niet cache_data, want een Session-object is
    geen data om te serialiseren maar een levende verbinding) zodat niet bij
    elke afzonderlijke ISBN-opzoeking opnieuw hoeft te worden ingelogd.
    """
    username = _get_secret("BOEKWINKELTJES_USERNAME")
    password = _get_secret("BOEKWINKELTJES_PASSWORD")
    if not username or not password:
        return None, "Geen BOEKWINKELTJES_USERNAME/BOEKWINKELTJES_PASSWORD ingesteld in secrets."

    session = requests.Session()
    session.headers.update({"User-Agent": "Mozilla/5.0"})
    try:
        get_resp = session.get("https://www.boekwinkeltjes.nl/login/", timeout=10)
        post_resp = session.post(
            "https://www.boekwinkeltjes.nl/login/",
            data={
                "boekwinkeltje": username,
                "wachtwoord": password,
                "persistentCookie": "yes",
                "form": "login",
                "submit": "Inloggen",
            },
            timeout=10,
            allow_redirects=False,
        )
    except requests.RequestException as e:
        return None, t('Kon niet inloggen bij Boekwinkeltjes: {0}', e)

    if "secureID" not in session.cookies.get_dict():
        # Wat de server precies terugstuurde, zodat te zien is of het een weigering (403, andere pagina) of een echt
        # mislukte inlog is. Geen wachtwoorden of cookiewaarden, alleen statuscodes, de doorverwijzing en de cookienamen.
        detail = (
            f"pagina {get_resp.status_code}, inloggen {post_resp.status_code}"
            f"{' -> ' + post_resp.headers['Location'] if post_resp.headers.get('Location') else ''}"
            f", cookies: {', '.join(sorted(session.cookies.get_dict())) or 'geen'}"
            f", server: {post_resp.headers.get('Server', '?')}"
        )
        if 403 in (get_resp.status_code, post_resp.status_code):
            return None, f"Boekwinkeltjes weigert de verbinding vanaf deze server (403 Forbidden; {detail})."
        return None, t('Inloggen bij Boekwinkeltjes is mislukt: geen sessiecookie ontvangen ({0}). Controleer de gebruikersnaam en het wachtwoord.', detail)
    return session, None


BOEKWINKELTJES_API_BASE = "https://www.boekwinkeltjes.nl/webservice/v1"


def _market_info_via_api(isbn, api_key):
    """
    Marktinfo via het officiële endpoint /books/market/:isbn van de verkoper-API (sinds november 2026; geeft dezelfde gegevens
    als de website). Geeft (data, foutmelding) terug.
    """
    url = f"{BOEKWINKELTJES_API_BASE}/books/market/{isbn}"
    try:
        resp = requests.get(url, headers={"api-key": api_key, "Accept": "application/json"}, timeout=15)
    except requests.RequestException as e:
        return None, t('Kon geen verbinding maken met Boekwinkeltjes: {0}', e)
    if resp.status_code == 404:
        return None, "Geen gegevens gevonden voor dit ISBN."
    if resp.status_code in (401, 403) and "json" not in (resp.headers.get("Content-Type") or "").lower():
        return None, t('Boekwinkeltjes weigert de verbinding vanaf deze server ({0}); dat is een blokkade aan hun kant.', resp.status_code)
    if resp.status_code == 401:
        return None, t("Boekwinkeltjes accepteert de API-sleutel niet (401). Controleer BOEKWINKELTJES_API_KEY_LIVE in de secrets.")
    if not resp.ok:
        return None, t('Boekwinkeltjes gaf een fout terug (status {0}): {1}', resp.status_code, (resp.text or '')[:200])
    try:
        data = resp.json()
    except ValueError:
        return None, f"Boekwinkeltjes gaf geen leesbaar antwoord: {(resp.text or '')[:200]}"
    if isinstance(data, dict) and isinstance(data.get("data"), dict):
        data = data["data"]   # de API pakt antwoorden in 'data' in; de website deed dat niet
    if not isinstance(data, dict):
        return None, f"Onverwacht antwoord van Boekwinkeltjes: {str(data)[:200]}"
    if "offers" in data or "lastSoldDate" in data:
        # De API gebruikt andere namen dan de website: omzetten naar de namen waar de rest van de app mee werkt.
        # Voorbeeld: {"isbn": "...", "offers": 7, "lowestPrice": 9.8, "highestPrice": 17.5,
        #             "lastSoldDate": "2025-11-17 12:46:32", "lastSoldPrice": 15}
        sold_date = str(data.get("lastSoldDate") or "").strip()
        match = re.match(r"(\d{4})-(\d{2})-(\d{2})", sold_date)
        last_order = f"{match.group(3)}-{match.group(2)}-{match.group(1)}" if match else (sold_date or None)
        sold_price = data.get("lastSoldPrice")
        try:
            last_price = "€ " + f"{float(sold_price):.2f}".replace(".", ",") if sold_price is not None else None
        except (TypeError, ValueError):
            last_price = str(sold_price)
        try:
            offers = int(data.get("offers") or 0)
        except (TypeError, ValueError):
            offers = 0
        if offers == 0 and not last_order:
            return None, "Geen gegevens gevonden voor dit ISBN."
        return {
            "status": True,
            "activeAmount": offers,
            "laagste_prijs": data.get("lowestPrice"),
            "hoogste_prijs": data.get("highestPrice"),
            "lastOrder": last_order,
            "lastPrice": last_price if last_order else None,
        }, None
    if not data.get("status") and not any(k in data for k in ("lastOrder", "lastPrice")):
        return None, "Geen gegevens gevonden voor dit ISBN."
    return data, None


def raw_boekwinkeltjes_market_response(isbn):
    """Voor diagnose (Hulp en instellingen): het ruwe antwoord van /books/market/:isbn als tekst, zonder de sleutel."""
    api_key = _get_secret("BOEKWINKELTJES_API_KEY_LIVE")
    if not api_key:
        return t("Geen BOEKWINKELTJES_API_KEY_LIVE in de secrets.")
    url = f"{BOEKWINKELTJES_API_BASE}/books/market/{(isbn or '').strip()}"
    try:
        resp = requests.get(url, headers={"api-key": api_key, "Accept": "application/json"}, timeout=15)
    except requests.RequestException as e:
        return f"Geen verbinding: {e}"
    return f"GET {url}\nstatus {resp.status_code}, {resp.headers.get('Content-Type')}\n\n{(resp.text or '')[:4000]}"


@st.cache_data(ttl=600, max_entries=50)
def lookup_boekwinkeltjes_market_info(isbn):
    """
    Haalt marktinfo (aantal aanbieders, prijsrange, laatste verkoop) op bij Boekwinkeltjes.

    Met een API-sleutel in de secrets (BOEKWINKELTJES_API_KEY_LIVE) gaat dit via het officiële endpoint /books/market/:isbn.
    Zonder sleutel valt het terug op de oude weg: inloggen op de website en het niet-gedocumenteerde adres dat de site zelf
    gebruikt (dat wordt vanaf Streamlit Cloud geblokkeerd).

    Geeft (data, foutmelding) terug: data is None bij een fout (foutmelding legt
    uit wat er misging), of het opgezochte resultaat bij succes (foutmelding None).
    """
    isbn = (isbn or "").strip()
    if not isbn or isbn == "0":
        return None, None

    api_key = _get_secret("BOEKWINKELTJES_API_KEY_LIVE")
    if api_key:
        return _market_info_via_api(isbn, api_key)

    session, error = _boekwinkeltjes_login_session()
    if error:
        return None, error

    rand = random.randint(10_000_000, 99_999_999)
    url = f"https://www.boekwinkeltjes.nl/mbw/boeken/boekinfo/isbnean/{isbn}/rand/{rand}/"
    try:
        resp = session.get(url, timeout=10)
        if not resp.ok:
            return None, t('Boekwinkeltjes gaf een fout terug (status {0}).', resp.status_code)
        data = resp.json()
    except (requests.RequestException, ValueError) as e:
        return None, t('Kon geen verbinding maken: {0}', e)

    if data == "AUTHENTICATION_FAIL" or (isinstance(data, dict) and data.get("error") == "AUTHENTICATION_FAIL"):
        return None, t("Authenticatie mislukt ondanks inloggen — mogelijk is het inlogmechanisme veranderd.")
    if not data.get("status"):
        return None, "Geen gegevens gevonden voor dit ISBN."
    return data, None


ISBNDB_BASE_URL = "https://api2.isbndb.com"


def _log_isbndb_usage(resp):
    """Leest de 'ratelimit'-header van een ISBNdb-antwoord en logt het resterende dagquotum."""
    header = resp.headers.get("ratelimit") or resp.headers.get("RateLimit")
    if not header:
        return
    match = re.search(r'"daily"\s*;\s*r=(\d+)', header)
    if not match:
        return
    remaining = int(match.group(1))
    try:
        conn = psycopg2.connect(get_db_url())
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "INSERT INTO isbndb_usage_log (daily_remaining) VALUES (%(r)s)",
                    {"r": remaining},
                )
            conn.commit()
        finally:
            conn.close()
    except psycopg2.Error:
        pass


def get_isbndb_usage_history(limit=200):
    """Geschiedenis van het resterende ISBNdb-dagquotum, oudste eerst (voor een grafiek)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT checked_at, daily_remaining FROM isbndb_usage_log ORDER BY checked_at DESC LIMIT %(limit)s",
                {"limit": limit},
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    rows.reverse()  # oudste eerst voor de grafiek
    return [{"checked_at": r[0], "daily_remaining": r[1]} for r in rows]


def lookup_isbndb(isbn):
    """
    Haalt boekgegevens (en, indien je plan dat ondersteunt, actuele prijzen van
    diverse externe aanbieders) op bij ISBNdb.com — een betaalde, voor dit doel
    bedoelde bibliografische databank (geen scraping). Vereist ISBNDB_API_KEY
    in secrets/.env. Geeft None terug bij een fout of onbekend ISBN.
    """
    isbn = (isbn or "").strip()
    if not isbn or isbn == "0":
        return None

    api_key = _get_secret("ISBNDB_API_KEY")
    if not api_key:
        return None

    try:
        resp = requests.get(
            f"{ISBNDB_BASE_URL}/book/{isbn}",
            headers={"Authorization": api_key, "Accept": "application/json"},
            params={"with_prices": "1"},
            timeout=15,
        )
    except requests.RequestException:
        return None

    _log_isbndb_usage(resp)

    if not resp.ok:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None

    book = data.get("book") or {}
    if not book:
        return None

    result = {}
    if book.get("title"):
        result["title"] = book["title"]
    if book.get("authors"):
        result["authors"] = book["authors"]
    if book.get("publisher"):
        result["publisher"] = book["publisher"]
    if book.get("language"):
        result["language"] = book["language"]
    if book.get("pages"):
        result["pages"] = book["pages"]
    if book.get("binding"):
        result["binding"] = book["binding"]
    if book.get("dimensions"):
        result["dimensions_raw"] = book["dimensions"]
    # Gewicht: eerst het gestructureerde veld ({"weight": {"unit": "pounds", "value": 1.1}}), anders uit de tekst 'Weight: 1.1 Pounds'
    _w = (book.get("dimensions_structured") or {}).get("weight") if isinstance(book.get("dimensions_structured"), dict) else None
    _weight_g = parse_weight_to_grams(_w.get("value"), _w.get("unit")) if isinstance(_w, dict) else None
    if _weight_g is None and book.get("dimensions") and "weight" in str(book["dimensions"]).lower():
        _weight_g = parse_weight_to_grams(book["dimensions"])
    if _weight_g is None and book.get("weight"):
        _weight_g = parse_weight_to_grams(book["weight"])
    if _weight_g:
        result["weight_g"] = _weight_g
    date_published = book.get("date_published")
    if date_published:
        year_match = re.search(r"\d{4}", str(date_published))
        if year_match:
            result["year"] = year_match.group(0)
    synopsis = book.get("synopsis") or book.get("overview") or book.get("excerpt")
    if synopsis:
        result["description"] = synopsis
    if book.get("image"):
        result["cover_url"] = book["image"]
    if book.get("subjects"):
        result["subjects"] = book["subjects"]

    prices = []
    for p in book.get("prices") or []:
        condition = (p.get("condition") or "").strip()
        if condition.lower() == "rent":
            continue
        price_str = (p.get("price") or "").strip()
        if not price_str:
            continue
        currency_symbol = "$"
        for sym in ("$", "€", "£"):
            if price_str.startswith(sym):
                currency_symbol = sym
                price_str = price_str[len(sym):]
                break
        try:
            price_str = f"{currency_symbol}{float(price_str):.2f}".replace(".", ",")
        except ValueError:
            price_str = f"{currency_symbol}{price_str}"
        merchant = p.get("merchant") or "onbekende aanbieder"
        prices.append(f"{merchant}: {price_str}")
    if prices:
        result["prices"] = prices

    return result if result else None


# ---------- Taalcode voor Boekwinkeltjes ----------
# Boekwinkeltjes accepteert bij "language" maximaal 2 tekens (of MET voor meertalig, maar dat sturen we nooit).
# Deze tabel staat bewust ook in dashboard/common.py (aparte map, geen gedeelde module): wijzig je er één, wijzig dan ook de ander.
_BW_LANG_ALIASES = {
    "nl": ("nl", "nederlands", "dutch", "dut", "nld", "vlaams", "flemish"),
    "en": ("en", "engels", "english", "eng", "gb", "gbr", "uk", "us", "usa"),
    "de": ("de", "duits", "german", "deutsch", "ger", "deu"),
    "fr": ("fr", "frans", "french", "français", "francais", "fre", "fra"),
    "es": ("es", "spaans", "spanish", "español", "espanol", "spa"),
    "it": ("it", "italiaans", "italian", "italiano", "ita"),
    "la": ("la", "latijn", "latin", "lat"),
    "fy": ("fy", "fries", "frisian", "fry"),
    "pt": ("pt", "portugees", "portuguese", "por"),
    "sv": ("sv", "zweeds", "swedish", "swe"),
    "da": ("da", "deens", "danish", "dan", "dk"),
    "no": ("no", "noors", "norwegian", "nor", "nb", "nn"),
    "ru": ("ru", "russisch", "russian", "rus"),
    "pl": ("pl", "pools", "polish", "pol"),
    "cs": ("cs", "tsjechisch", "czech", "ces", "cze"),
    "hu": ("hu", "hongaars", "hungarian", "hun"),
    "el": ("el", "grieks", "greek", "ell", "gre"),
    "tr": ("tr", "turks", "turkish", "tur"),
    "af": ("af", "afrikaans", "afr"),
    "id": ("id", "indonesisch", "indonesian", "ind"),
    "ja": ("ja", "japans", "japanese", "jpn", "jp"),
    "zh": ("zh", "chinees", "chinese", "chi", "zho"),
    "he": ("he", "hebreeuws", "hebrew", "heb"),
    "ar": ("ar", "arabisch", "arabic", "ara"),
}
_BW_LANG_LOOKUP = {alias: code for code, names in _BW_LANG_ALIASES.items() for alias in names}
_BW_MULTI = {"met", "multi", "multilingual", "meertalig", "mehrsprachig", "multilingue", "poly"}


def _map_language_to_boekwinkeltjes(raw):
    """
    Zet een taalwaarde (naam, code, of een rijtje als "nl/en") om naar de tweeletterige code die Boekwinkeltjes
    accepteert. Meertalig (MET of meerdere talen): "en" als Engels erbij zit, anders de eerste herkende taal; staat er
    alleen "meertalig" zonder talen, dan "en". Onbekend: None (het veld wordt dan niet meegestuurd,
    zodat het boek toch wordt aangemaakt).
    """
    import re as _re
    text = (raw or "").strip().lower()
    if not text:
        return None
    if text in _BW_MULTI:
        return "en"
    codes = []
    for part in _re.split(r"[/,;&+|]| en | and | und | et ", text):
        part = part.strip().strip(".")
        part = _re.split(r"[-_]", part)[0]   # pt-BR -> pt
        if not part:
            continue
        if part in _BW_MULTI:
            return "en"
        code = _BW_LANG_LOOKUP.get(part)
        if not code and len(part) == 2 and part.isalpha():
            code = part   # onbekende maar geldige tweeletterige code laten we staan
        if code and code not in codes:
            codes.append(code)
    if not codes:
        return None
    return "en" if "en" in codes else codes[0]


_DIMENSION_UNIT_TO_CM = {
    "cm": 1.0, "centimeter": 1.0, "centimeters": 1.0,
    "mm": 0.1, "millimeter": 0.1, "millimeters": 0.1,
    "in": 2.54, "inch": 2.54, "inches": 2.54, '"': 2.54,
}


def _dimension_value_to_cm(value, unit):
    """Zet één maat + eenheid om naar centimeters, afgerond op 1 decimaal."""
    factor = _DIMENSION_UNIT_TO_CM.get((unit or "cm").strip().lower())
    if factor is None or value is None:
        return None
    return round(value * factor, 1)


def _parse_single_dimension_string(text):
    """Parst een losse maat als '24.00 cm' of '9.21 in' naar centimeters."""
    if not text:
        return None
    match = re.search(r"([\d]+[.,]?[\d]*)\s*(cm|mm|in|inch|inches)\b", str(text), re.IGNORECASE)
    if not match:
        return None
    try:
        value = float(match.group(1).replace(",", "."))
    except ValueError:
        return None
    return _dimension_value_to_cm(value, match.group(2))


def _parse_combined_dimensions_string(text):
    """
    Parst een gecombineerde maatvoering als '9.21 x 6.14 x 0.96 inches' (of met
    '×') naar een lijst van waarden in centimeters. Gebruikt bij bronnen (zoals
    ISBNdb) die lengte/breedte/dikte als één vrije-tekst-veld teruggeven, met
    maar één eenheid voor alle getallen samen.
    """
    if not text:
        return []
    text = str(text)
    unit_match = re.search(r"(cm|mm|inch|inches|in)\b", text, re.IGNORECASE)
    unit = unit_match.group(1) if unit_match else "cm"
    numbers = re.findall(r"\d+[.,]?\d*", text)
    values = []
    for n in numbers:
        try:
            cm_value = _dimension_value_to_cm(float(n.replace(",", ".")), unit)
        except ValueError:
            continue
        if cm_value:
            values.append(cm_value)
    return values


def _assign_length_width_thickness(values):
    """
    Sorteert 2 of 3 cm-waarden en wijst ze toe volgens een vaste regel (bronnen
    zijn niet altijd consistent in wat ze zelf 'hoogte'/'breedte'/'dikte'
    noemen): de hoogste waarde is de lengte, de laagste de dikte, en (bij 3
    waarden) wat overblijft is de breedte. Geeft (lengte, breedte, dikte) terug,
    met None voor wat niet te bepalen was.
    """
    clean_values = sorted((v for v in values if v and v > 0), reverse=True)
    if len(clean_values) < 2:
        return None, None, None
    if len(clean_values) == 2:
        return clean_values[0], None, clean_values[1]
    return clean_values[0], clean_values[1], clean_values[2]


BUSSTUK_LENGTH_LIMIT_CM = 37
BUSSTUK_THICKNESS_LIMIT_CM = 2.2
# Grenzen waarbinnen een gevonden afmeting nog geloofwaardig is voor een boek —
# daarbuiten vertrouwen we de bron niet (bronnen zoals ISBNdb geven afmetingen
# soms in een niet-standaard of dubbelzinnige vorm, wat tot absurde waarden kan
# leiden, bijv. een 'boek' van 2 meter lang).
PLAUSIBLE_LENGTH_RANGE_CM = (5, 45)
PLAUSIBLE_THICKNESS_RANGE_CM = (0.2, 8)


SHIPPING_DEFAULT_BRIEFPOST = 3.95
SHIPPING_DEFAULT_PAKKETPOST = 7.25


@st.cache_data(ttl=300, max_entries=5)
def get_shipping_costs():
    """
    De verzendkosten voor briefpost (busstuk) en pakketpost, als (briefpost,
    pakketpost) in euro's. Instelbaar op 'Hulp en instellingen' (opgeslagen in
    app_settings), zodat een prijswijziging van de vervoerder geen codewijziging
    vraagt. Is er nog niets ingesteld, of is een waarde onleesbaar of niet groter
    dan 0, dan geldt het standaardbedrag (3,95 resp. 7,25).
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT key, value FROM app_settings WHERE key IN (%s, %s)",
                ("bw_shipping_briefpost", "bw_shipping_pakketpost"),
            )
            stored = dict(cur.fetchall())
    finally:
        conn.close()

    def _amount(key, default):
        try:
            value = float(str(stored.get(key)).replace(",", "."))
        except ValueError:
            return default
        return round(value, 2) if 0 < value < 1000 else default

    return (
        _amount("bw_shipping_briefpost", SHIPPING_DEFAULT_BRIEFPOST),
        _amount("bw_shipping_pakketpost", SHIPPING_DEFAULT_PAKKETPOST),
    )


def shipping_amount_label(amount):
    """3.75 -> '3,75': zoals een bedrag in de keuzelijst met verzendkosten staat."""
    return f"{amount:.2f}".replace(".", ",")


@st.cache_data(ttl=300, max_entries=3)
def get_heavy_shipping_cost():
    """
    Een apart bedrag voor zware pakketten bestaat niet meer: in Nederland kost een pakket tot 10 kg hetzelfde, dus de klasse
    'zwaar' (vanaf 2 kg) heeft bij Boekwinkeltjes het pakketbedrag. Het verschil geldt alleen voor het buitenland (webshop,
    WEBSHOP_SHIPPING_RATES). De functie blijft bestaan en geeft altijd None.
    """
    return None


def shipping_options_labels(briefpost_eur, pakketpost_eur):
    """De keuzelijst voor de verzendkosten: 'Vrije invoer' plus de ingestelde bedragen (brief, pakket en eventueel zwaar), van laag naar hoog."""
    amounts = {round(briefpost_eur, 2), round(pakketpost_eur, 2)}
    heavy = get_heavy_shipping_cost()
    if heavy:
        amounts.add(heavy)
    return ["Vrije invoer"] + [shipping_amount_label(amount) for amount in sorted(amounts)]


# ---------- Gewicht van een boek en de verzendklasse die daarbij hoort ----------

WEIGHT_PLAUSIBLE_G = (20, 10000)   # buiten dit bereik is een gevonden gewicht vrijwel zeker onzin (eenheid fout of verkeerd veld)
PACKAGING_DEFAULT_MAIL_G = 70       # envelop voor een brievenbuspakje
PACKAGING_DEFAULT_PARCEL_G = 150    # doos of envelop voor een pakje
MAILBOX_MAX_G = 1000                # een brievenbuspakje weegt hooguit 1 kg
MAILBOX_MAX_BOOK_G = 600            # het gewicht kiest alleen de brievenbus voor boeken tot 600 g: zwaardere boeken zijn vaak te dik (max 3,2 cm)
PARCEL_MAX_G = 2000                 # vanaf 2 kg is het een zwaar pakket

_WEIGHT_UNITS = (
    ("kilogram", 1000.0), ("kilo", 1000.0), ("kg", 1000.0), ("gram", 1.0), ("grams", 1.0), ("gr", 1.0), ("g", 1.0),
    ("pounds", 453.592), ("pound", 453.592), ("lbs", 453.592), ("lb", 453.592), ("ounces", 28.3495), ("ounce", 28.3495), ("oz", 28.3495),
)


def parse_weight_to_grams(value, unit=None):
    """
    Zet een gewicht uit een externe bron om naar hele grammen. Herkent '1.1 Pounds', '12 ounces', '500 g', '0,5 kg',
    'Weight: 1.1 Pounds' en een kaal getal met een eenheid in 'unit'. Een kaal getal zonder eenheid: tot 10 geldt als kilo,
    anders als gram. Buiten WEIGHT_PLAUSIBLE_G geeft None.
    """
    if value is None:
        return None
    text = str(value).strip().lower().replace(",", ".")
    if unit:
        text = f"{text} {str(unit).strip().lower()}"
    m = re.search(r"weight\W*([\d.]+)\s*([a-z]+)?", text) or re.search(r"([\d.]+)\s*([a-z]+)?", text)
    if not m:
        return None
    try:
        number = float(m.group(1).rstrip("."))
    except ValueError:
        return None
    word = (m.group(2) or "").strip()
    factor = None
    for name, f in _WEIGHT_UNITS:
        if word == name:
            factor = f
            break
    if factor is None:
        factor = 1000.0 if number < 10 else 1.0
    grams = int(round(number * factor))
    return grams if WEIGHT_PLAUSIBLE_G[0] <= grams <= WEIGHT_PLAUSIBLE_G[1] else None


PAPER_G_PER_M2 = 90
_SHEET_M2 = {"A5": 0.148 * 0.210, "A4": 0.210 * 0.297}
_COVER_G_A5 = {"paperback": 40, "gebonden": 225}   # omslag: paperback 40 g, gebonden 225 g (A5); A4 naar verhouding van de oppervlakte
_PAGES_RE = re.compile(r"(\d{1,5})\s*(?:pp|pag|pagina'?s|blz)\b\.?", re.I)
_HARD_RE = re.compile(r"\b(gebonden|hardcover|hardback)\b", re.I)
_SOFT_RE = re.compile(r"\b(paperback|softcover|pocket)\b", re.I)


def parse_pages_binding(short_description, pages_value=None):
    """(aantal pagina's of None, 'paperback' / 'gebonden' of None) uit Bijzonderheden ('2019, 300pp, gebonden'); pages_value is een
    al bekend aantal (bijv. uit Bol of books.pages) en gaat voor."""
    text = str(short_description or "")
    pages = None
    try:
        if pages_value and int(float(str(pages_value))) > 0:
            pages = int(float(str(pages_value)))
    except (TypeError, ValueError):
        pages = None
    if pages is None:
        m = _PAGES_RE.search(text)
        pages = int(m.group(1)) if m else None
    kind = "gebonden" if _HARD_RE.search(text) else ("paperback" if _SOFT_RE.search(text) else None)
    return pages, kind


def estimate_weight_g(pages, kind, big=False):
    """
    Geschat gewicht in gram uit pagina's en vorm: papier van 90 g/m², een blad is twee pagina's, formaat A5 voor een busstuk
    en A4 voor een groter boek, plus de omslag (paperback 40 g, gebonden 225 g bij A5; bij A4 naar verhouding van de oppervlakte).
    None als pagina's of vorm ontbreken of de uitkomst onwaarschijnlijk is.
    """
    if not pages or kind not in _COVER_G_A5 or pages <= 0 or pages > 5000:
        return None
    size = "A4" if big else "A5"
    area = _SHEET_M2[size]
    paper = (pages / 2.0) * area * PAPER_G_PER_M2
    cover = _COVER_G_A5[kind] * (area / _SHEET_M2["A5"])
    grams = int(round(paper + cover))
    return grams if WEIGHT_PLAUSIBLE_G[0] <= grams <= WEIGHT_PLAUSIBLE_G[1] else None


@st.cache_data(ttl=300, max_entries=3)
def get_packaging_weights():
    """(gewicht envelop brievenbuspakje, gewicht doos/envelop pakje) in gram; instelbaar op 'Hulp en instellingen'."""
    def _g(key, default):
        try:
            v = int(float(str(get_setting(key, "")).replace(",", ".")))
        except ValueError:
            return default
        return v if 0 <= v < 5000 else default
    return _g("weight_pack_mail_g", PACKAGING_DEFAULT_MAIL_G), _g("weight_pack_parcel_g", PACKAGING_DEFAULT_PARCEL_G)


# De drie verzendklassen van een boek. Ze worden opgeslagen als Boekwinkeltjes-verzendformaat (books.shipping_format):
# 1 = Brievenbuspakje, 3 = Normaal pakket (onder 2 kg), 4 = Groot of zwaar pakket. De verzendkosten volgen uit de klasse.
SHIPPING_CLASS_LABELS = {
    1: "Kan door brievenbus",
    3: "Kan niet door brievenbus, onder 2 kg",
    4: "Kan niet door brievenbus, zwaarder",
}
SHIPPING_CLASS_CHOICES = [1, 3, 4]


def shipping_class_label(cls):
    return t(SHIPPING_CLASS_LABELS.get(cls, SHIPPING_CLASS_LABELS[3]))


def shipping_class_of_format(fmt, cost=None):
    """De klasse (1, 3 of 4) bij een verzendformaat; 2 (Klein pakket) telt als 3. Zonder (bruikbaar) formaat beslist het bedrag; zonder
    beide geldt 3, het veilige 'kan niet door de brievenbus'."""
    try:
        if fmt is not None and not pd.isna(fmt):
            f = int(fmt)
            if f == 1:
                return 1
            if f in (2, 3):
                return 3
            if f == 4:
                return 4
    except (TypeError, ValueError):
        pass
    derived = shipping_format_for_new_cost(cost, *get_shipping_costs())
    return derived if derived in (1, 3, 4) else 3


def shipping_format_for_weight(weight_g):
    """De klasse die het gewicht (plus verpakking) aangeeft: 4 vanaf 2 kg, 3 als het niet in een brievenbuspakje van 1 kg past, anders 1.
    None als het gewicht onbekend is: dan beslist het gewicht niets."""
    try:
        w = int(weight_g or 0)
    except (TypeError, ValueError):
        return None
    if w <= 0:
        return None
    pack_mail, pack_parcel = get_packaging_weights()
    if w + pack_parcel >= PARCEL_MAX_G:
        return 4
    if w + pack_mail > MAILBOX_MAX_G:
        return 3
    if w > MAILBOX_MAX_BOOK_G:
        return None   # 600 g tot net onder 1 kg: te dik om op gewicht naar de brievenbus te sturen, maar ook niet zeker te zwaar
    return 1


def shipping_cost_for_format(fmt):
    """Het verzendbedrag van een klasse, uit de instellingen: brief (1), zwaar (4, anders pakketpost) of pakketpost (3)."""
    briefpost, pakketpost = get_shipping_costs()
    if fmt == 1:
        return round(float(briefpost), 2)
    if fmt == 4:
        return get_heavy_shipping_cost() or round(float(pakketpost), 2)
    return round(float(pakketpost), 2)


def shipping_class_for_weight(weight_g):
    """
    De verzendklasse die het gewicht MINIMAAL vraagt: 'heavy' (zwaar pakket, 2 kg of meer inclusief verpakking), 'parcel'
    (past met verpakking niet meer in een brievenbuspakje van 1 kg) of None (onbekend of licht: het gewicht dwingt niets af).
    Het gewicht verhoogt de klasse alleen, het verlaagt hem nooit: de dikte (3,2 cm voor de brievenbus) kennen we niet altijd.
    """
    try:
        w = int(weight_g or 0)
    except (TypeError, ValueError):
        return None
    if w <= 0:
        return None
    pack_mail, pack_parcel = get_packaging_weights()
    if w + pack_parcel >= PARCEL_MAX_G:
        return "heavy"
    if w + pack_mail > MAILBOX_MAX_G:
        return "parcel"
    return None


def shipping_cost_for_class(cls, briefpost_eur, pakketpost_eur):
    """Het verzendbedrag van een klasse uit shipping_class_for_weight: 'heavy' alleen als dat bedrag is ingesteld, anders pakketpost."""
    if cls == "heavy":
        return get_heavy_shipping_cost() or pakketpost_eur
    if cls == "parcel":
        return pakketpost_eur
    return None


def determine_busstuk(length_cm, thickness_cm, briefpost_eur, pakketpost_eur):
    """
    Bepaalt of een boek met deze afmetingen als 'busstuk' (briefpost) kan worden
    verstuurd of als pakket moet, en welke verzendkosten daarbij default zijn:
    de ingestelde briefpost-kosten bij een busstuk, de pakketpost-kosten bij een
    pakket. De bedragen komen uit de instellingen (zie get_shipping_costs).

    Zijn er geen afmetingen bekend, of vallen ze buiten wat fysiek geloofwaardig
    is voor een boek, dan wordt dat niet gegokt: het HOOGSTE van de twee
    bedragen wordt dan als veilige default gekozen (liever een keer iets te veel
    in rekening gebracht dan marge verliezen aan te lage verzendkosten).

    Geeft (is_busstuk, shipping_cost, toelichtende tekst) terug. is_busstuk is
    None als er niets geloofwaardigs bekend is; shipping_cost en de tekst zijn
    altijd gevuld.
    """
    plausible = (
        length_cm is not None and thickness_cm is not None
        and PLAUSIBLE_LENGTH_RANGE_CM[0] <= length_cm <= PLAUSIBLE_LENGTH_RANGE_CM[1]
        and PLAUSIBLE_THICKNESS_RANGE_CM[0] <= thickness_cm <= PLAUSIBLE_THICKNESS_RANGE_CM[1]
    )
    if not plausible:
        message = t("⚠️ Het is onbekend hoe lang en dik het boek is, controleer de gekozen verzendkosten goed.")
        if length_cm is not None and thickness_cm is not None:
            # Niet zomaar stilzwijgend verwerpen: de genegeerde waarde laten zien,
            # zodat jij een duidelijk foute waarde ook kunt zien en kunt melden.
            length_str = f"{length_cm:.1f}".replace(".", ",")
            thickness_str = f"{thickness_cm:.1f}".replace(".", ",")
            message += f" (Gevonden maar genegeerd, want niet geloofwaardig: {length_str} cm lang x {thickness_str} cm dik.)"
        return None, max(briefpost_eur, pakketpost_eur), message

    is_busstuk = not (length_cm > BUSSTUK_LENGTH_LIMIT_CM or thickness_cm > BUSSTUK_THICKNESS_LIMIT_CM)
    shipping_cost = briefpost_eur if is_busstuk else pakketpost_eur
    length_str = f"{length_cm:.1f}".replace(".", ",")
    thickness_str = f"{thickness_cm:.1f}".replace(".", ",")
    soort = "busstuk" if is_busstuk else "pakket"
    emoji = "✉️" if is_busstuk else "📦"
    message = f"{emoji} Het boek is waarschijnlijk {length_str} cm lang en {thickness_str} cm dik, dan is het een {soort}."
    return is_busstuk, shipping_cost, message


def _strip_html(text):
    """
    Haalt HTML-codes uit tekst (bijv. <p>, </p>, <em>, <br>) — van het hele stuk
    tussen < en > wordt alles vervangen door een spatie, waarna meerdere spaties
    achter elkaar worden teruggebracht tot één.
    """
    if not text:
        return text
    without_tags = re.sub(r"<[^>]*>", " ", text)
    return re.sub(r" {2,}", " ", without_tags).strip()


@st.cache_data(ttl=3600, max_entries=20)
def _download_cover(url):
    """Haalt een omslagplaatje op. Geeft (bytes, content_type), of None als het niet lukt."""
    try:
        resp = requests.get(url, timeout=10)
    except requests.RequestException:
        return None
    if resp.ok and resp.content:
        return resp.content, resp.headers.get("Content-Type", "image/jpeg")
    return None


def pick_cover(candidates, open_library_url=None):
    """
    Probeert de omslag-bronnen in volgorde (lijst van (naam, url)) en neemt de eerste die een echte omslag is.
    Een plaatshouder zoals "BOOK COVER NOT AVAILABLE", een onleesbaar of te klein plaatje wordt overgeslagen en
    de volgende bron is aan de beurt; zo komt zo'n plaatje nooit als foto bij een boek terecht en gaat het niet
    naar Boekwinkeltjes. Open Library komt als laatste terugval. Geeft
    {'bytes', 'content_type', 'source', 'rejected'} terug; 'rejected' is een lijst van (bron, reden).
    """
    rejected = []
    sources = list(candidates)
    if open_library_url:
        sources.append(("Open Library", open_library_url))
    for name, url in sources:
        downloaded = _download_cover(url)
        if not downloaded:
            continue
        verdict = check_cover_image(downloaded[0])
        if verdict == "ok":
            return {"bytes": downloaded[0], "content_type": downloaded[1], "source": name, "rejected": rejected}
        rejected.append((name, verdict))
    return {"bytes": None, "content_type": None, "source": None, "rejected": rejected}


# Onthouden (10 min): elke keuze in een keuzelijst laadt de pagina opnieuw, en dit zijn drie live opzoekingen
# (ISBNdb, Google Books, Open Library). Zonder dit wacht je daar bij elke klik opnieuw op.
@st.cache_data(ttl=600, show_spinner=False, max_entries=50)
def lookup_book_metadata_external(isbn):
    """
    Haalt boekgegevens (titel, auteur, uitgever, taal, omslagfoto, beschrijving,
    en eventueel externe prijzen) op — eerst via ISBNdb.com (betaald, voor dit
    doel bedoeld), aangevuld met Google Books en Open Library voor wat ISBNdb
    niet gaf. Geen scraping van commerciële platforms zoals Bol.com/Amazon/
    AbeBooks. Geeft None terug als er niets bruikbaars is gevonden.
    """
    isbn = (isbn or "").strip()
    if not isbn or isbn == "0":
        return None

    result = {}
    cover_candidates = []  # (bron, url) in volgorde van voorkeur; zie pick_cover

    # 1) ISBNdb eerst — vaak Nederlandstalige beschrijvingen en heeft ook prijzen
    isbndb_data = lookup_isbndb(isbn)
    if isbndb_data:
        if isbndb_data.get("title"):
            result["title"] = isbndb_data["title"]
        if isbndb_data.get("authors"):
            result["author"] = ", ".join(isbndb_data["authors"])
        if isbndb_data.get("publisher"):
            result["publisher"] = isbndb_data["publisher"]
        if isbndb_data.get("language"):
            result["language"] = _map_language_to_boekwinkeltjes(isbndb_data["language"])
        if isbndb_data.get("description"):
            result["description"] = isbndb_data["description"]
        if isbndb_data.get("cover_url"):
            cover_candidates.append(("ISBNdb", isbndb_data["cover_url"]))
        if isbndb_data.get("prices"):
            result["prices"] = isbndb_data["prices"]
        if isbndb_data.get("subjects"):
            result["subjects"] = isbndb_data["subjects"]
        if isbndb_data.get("dimensions_raw"):
            result["_isbndb_dimension_candidates"] = _parse_combined_dimensions_string(
                isbndb_data["dimensions_raw"]
            )
        bijz_parts = []
        if isbndb_data.get("year"):
            bijz_parts.append(str(isbndb_data["year"]))
        if isbndb_data.get("pages"):
            bijz_parts.append(f"{isbndb_data['pages']}pp")
        if isbndb_data.get("binding"):
            bijz_parts.append(str(isbndb_data["binding"]).lower())
        if bijz_parts:
            result["bijz"] = ", ".join(bijz_parts[:2]) + (f", {bijz_parts[2]}" if len(bijz_parts) > 2 else "")
        result["source"] = "ISBNdb"

    # 2) Google Books vult aan wat ISBNdb niet gaf
    try:
        resp = requests.get(
            "https://www.googleapis.com/books/v1/volumes",
            params={"q": f"isbn:{isbn}"},
            timeout=10,
        )
        if resp.ok:
            data = resp.json()
            items = data.get("items") or []
            if items:
                info = items[0].get("volumeInfo", {})
                image_links = info.get("imageLinks") or {}
                cover_url = (
                    image_links.get("extraLarge")
                    or image_links.get("large")
                    or image_links.get("medium")
                    or image_links.get("small")
                    or image_links.get("thumbnail")
                    or image_links.get("smallThumbnail")
                )
                if cover_url:
                    cover_url = cover_url.replace("http://", "https://").replace("&edge=curl", "")
                if info.get("description") and "description" not in result:
                    result["description"] = info["description"]
                if cover_url:
                    cover_candidates.append(("Google Books", cover_url))
                gb_dimensions = info.get("dimensions") or {}
                google_dim_candidates = [
                    _parse_single_dimension_string(gb_dimensions.get("height")),
                    _parse_single_dimension_string(gb_dimensions.get("width")),
                    _parse_single_dimension_string(gb_dimensions.get("thickness")),
                ]
                if any(google_dim_candidates):
                    result["_google_dimension_candidates"] = google_dim_candidates
                result.setdefault("source", "Google Books")
    except (requests.RequestException, ValueError):
        pass

    # 3) De omslagfoto: de bronnen in volgorde proberen (ISBNdb, Google Books en als laatste Open Library) en de
    # eerste nemen die een echte omslag is. Een plaatshouder als "BOOK COVER NOT AVAILABLE" wordt overgeslagen
    # (zie cover_check); anders komt die als foto bij het boek en gaat hij naar Boekwinkeltjes.
    cover = pick_cover(cover_candidates, open_library_url=f"https://covers.openlibrary.org/b/isbn/{isbn}-L.jpg")
    if cover["bytes"]:
        result["cover_bytes"] = cover["bytes"]
        result["cover_content_type"] = cover["content_type"]
        result["cover_source"] = cover["source"]
        if cover["source"] == "Open Library":
            result.setdefault("source", "Open Library")
    else:
        placeholders = [name for name, verdict in cover["rejected"] if verdict == "placeholder"]
        if placeholders:
            result["cover_rejected"] = placeholders

    if "weight_g" not in result:
        try:
            resp = requests.get(
                "https://openlibrary.org/api/books",
                params={"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"},
                timeout=10,
            )
            if resp.ok:
                _ol = (resp.json() or {}).get(f"ISBN:{isbn}") or {}
                _ol_weight = parse_weight_to_grams(_ol.get("weight")) if _ol.get("weight") else None
                if _ol_weight:
                    result["weight_g"] = _ol_weight
        except (requests.RequestException, ValueError):
            pass

    if "description" not in result:
        try:
            resp = requests.get(
                "https://openlibrary.org/api/books",
                params={"bibkeys": f"ISBN:{isbn}", "format": "json", "jscmd": "data"},
                timeout=10,
            )
            if resp.ok:
                data = resp.json()
                book = data.get(f"ISBN:{isbn}")
                if book:
                    desc = book.get("notes") or book.get("excerpts")
                    if isinstance(desc, list) and desc:
                        desc = desc[0]
                    if isinstance(desc, dict):
                        desc = desc.get("value") or desc.get("text")
                    if desc:
                        result["description"] = desc
                        result.setdefault("source", "Open Library")
        except (requests.RequestException, ValueError):
            pass

    if not result:
        return None

    if result.get("description"):
        result["description"] = _strip_html(result["description"])

    # Afmetingen worden bewust niet meer overgenomen: de bronnen zijn te onbetrouwbaar.
    result.pop("_google_dimension_candidates", None)
    result.pop("_isbndb_dimension_candidates", None)

    has_content = any(
        result.get(k) for k in ("cover_bytes", "description", "title", "author", "publisher", "bijz", "prices", "weight_g")
    )
    return result if has_content else None


# ---------- Categoriebeheer: koppeling Boekwinkeltjes-categorieën <-> ISBNdb-subjects ----------

def search_isbndb_subjects(query):
    """
    Zoekt bij ISBNdb.com naar subjects die overeenkomen met 'query'. Dit is een
    zoekfunctie (geen volledige lijst-functie) — ISBNdb biedt geen eindpunt om
    alle subjects in één keer op te vragen. Geeft een lijst met subject-namen
    terug (kan leeg zijn), of een lege lijst bij een fout.
    """
    api_key = _get_secret("ISBNDB_API_KEY")
    if not api_key or not query:
        return []
    try:
        resp = requests.get(
            f"{ISBNDB_BASE_URL}/subjects/{query}",
            headers={"Authorization": api_key, "Accept": "application/json"},
            timeout=15,
        )
    except requests.RequestException:
        return []
    _log_isbndb_usage(resp)
    if not resp.ok:
        return []
    try:
        data = resp.json()
    except ValueError:
        return []
    subjects = data.get("subjects") or []
    names = []
    for s in subjects:
        if isinstance(s, str):
            names.append(s)
        elif isinstance(s, dict) and s.get("name"):
            names.append(s["name"])
    return names


def get_category_subject_mappings():
    """Alle rijen van de categorie<->subject-koppeltabel, als lijst van dicts."""
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, boekwinkeltjes_category1, boekwinkeltjes_category2, subjects "
                "FROM category_subject_mapping ORDER BY boekwinkeltjes_category1, boekwinkeltjes_category2"
            )
            _geldig = {v for v, _ in CATEGORY1_OPTIONS}   # rijen van de oude indeling (tekstwaarden) tellen niet meer mee
            return [r for r in cur.fetchall() if r["boekwinkeltjes_category1"] in _geldig]
    finally:
        conn.close()


def save_category_subject_mapping(category1, category2, subjects_text):
    """Slaat (of overschrijft) de subjects-lijst voor één categorie1(+2)-combinatie op."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO category_subject_mapping (boekwinkeltjes_category1, boekwinkeltjes_category2, subjects)
                VALUES (%(c1)s, %(c2)s, %(subjects)s)
                ON CONFLICT (boekwinkeltjes_category1, boekwinkeltjes_category2)
                DO UPDATE SET subjects = excluded.subjects
                """,
                {"c1": category1, "c2": category2 or "", "subjects": subjects_text},
            )
        conn.commit()
    finally:
        conn.close()


def match_subjects_to_category(book_subjects):
    """
    Vergelijkt de subjects van een opgezocht boek (bijv. via ISBNdb) met de
    categorie<->subject-koppeltabel. Zoekt EERST een Categorie 1-brede match;
    Categorie 2 is een verfijning daarbinnen en overstemt nooit een bredere
    Categorie 1-treffer; is er alleen een subcategorie-match, dan bepaalt die ook
    de hoofdcategorie. Geeft (None, None) terug als niets overeenkomt.
    """
    if not book_subjects:
        return None, None
    book_subjects_lower = {s.strip().lower() for s in book_subjects if s and s.strip()}
    if not book_subjects_lower:
        return None, None

    mappings = get_category_subject_mappings()

    matched_cat1 = None
    for row in mappings:
        if row["boekwinkeltjes_category2"]:
            continue
        mapped_subjects = {s.strip().lower() for s in (row["subjects"] or "").split("|") if s.strip()}
        if mapped_subjects & book_subjects_lower:
            matched_cat1 = row["boekwinkeltjes_category1"]
            break

    if not matched_cat1:
        # Geen brede match: in de nieuwe indeling is elke subcategorie specifiek genoeg om zelf de hoofdcategorie te bepalen
        for row in mappings:
            if not row["boekwinkeltjes_category2"] or row["boekwinkeltjes_category2"] not in SUB_PARENT:
                continue
            mapped_subjects = {s.strip().lower() for s in (row["subjects"] or "").split("|") if s.strip()}
            if mapped_subjects & book_subjects_lower:
                return SUB_PARENT[row["boekwinkeltjes_category2"]], row["boekwinkeltjes_category2"]
        return None, None

    # Verfijnen met een categorie2-match, maar alleen bínnen deze categorie1
    for row in mappings:
        if row["boekwinkeltjes_category1"] != matched_cat1 or not row["boekwinkeltjes_category2"]:
            continue
        mapped_subjects = {s.strip().lower() for s in (row["subjects"] or "").split("|") if s.strip()}
        if mapped_subjects & book_subjects_lower:
            return matched_cat1, row["boekwinkeltjes_category2"]

    return matched_cat1, None


# ---------- Instellingen (eenvoudige key-value-tabel) ----------

def get_setting(key, default=None):
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM app_settings WHERE key = %(key)s", {"key": key})
            row = cur.fetchone()
            return row[0] if row else default
    finally:
        conn.close()


def set_setting(key, value):
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO app_settings (key, value) VALUES (%(key)s, %(value)s)
                ON CONFLICT (key) DO UPDATE SET value = excluded.value
                """,
                {"key": key, "value": str(value)},
            )
        conn.commit()
    finally:
        conn.close()


# ---------- Einddatum van de GitHub-sleutel ----------
# Alle geplande taken (cron-job.org) en de knoppen in dit dashboard gebruiken één GitHub-sleutel. Heeft die een einddatum,
# en verloopt hij, dan stopt alles tegelijk. GitHub geeft die datum niet betrouwbaar aan een programma door, dus vul je
# hem één keer in (Hulp en instellingen). Dezelfde instelling gebruikt de waakhond om je te mailen.

GITHUB_TOKEN_EXPIRES_KEY = "github_token_expires"
GITHUB_TOKEN_NEVER = "never"  # de sleutel verloopt niet: er is geen einddatum om te bewaken
GITHUB_TOKEN_SOON_DAYS = 30
GITHUB_TOKEN_URGENT_DAYS = 7


def get_github_token_expiry():
    """
    De ingestelde einddatum van de GitHub-sleutel als datum, GITHUB_TOKEN_NEVER ('never') als de sleutel niet verloopt,
    of None (niet ingesteld of onleesbaar).
    """
    raw = get_setting(GITHUB_TOKEN_EXPIRES_KEY)
    text = str(raw).strip() if raw else ""
    if text.lower() == GITHUB_TOKEN_NEVER:
        return GITHUB_TOKEN_NEVER
    try:
        return dt.date.fromisoformat(text) if text else None
    except ValueError:
        return None


def set_github_token_expiry(expiry):
    """Bewaart de einddatum (een datum), 'never' (verloopt niet), of wist de instelling (None)."""
    if expiry == GITHUB_TOKEN_NEVER:
        value = GITHUB_TOKEN_NEVER
    elif expiry:
        value = expiry.isoformat()
    else:
        value = ""
    set_setting(GITHUB_TOKEN_EXPIRES_KEY, value)


def github_token_status(expiry, today=None):
    """
    Hoe staat het met de GitHub-sleutel? Geeft {'state', 'days'} terug; 'state' is 'unset' (niets ingesteld), 'never'
    (verloopt niet), 'ok', 'soon' (binnen 30 dagen), 'urgent' (binnen 7 dagen) of 'expired'. De einddatum zelf telt al
    als verlopen: GitHub zet de sleutel op die dag uit, en liever een dag te vroeg gewaarschuwd dan te laat.
    """
    if expiry == GITHUB_TOKEN_NEVER:
        return {"state": "never", "days": None}
    if not expiry:
        return {"state": "unset", "days": None}
    today = today or dt.datetime.now(ZoneInfo("Europe/Amsterdam")).date()
    days = (expiry - today).days
    if days <= 0:
        state = "expired"
    elif days <= GITHUB_TOKEN_URGENT_DAYS:
        state = "urgent"
    elif days <= GITHUB_TOKEN_SOON_DAYS:
        state = "soon"
    else:
        state = "ok"
    return {"state": state, "days": days}


def github_token_banner(expiry, today=None):
    """Wat Home laat zien: (soort, tekst) met soort 'error', 'warning' of 'caption'."""
    status = github_token_status(expiry, today)
    state, days = status["state"], status["days"]
    if state == "never":
        return "caption", t("GitHub-sleutel: verloopt niet (zo ingesteld).")
    if state == "unset":
        return "warning", t(
            "De einddatum van de GitHub-sleutel is niet ingesteld. Vul hem in bij Hulp en instellingen, dan waarschuwt de "
            "app je op tijd voordat de geplande taken stoppen."
        )
    date_text = expiry.strftime("%d-%m-%Y")
    if state == "expired":
        return "error", t(
            "🚨 De GitHub-sleutel is verlopen of verloopt vandaag ({0}). Daarna werken de geplande taken en de "
            "knoppen in dit dashboard niet meer. Vernieuw hem direct (zie Hulp en instellingen).", date_text
        )
    if state == "urgent":
        return "error", (
            t("🚨 De GitHub-sleutel verloopt over {0} dag, op {1}. Daarna stoppen de geplande taken. Vernieuw hem nu (zie Hulp en instellingen).", days, date_text)
            if days == 1 else
            t("🚨 De GitHub-sleutel verloopt over {0} dagen, op {1}. Daarna stoppen de geplande taken. Vernieuw hem nu (zie Hulp en instellingen).", days, date_text)
        )
    if state == "soon":
        return "warning", t(
            "⚠️ De GitHub-sleutel verloopt over {0} dagen, op {1}. Vernieuw hem op tijd (zie Hulp en instellingen).", days, date_text
        )
    return "caption", t("GitHub-sleutel verloopt op {0} (nog {1} dagen).", date_text, days)


_PUBLISHER_NOISE_WORDS = {
    "uitgeverij", "uitgevers", "uitgeverijen", "publishing", "publishers", "publisher",
    "bv", "b.v.", "nv", "n.v.", "inc", "inc.", "ltd", "ltd.", "the", "and", "&", "en",
}


def _normalize_publisher_name(name):
    """Zet een uitgeversnaam om naar kleine letters, zonder leestekens en zonder
    veelvoorkomende neutrale woorden ('uitgeverij', 'bv', 'publishing', ...), zodat
    de vergelijking niet verwatert door zulke toevoegingen."""
    name = (name or "").lower()
    name = re.sub(r"[^\w\s]", " ", name)
    words = [w for w in name.split() if w not in _PUBLISHER_NOISE_WORDS]
    return " ".join(words).strip()


def find_matching_publisher(candidate_name, threshold=None):
    """
    Vergelijkt 'candidate_name' (een uitgeversnaam uit Boekwinkeltjes-marktinfo of
    ISBNdb) met de naam vóór de eerste puntkomma van elke bekende uitgever, en
    geeft de volledige, bestaande uitgeversregel terug (naam ; adres ; contact)
    als de gelijkenis minstens 'threshold' procent is (standaard: de ingestelde
    'publisher_match_threshold', of 90 als die nog niet is ingesteld). Neutrale
    woorden als 'uitgeverij'/'bv'/'publishing' worden voor de vergelijking genegeerd,
    zodat die de gelijkenis niet onterecht verlagen.
    Geeft None terug als er geen voldoende goede match is.
    """
    candidate_name = (candidate_name or "").strip()
    if not candidate_name:
        return None
    if threshold is None:
        threshold = int(get_setting("publisher_match_threshold", "90"))

    candidate_norm = _normalize_publisher_name(candidate_name)
    if not candidate_norm:
        return None

    best_match = None
    best_ratio = 0.0
    for entry in get_known_publishers():
        existing_name = entry.split(";")[0].strip()
        existing_norm = _normalize_publisher_name(existing_name)
        if not existing_norm:
            continue
        ratio = SequenceMatcher(None, candidate_norm, existing_norm).ratio() * 100
        if candidate_norm in existing_norm or existing_norm in candidate_norm:
            ratio = max(ratio, 95.0)
        if ratio > best_ratio:
            best_ratio = ratio
            best_match = entry

    if best_match is not None and best_ratio >= threshold:
        return best_match
    return None


# ---------- Zelflerende ISBN-uitgeverscode ----------
# Een Nederlands/Vlaams ISBN bestaat uit 978 + 90/94 (registratiegroep) + een
# uitgeverscode van wisselende lengte (2 t/m 7 cijfers) + een titelcode + een
# controlecijfer. Omdat er geen vrij beschikbare, betrouwbare lijst bestaat die
# dat cijferblok aan een uitgeversnaam koppelt, bouwt de app die koppeling zelf
# op: elke keer dat een uitgever via de normale weg wél gevonden wordt, wordt dat
# onthouden. Pas na MIN_OBSERVATIONS keer dezelfde, eenduidige combinatie wordt
# die koppeling ook echt gebruikt als een nieuwe uitgever niet te vinden is.

ISBN_PREFIX_MIN_OBSERVATIONS = 3


def _isbn_prefix_candidates(isbn):
    """
    Geeft, van lang naar kort, de mogelijke uitgeverscode-cijferblokken van een
    Nederlands/Vlaams ISBN terug (lengte 7 t/m 2) — of een lege lijst als dit geen
    Nederlands/Vlaams ISBN-13 is (begint niet met 97890 of 97894).
    """
    digits = re.sub(r"\D", "", isbn or "")
    if len(digits) != 13 or digits[:4] != "9789" or digits[4] not in ("0", "4"):
        return []
    middle_block = digits[5:12]  # uitgeverscode + titelcode samen, 7 cijfers
    return [middle_block[:length] for length in range(7, 1, -1)]


def record_isbn_prefix_observation(isbn, publisher):
    """
    Legt vast dat dit ISBN bij deze uitgever hoort, voor elk mogelijk
    uitgeverscode-cijferblok van dat ISBN (de juiste lengte wordt vanzelf
    duidelijk doordat die, in tegenstelling tot de verkeerde lengtes, telkens
    dezelfde combinatie oplevert bij meerdere boeken van dezelfde uitgever).
    Doet niets als dit geen Nederlands/Vlaams ISBN is, of als 'publisher' leeg is.
    """
    publisher = (publisher or "").strip()
    if not publisher:
        return
    candidates = _isbn_prefix_candidates(isbn)
    if not candidates:
        return

    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            for prefix in candidates:
                cur.execute(
                    """
                    INSERT INTO isbn_prefix_observations (prefix, publisher, times_seen, last_seen_at)
                    VALUES (%(prefix)s, %(publisher)s, 1, now())
                    ON CONFLICT (prefix, publisher) DO UPDATE SET
                        times_seen = isbn_prefix_observations.times_seen + 1,
                        last_seen_at = now()
                    """,
                    {"prefix": prefix, "publisher": publisher},
                )
        conn.commit()
    finally:
        conn.close()


def lookup_publisher_by_isbn_prefix(isbn, min_observations=ISBN_PREFIX_MIN_OBSERVATIONS):
    """
    Zoekt, als laatste redmiddel wanneer de normale uitgeverherkenning niets
    oplevert, of dit ISBN een uitgeverscode-cijferblok heeft dat we al vaak
    genoeg (en eenduidig — geen andere uitgever ooit onder datzelfde blok gezien)
    aan een uitgever hebben zien koppelen. Begint bij de langste (specifiekste)
    kandidaat en werkt af naar de kortste. Geeft de volledige uitgeversregel
    (naam ; adres ; contact) terug, of None.
    """
    candidates = _isbn_prefix_candidates(isbn)
    if not candidates:
        return None

    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            for prefix in candidates:
                cur.execute(
                    "SELECT publisher, times_seen FROM isbn_prefix_observations WHERE prefix = %(prefix)s",
                    {"prefix": prefix},
                )
                rows = cur.fetchall()
                if len(rows) == 1 and rows[0]["times_seen"] >= min_observations:
                    return rows[0]["publisher"]
                # Meerdere verschillende uitgevers onder hetzelfde blok: dit blok is
                # kennelijk te kort om betrouwbaar te zijn — niet gebruiken, ook niet
                # gedeeltelijk, en ook de kortere kandidaten niet meer proberen.
                if len(rows) > 1:
                    return None
    finally:
        conn.close()
    return None


# ---------- Bulk-import ----------

def suggest_bulk_price(lowest_current_price, floor=3.95):
    """
    Stelt een verkoopprijs voor die net onder 'lowest_current_price' ligt en
    eindigt op ,45 of ,95 (bijv. 6,00 -> 5,95; 5,80 -> 5,45; 5,40 -> 4,95),
    met 'floor' als bodem (standaard €3,95, de absolute minimumprijs voor een boek —
    kan hoger worden meegegeven, bijv. Prijs Boekwinkeltjes + Verzendkosten + 2,25).
    """
    if lowest_current_price is None:
        return None
    price = Decimal(str(lowest_current_price))
    candidate = Decimal(int(price)) + Decimal("0.95")
    while candidate >= price:
        candidate -= Decimal("0.50")
    return float(max(candidate, Decimal(str(floor))))


def autofill_book_fields_from_isbn(isbn):
    """
    Bouwt een dict met voorgestelde boekvelden voor één ISBN, voor gebruik bij
    bulk-import (waar geen mens live meekijkt zoals bij 'Nieuw boek'). Combineert
    Boekwinkeltjes-marktinfo en ISBNdb/Google Books/Open Library, inclusief
    fuzzy-matching van de uitgever en categorie-matching op basis van subjects.
    """
    fields = {"ean": isbn}
    publisher_candidate = None

    # Deze hebben niks met elkaar te maken, dus gelijktijdig ophalen in plaats van
    # na elkaar — dat scheelt flink tijd, aangezien dit bij elk ISBN in een
    # bulk-import wordt herhaald.
    with ThreadPoolExecutor(max_workers=4) as executor:
        future_market = executor.submit(lookup_boekwinkeltjes_market_info, isbn)
        future_metadata = executor.submit(lookup_book_metadata_external, isbn)
        future_bol_offers = executor.submit(lookup_bol_competing_offers, isbn)
        future_vbp = executor.submit(lookup_vaste_boekenprijs, isbn)
        market_info, _ = future_market.result()
        metadata = future_metadata.result()
        bol_count, bol_laagste, _ = future_bol_offers.result()
        vbp = future_vbp.result()

    bol_price_basis = None  # Bol's laagste prijs, als daar de prijssuggestie op gebaseerd moet worden
    if market_info:
        cleaned_titel, cleaned_bijz = clean_boekwinkeltjes_title_and_bijz(
            market_info.get("titel"), market_info.get("bijz")
        )
        if cleaned_titel:
            fields["title"] = cleaned_titel
        if market_info.get("schrijver"):
            fields["author"] = market_info["schrijver"]
        if market_info.get("taal"):
            fields["language"] = _map_language_to_boekwinkeltjes(market_info["taal"]) or market_info["taal"]
        if cleaned_bijz:
            fields["short_description"] = cleaned_bijz
        if market_info.get("uitgever"):
            publisher_candidate = market_info["uitgever"]
        # Wordt het boek al door minstens één andere verkoper aangeboden? Prijs net
        # onder de huidige laagste prijs voorstellen, in plaats van de kale €0.
        active_amount = market_info.get("activeAmount") or 0
        if active_amount >= 1 and market_info.get("laagste_prijs"):
            try:
                suggested = suggest_bulk_price(float(market_info["laagste_prijs"]))
                if suggested is not None:
                    fields["price"] = suggested
            except (TypeError, ValueError):
                pass
        elif not market_info.get("lastOrder") and bol_count and bol_laagste:
            # Boekwinkeltjes heeft niets, maar Bol wel: de prijs wordt voorgesteld op
            # basis van Bol's laagste prijs. Dat rekenen we pas helemaal onderaan uit,
            # want we moeten daarvoor eerst weten welke verzendkosten bij dit boek horen
            # (briefpost of pakketpost, afhankelijk van de afmetingen).
            try:
                bol_price_basis = float(bol_laagste)
            except (TypeError, ValueError):
                pass

    if metadata:
        if metadata.get("title") and "title" not in fields:
            fields["title"] = metadata["title"]
        if metadata.get("author") and "author" not in fields:
            fields["author"] = metadata["author"]
        if metadata.get("language") and "language" not in fields:
            fields["language"] = _map_language_to_boekwinkeltjes(metadata["language"]) or metadata["language"]
        if metadata.get("bijz") and "short_description" not in fields:
            fields["short_description"] = metadata["bijz"]
        if metadata.get("description"):
            fields["long_description"] = metadata["description"]
        if metadata.get("publisher") and not publisher_candidate:
            publisher_candidate = metadata["publisher"]
        if metadata.get("subjects"):
            cat1, cat2 = match_subjects_to_category(metadata["subjects"])
            if cat1:
                fields["category1"] = cat1
            if cat2:
                fields["category2"] = cat2

    # Bol als laatste aanvulling voor wat nog steeds ontbreekt (zie kanttekening
    # in lookup_bol_catalog_product: dit is best-effort, geen gegarandeerde koppeling)
    bol_product = None
    if (
        not fields.get("title") or not fields.get("author") or not publisher_candidate
        or not fields.get("long_description") or not fields.get("short_description")
        or not fields.get("weight_g") or (metadata or {}).get("weight_g")   # gewicht: Bol gaat voor Open Library
    ):
        bol_product = lookup_bol_catalog_product(isbn)
        if bol_product:
            if bol_product.get("weight_g") and not (metadata or {}).get("weight_g"):
                pass
            if bol_product.get("title") and not fields.get("title"):
                fields["title"] = bol_product["title"]
            if bol_product.get("author") and not fields.get("author"):
                fields["author"] = bol_product["author"]
            if bol_product.get("description") and not fields.get("long_description"):
                fields["long_description"] = _strip_html(bol_product["description"])
            if not fields.get("short_description"):
                bijz_parts = []
                if bol_product.get("year"):
                    bijz_parts.append(bol_product["year"])
                if bol_product.get("pages"):
                    bijz_parts.append(f"{bol_product['pages']}pp")
                if bol_product.get("binding"):
                    bijz_parts.append(str(bol_product["binding"]).lower())
                if bijz_parts:
                    fields["short_description"] = ", ".join(bijz_parts[:2]) + (
                        f", {bijz_parts[2]}" if len(bijz_parts) > 2 else ""
                    )
            if bol_product.get("manufacturer_name") and not publisher_candidate:
                publisher_candidate = " ; ".join(
                    [
                        bol_product.get("manufacturer_name") or "",
                        bol_product.get("manufacturer_address") or "",
                        bol_product.get("manufacturer_contact") or "",
                    ]
                )

    if not fields.get("category1"):
        bol_category_names = lookup_bol_category_names(isbn)
        if bol_category_names:
            cat1, cat2 = find_matching_category(bol_category_names)
            if cat1:
                fields["category1"] = cat1
            if cat2:
                fields["category2"] = cat2

    # Register van het Commissariaat voor de Media: auteur, uitgever en vorm daaruit gelden als waarheid (zie Nieuw boek)
    if vbp:
        if vbp.get("author"):
            fields["author"] = author_to_sort_form(vbp["author"])
        if vbp.get("publisher"):
            _vp = vbp["publisher"]
            _known_vp = get_known_publishers()
            _match_vp = _vp if _vp in _known_vp else find_matching_publisher(_vp)
            if _match_vp:
                publisher_candidate = _match_vp
            elif not publisher_candidate:
                publisher_candidate = _vp   # onbekende uitgever: alleen als geen enkele andere bron er een had
        if vbp.get("binding"):
            fields["short_description"] = apply_binding_to_bijz(fields.get("short_description"), vbp["binding"])

    if publisher_candidate:
        known = get_known_publishers()
        if publisher_candidate in known:
            fields["publisher"] = publisher_candidate
            record_isbn_prefix_observation(isbn, publisher_candidate)
        else:
            match = find_matching_publisher(publisher_candidate)
            if match:
                fields["publisher"] = match
                record_isbn_prefix_observation(isbn, match)
            else:
                fields["publisher"] = publisher_candidate
    else:
        # Geen enkele bron kon een uitgever vinden: als laatste redmiddel kijken of
        # het ISBN-uitgeverscijferblok al vaak genoeg aan een uitgever is gekoppeld.
        learned_publisher = lookup_publisher_by_isbn_prefix(isbn)
        if learned_publisher:
            fields["publisher"] = learned_publisher

    if metadata and metadata.get("cover_bytes"):
        # Geen echt boekveld — de aanroeper haalt dit eruit en gebruikt het apart
        # via save_uploaded_images(), zodat de gevonden omslagfoto ook meekomt.
        fields["_cover_bytes"] = metadata["cover_bytes"]
        fields["_cover_content_type"] = metadata.get("cover_content_type", "image/jpeg")

    # Gewicht: Bol eerst, dan Open Library (ISBNdb telt niet mee). Lukt dat niet, dan een schatting uit pagina's en vorm.
    _bol_w = (bol_product or {}).get("weight_g")
    _ol_w = (metadata or {}).get("weight_g")
    if _bol_w or _ol_w:
        fields["weight_g"] = _bol_w or _ol_w
        fields["weight_estimated"] = False
    else:
        _pages, _kind = parse_pages_binding(fields.get("short_description"), (bol_product or {}).get("pages"))
        _est = estimate_weight_g(_pages, _kind, big=False)   # een nieuw boek begint als busstuk (A5)
        if _est:
            fields["weight_g"] = _est
            fields["weight_estimated"] = True

    # Afmetingen worden niet meer ingeschat (te onbetrouwbaar): de verzendkosten zijn
    # altijd 'onbekend' = het hoogste van de twee ingestelde bedragen (zie determine_busstuk).
    briefpost_eur, pakketpost_eur = get_shipping_costs()
    _, shipping_cost, _ = determine_busstuk(None, None, briefpost_eur, pakketpost_eur)
    # Is het gewicht bekend en zwaar genoeg voor een hogere klasse (zie shipping_class_for_weight), dan volgt het bedrag daarvan.
    # Verzendklasse: het gewicht (met verpakking) bepaalt hem; zonder gewicht 'kan niet door brievenbus, onder 2 kg' (het veilige).
    _fmt = shipping_format_for_weight(fields.get("weight_g")) or 3
    if fields.get("weight_estimated"):
        _fmt = max(_fmt, 3)   # een geschat gewicht verlaagt nooit naar de brievenbus
    fields["shipping_format"] = _fmt
    shipping_cost = shipping_cost_for_format(_fmt)
    fields["shipping_cost"] = shipping_cost

    # De prijssuggestie op basis van Bol (zie hierboven): Bol's laagste prijs, min
    # €2,25 marge, min de verzendkosten die hierboven zijn bepaald, afgerond naar
    # beneden op ,45 of ,95 en met €3,95 als bodem — in plaats van de kale €0.
    if bol_price_basis is not None:
        suggested = suggest_bulk_price(bol_price_basis - 2.25 - shipping_cost)
        if suggested is not None:
            fields["price"] = suggested

    return fields


def get_queued_books():
    """
    Boeken die in de wachtrij staan (na bulk-import), meest recent eerst. 'added_by' is de korte naam van wie
    het boek heeft toegevoegd (uit het activiteitenlog); None bij oudere boeken waarvan dat niet is bijgehouden.
    """
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT b.id, b.title, b.author, b.ean, b.location,
                       (SELECT l.user_short_name FROM book_activity_log l
                        WHERE l.book_id = b.id AND l.action = 'created'
                        ORDER BY l.occurred_at LIMIT 1) AS added_by
                FROM books b
                WHERE b.queued = TRUE
                ORDER BY b.id DESC
                """
            )
            return cur.fetchall()
    finally:
        conn.close()


QUEUE_VIEW_MINE = "Boeken van mij"
QUEUE_VIEW_ALL = "Alle boeken"


def queued_counts(queued_books, user_short_name):
    """(aantal boeken in de bulkwachtrij dat deze gebruiker heeft toegevoegd, aantal in totaal)."""
    mine = sum(1 for book in queued_books if book.get("added_by") == user_short_name)
    return mine, len(queued_books)


def filter_queued_books(queued_books, user_short_name, view):
    """De boeken die bij de gekozen weergave horen: alleen die van deze gebruiker, of alles."""
    if view == QUEUE_VIEW_MINE:
        return [book for book in queued_books if book.get("added_by") == user_short_name]
    return list(queued_books)


def queued_caption(mine, total):
    """'20 boeken die ik heb toegevoegd in bulk wachten op handmatige controle, 44 in totaal.' (met 'boek ... wacht' bij 1)."""
    if mine == 1:
        return t("{0} boek dat ik heb toegevoegd in bulk wacht op handmatige controle, {1} in totaal.", mine, total)
    return t("{0} boeken die ik heb toegevoegd in bulk wachten op handmatige controle, {1} in totaal.", mine, total)


def get_books_awaiting_admin():
    """
    Boeken die door een gebruiker (geen beheerder) zijn ingevoerd en gecontroleerd (niet meer in de wachtrij),
    maar nog niet zijn vrijgegeven voor synchronisatie (nieuw: id < 0, push uit). Alleen de beheerder geeft die vrij.
    'status' is 'wachtrij' of 'vrijgave'; 'added_by' is de korte naam van de invoerder (None = onbekend).
    """
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT b.id, b.title, b.author, b.ean, b.location,
                       CASE WHEN b.queued = TRUE THEN 'wachtrij' ELSE 'vrijgave' END AS status,
                       (SELECT l.user_short_name FROM book_activity_log l
                        WHERE l.book_id = b.id AND l.action = 'created'
                        ORDER BY l.occurred_at LIMIT 1) AS added_by
                FROM books b
                WHERE b.queued = FALSE AND b.id < 0 AND COALESCE(b.push_enabled, TRUE) = FALSE
                ORDER BY b.id DESC
                """
            )
            rows = cur.fetchall()
            cur.execute("SELECT short_name FROM app_users WHERE role = 'beheerder'")
            admins = {r["short_name"] for r in cur.fetchall()}
        return [r for r in rows if r["added_by"] not in admins]
    finally:
        conn.close()


def queued_row_text(book):
    """
    'Titel — Auteur — ISBN 978… (Bart, 0413R)': tussen haakjes wie het boek heeft toegevoegd en waar het ligt.
    Is een van beide niet bekend, dan staat alleen de andere er; zijn ze allebei onbekend, dan geen haakjes.
    """
    # Spaties voor of na de titel (die komen uit het bulk-bestand) breken de vetgedrukte opmaak: dan staan de ** letterlijk in beeld.
    title = " ".join(str(book['title'] or "").split()) or t('(geen titel)')
    text = f"**{title}** — {book['author'] or '–'} — ISBN {book['ean'] or '–'}"
    location = book.get("location")
    location = str(location).strip() if location is not None else ""
    details = [part for part in (book.get("added_by"), location) if part]
    if details:
        text += f" ({', '.join(details)})"
    return text


def info_box(message):
    """Info-kadertje met leesbare tekstkleur (volgt het thema) en een blauwe rand als accent —
    i.p.v. st.info(), waarvan de standaard blauwe tekst in donkere modus slecht leesbaar is."""
    st.markdown(
        f'<div style="border-left: 4px solid #1c83e1; background-color: rgba(28,131,225,0.12); '
        f'padding: 0.75em 1em; border-radius: 4px; color: inherit;">{message}</div>',
        unsafe_allow_html=True,
    )


def delete_book(book_id):
    """
    Verwijdert een boek volledig lokaal (en de bijbehorende afbeeldingen) —
    bedoeld voor onterecht aangemaakte/verkeerd gescande boeken, met name uit
    de bulk-wachtrij. Raakt niets aan bij Boekwinkeltjes zelf.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM book_images WHERE book_id = %(id)s", {"id": int(book_id)})
            cur.execute("DELETE FROM book_uploaded_images WHERE book_id = %(id)s", {"id": int(book_id)})
            cur.execute("DELETE FROM books WHERE id = %(id)s", {"id": int(book_id)})
            if int(book_id) < 0:
                # Een tijdelijk id wordt door het volgende nieuwe boek hergebruikt. Blijven de logregels van het verwijderde
                # concept staan, dan verhuizen ze bij de eerstvolgende sync mee naar dat nieuwe boek (en lijkt het dubbel aangemaakt).
                cur.execute("DELETE FROM book_activity_log WHERE book_id = %(id)s", {"id": int(book_id)})
        conn.commit()
    finally:
        conn.close()


def delete_unplaced_book(book_id):
    """
    Verwijdert een boek dat nog NIET bij Boekwinkeltjes is aangemaakt (tijdelijk negatief id, pending_create)
    — bedoeld voor per ongeluk dubbel opgeslagen boeken. Wordt het boek ondertussen toch geplaatst, dan gebeurt er
    niets en geeft de functie False terug. Geeft True terug als het boek is verwijderd.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM books WHERE id = %(id)s AND id < 0 AND pending_create = TRUE FOR UPDATE",
                {"id": int(book_id)},
            )
            if cur.fetchone() is None:
                conn.rollback()
                return False
            cur.execute("DELETE FROM book_images WHERE book_id = %(id)s", {"id": int(book_id)})
            cur.execute("DELETE FROM book_uploaded_images WHERE book_id = %(id)s", {"id": int(book_id)})
            cur.execute("DELETE FROM books WHERE id = %(id)s", {"id": int(book_id)})
            if int(book_id) < 0:
                # Een tijdelijk id wordt door het volgende nieuwe boek hergebruikt. Blijven de logregels van het verwijderde
                # concept staan, dan verhuizen ze bij de eerstvolgende sync mee naar dat nieuwe boek (en lijkt het dubbel aangemaakt).
                cur.execute("DELETE FROM book_activity_log WHERE book_id = %(id)s", {"id": int(book_id)})
        conn.commit()
        return True
    finally:
        conn.close()


def normalize_isbn(raw):
    """
    Zet een ISBN-10 om naar ISBN-13 (met het standaard 978-prefix en herberekende
    controlecijfer); laat een ISBN-13 of iets onherkenbaars ongewijzigd. Spaties
    en streepjes worden genegeerd bij het herkennen.
    """
    if not raw:
        return raw
    cleaned = re.sub(r"[\s-]", "", raw).upper()
    digits_only = re.sub(r"[^0-9X]", "", cleaned)

    if len(digits_only) == 13 and digits_only.isdigit():
        return digits_only

    if len(digits_only) == 10 and digits_only[:9].isdigit():
        base = "978" + digits_only[:9]
        total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(base))
        check = (10 - (total % 10)) % 10
        return base + str(check)

    return raw.strip()


# ---------- Dubbele ISBN, opslagmeting, winkeldochters ----------

def find_existing_book_by_isbn(isbn, exclude_id=None):
    """
    Zoekt een al bestaand boek (met een echt, positief id) met dit ISBN — voor de
    dubbele-ISBN-waarschuwing bij het toevoegen van een nieuw boek. Geeft een dict
    terug ({'id', 'title', 'amount', 'location'}) of None.
    """
    isbn = (isbn or "").strip()
    if not isbn or isbn == "0":
        return None
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            if exclude_id is not None:
                cur.execute(
                    "SELECT id, title, amount, location FROM books WHERE ean = %(isbn)s AND id > 0 AND id != %(exclude)s LIMIT 1",
                    {"isbn": isbn, "exclude": exclude_id},
                )
            else:
                cur.execute(
                    "SELECT id, title, amount, location FROM books WHERE ean = %(isbn)s AND id > 0 LIMIT 1",
                    {"isbn": isbn},
                )
            return cur.fetchone()
    finally:
        conn.close()


# Conditie van het Bol-aanbod, in de volgorde van de taartgrafiek op Home (van best naar slechtst).
BOL_CONDITION_ORDER = ["Nieuw", "Als nieuw", "Goed", "Redelijk", "Matig", "Onbekend"]
_BOL_CONDITION_STATES = {"AS_NEW": "Als nieuw", "GOOD": "Goed", "REASONABLE": "Redelijk", "MODERATE": "Matig"}


def bol_condition_label(category, state):
    """De Nederlandse naam van een Bol-conditie ('Nieuw', 'Als nieuw', 'Goed', 'Redelijk', 'Matig'), anders 'Onbekend'."""
    category = str(category or "").strip().upper()
    state = str(state or "").strip().upper()
    if category == "NEW":
        return "Nieuw"
    if category == "SECONDHAND":
        return _BOL_CONDITION_STATES.get(state, "Onbekend")
    # Staat er alleen een staat (zonder categorie), dan telt die ook.
    return _BOL_CONDITION_STATES.get(state, "Onbekend")


def bol_condition_counts(rows):
    """
    'rows' is een lijst met (categorie, staat). Geeft [(naam, aantal), ...] in vaste volgorde (BOL_CONDITION_ORDER),
    alleen de condities die er daadwerkelijk zijn.
    """
    counts = {}
    for category, state in rows:
        label = bol_condition_label(category, state)
        counts[label] = counts.get(label, 0) + 1
    return [(label, counts[label]) for label in BOL_CONDITION_ORDER if counts.get(label)]


@st.cache_data(ttl=300, max_entries=5)
def get_bol_condition_rows():
    """
    (categorie, staat) van elk Bol-aanbod dat nu voorraad heeft, zoals de voorraadsync het laatst bij Bol zag.
    Geeft None als de kolommen er nog niet zijn (de voorraadsync heeft dan nog niet gedraaid met deze versie).
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = 'bol_offer_mapping' AND column_name = 'condition_category'"
            )
            if cur.fetchone() is None:
                return None
            cur.execute(
                "SELECT condition_category, condition_state FROM bol_offer_mapping WHERE COALESCE(bol_stock, 0) > 0"
            )
            return [(row[0], row[1]) for row in cur.fetchall()]
    finally:
        conn.close()


@st.cache_data(ttl=300, max_entries=5)
def get_bol_offer_stocks():
    """{ean: voorraad bij Bol} van alle Bol-aanbiedingen die de voorraadsync kent (ook die op voorraad 0)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ean, COALESCE(bol_stock, 0) FROM bol_offer_mapping WHERE ean IS NOT NULL")
            return {str(row[0]): int(row[1]) for row in cur.fetchall()}
    except Exception:
        conn.rollback()
        return {}
    finally:
        conn.close()


@st.cache_data(ttl=300, max_entries=5)
def get_bol_offer_eans():
    """Alle ISBN's (ean) waarvoor een Bol-aanbieding bekend is, ook als die op voorraad 0 staat."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT ean FROM bol_offer_mapping WHERE ean IS NOT NULL")
            return {str(row[0]) for row in cur.fetchall()}
    except Exception:
        conn.rollback()
        return set()
    finally:
        conn.close()


@st.cache_data(ttl=600, max_entries=3)
def get_weekly_stock_snapshots(max_weeks=60):
    """
    De laatste wekelijkse metingen (oudste eerst) als lijst van dicts met measured_on, bw_titles, bol_titles,
    bw_value en bol_value (verkoopwaarde in euro). Geeft None als de tabel er nog niet is (de eerste meting is dan nog niet gedraaid).
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT to_regclass('weekly_stock_snapshots')")
            if cur.fetchone()[0] is None:
                return None
            cur.execute(
                "SELECT 1 FROM information_schema.columns WHERE table_schema = current_schema() "
                "AND table_name = 'weekly_stock_snapshots' AND column_name = 'bol_value'"
            )
            if cur.fetchone() is None:
                return None
            cur.execute(
                "SELECT measured_on, bw_titles, bol_titles, bw_value, bol_value FROM weekly_stock_snapshots "
                "ORDER BY measured_on DESC LIMIT %(n)s",
                {"n": int(max_weeks)},
            )
            rows = [
                {"measured_on": r[0], "bw_titles": r[1], "bol_titles": r[2],
                 "bw_value": float(r[3] or 0), "bol_value": float(r[4] or 0)}
                for r in cur.fetchall()
            ]
            return list(reversed(rows))
    finally:
        conn.close()


_SKIP_CATEGORY_WORDS = ("overig", "divers", "onbekend")
_SKIP_CATEGORY1_VALUES = ("21",)   # Overig en non-boek (nieuwe indeling, waarde = cijfer)


@st.cache_data(ttl=3600, max_entries=30)
def get_top_category_pairs(limit=8):
    """
    De meest gebruikte categorieen (of categoriekoppels 'Categorie 1 + Categorie 2') van alle boeken, voor de snelkeuze bij
    Nieuw boek. Geeft een lijst (categorie1_waarde, categorie2_waarde of "") terug, meest gebruikte eerst. Waarden zijn
    precies zoals in de keuzelijsten (categories.py). Overig/diverse/onbekend, lege categorieen en een hoofdcategorie met
    subcategorieen maar zonder gekozen subcategorie worden overgeslagen.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT lower(trim(category1)), lower(trim(COALESCE(category2, ''))), COUNT(*) FROM books "
                "WHERE COALESCE(trim(category1), '') <> '' GROUP BY 1, 2 ORDER BY 3 DESC LIMIT 200"
            )
            rows = cur.fetchall()
    finally:
        conn.close()
    cat1_by_lower = {value.lower(): value for value, _ in CATEGORY1_OPTIONS}
    result = []
    for c1, c2, _count in rows:
        if c1 not in cat1_by_lower or c1 in _SKIP_CATEGORY1_VALUES or any(w in c1 or w in c2 for w in _SKIP_CATEGORY_WORDS):
            continue
        cat1 = cat1_by_lower[c1]
        if cat1 in CATEGORY2_OPTIONS:
            match = next((v for v, _label in CATEGORY2_OPTIONS[cat1] if v and v.lower() == c2), None)
            if match is None:   # geen (herkenbare) subcategorie: dan geen bruikbare snelkeuze
                continue
            pair = (cat1, match)
        else:
            pair = (cat1, "")
        if pair not in result:
            result.append(pair)
        if len(result) >= limit:
            break
    return result


@st.cache_data(ttl=300, max_entries=5)
def get_current_stock_snapshot():
    """
    De voorraad op dit moment, op dezelfde manier geteld als de wekelijkse meting (take_weekly_stock_snapshot in sync.py),
    zodat de laatste staaf in de grafieken op Home altijd actueel is. Geeft een dict met dezelfde sleutels als
    get_weekly_stock_snapshots, of None als de bol-koppeltabel ontbreekt.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT COUNT(*),
                       COUNT(*) FILTER (WHERE COALESCE(m.bol_stock, 0) > 0),
                       COALESCE(SUM(COALESCE(b.price, 0) * b.amount), 0),
                       COALESCE(SUM(COALESCE(b.price, 0) * LEAST(m.bol_stock, b.amount))
                                FILTER (WHERE COALESCE(m.bol_stock, 0) > 0), 0)
                FROM books b
                LEFT JOIN bol_offer_mapping m ON m.ean = b.ean
                WHERE b.id > 0
                  AND COALESCE(b.pending_create, FALSE) = FALSE
                  AND COALESCE(b.queued, FALSE) = FALSE
                  AND COALESCE(b.push_enabled, TRUE) = TRUE
                  AND COALESCE(b.amount, 0) > 0
                """
            )
            bw_t, bol_t, bw_v, bol_v = cur.fetchone()
            return {
                "measured_on": dt.datetime.now(ZoneInfo("Europe/Amsterdam")).date(),
                "bw_titles": int(bw_t), "bol_titles": int(bol_t),
                "bw_value": float(bw_v or 0), "bol_value": float(bol_v or 0),
                "label": "Vandaag",
            }
    finally:
        conn.close()


# ---------- Google Search Console ----------

GSC_PERIODS = {
    # naam: (aantal dagen terug, per uur?)
    "24 uur": (2, True),
    "7 dagen": (7, False),
    "28 dagen": (28, False),
    "3 maanden": (90, False),
}


def _gsc_credentials_info():
    """De sleutel van het serviceaccount (JSON-tekst of tabel) uit de secrets, of None als die nog niet is ingesteld."""
    raw = _get_secret("GSC_SERVICE_ACCOUNT")
    if not raw:
        return None
    if isinstance(raw, str):
        return json.loads(raw)
    return dict(raw)


MOLLIE_STATUS_NL = {
    "paid": "Betaald", "open": "Open", "pending": "In behandeling", "authorized": "Geautoriseerd",
    "failed": "Mislukt", "canceled": "Geannuleerd", "expired": "Verlopen",
}
MOLLIE_METHOD_NL = {
    "ideal": "iDEAL", "banktransfer": "Overboeking (SEPA)", "creditcard": "Creditcard", "paypal": "PayPal",
    "bancontact": "Bancontact", "applepay": "Apple Pay", "eps": "EPS", "belfius": "Belfius", "kbc": "KBC",
}


@st.cache_data(ttl=300, show_spinner=False, max_entries=30)
def get_mollie_payments(limit=100):
    """
    De laatste betalingen volgens Mollie als tabel (nieuwste eerst): datum, bedrag, status, omschrijving, methode en betaler.
    Testbestellingen (webshopnummer lager dan WEBSHOP_FIRST_REAL_ORDER) worden weggelaten. Geeft None als de sleutel nog niet is
    ingesteld (secret MOLLIE_API_KEY); bij een storing een uitzondering met een leesbare melding.
    """
    key = _get_secret("MOLLIE_API_KEY")
    if not key:
        return None
    resp = requests.get("https://api.mollie.com/v2/payments", params={"limit": min(int(limit), 250)},
                        headers={"Authorization": f"Bearer {key}"}, timeout=20)
    if resp.status_code != 200:
        try:
            detail = resp.json().get("detail", "")
        except Exception:
            detail = resp.text[:200]
        raise RuntimeError(f"Mollie antwoordde met {resp.status_code}: {detail}")
    rows = []
    for p in resp.json().get("_embedded", {}).get("payments", []):
        description = p.get("description") or ""
        m = re.search(r"#(\d+)", description)
        if m and int(m.group(1)) < WEBSHOP_FIRST_REAL_ORDER:
            continue
        created = pd.to_datetime(p.get("createdAt"), utc=True, errors="coerce")
        status = MOLLIE_STATUS_NL.get(p.get("status"), p.get("status") or "")
        refunded = float((p.get("amountRefunded") or {}).get("value") or 0)
        if refunded > 0:
            status += f" (terugbetaald € {refunded:.2f})".replace(".", ",")
        rows.append({
            "moment": created.tz_convert(AMSTERDAM_TZ) if pd.notna(created) else pd.NaT,
            "bedrag": float((p.get("amount") or {}).get("value") or 0),
            "status": status,
            "paid": p.get("status") == "paid",
            "omschrijving": description,
            "methode": MOLLIE_METHOD_NL.get(p.get("method"), (p.get("method") or "").title()),
            "betaler": (p.get("details") or {}).get("consumerName") or "",
        })
    return pd.DataFrame(rows, columns=["moment", "bedrag", "status", "paid", "omschrijving", "methode", "betaler"])


@st.cache_data(ttl=1800, show_spinner=False, max_entries=4)
def get_search_console_data(period):
    """
    Zoekverkeer uit Google Search Console voor de gekozen periode (zie GSC_PERIODS): een tabel met een rij per uur (24 uur) of
    per dag, met kolommen moment, clicks, impressions, ctr (0-1) en position. Geeft None als de koppeling nog niet is
    ingesteld (secrets GSC_SERVICE_ACCOUNT en GSC_SITE_URL); bij een storing een uitzondering met een leesbare melding.
    """
    info = _gsc_credentials_info()
    site = _get_secret("GSC_SITE_URL")
    if not info or not site:
        return None
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import service_account
    from urllib.parse import quote

    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    creds.refresh(GoogleRequest())
    days, hourly = GSC_PERIODS[period]
    today = dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()   # Search Console rekent in Pacific Time
    body = {
        "startDate": (today - dt.timedelta(days=days)).isoformat(),
        "endDate": today.isoformat(),
        "dimensions": ["HOUR" if hourly else "date"],
        "dataState": "hourly_all" if hourly else "all",
        "rowLimit": 25000,
    }
    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
    resp = requests.post(url, json=body, headers={"Authorization": f"Bearer {creds.token}"}, timeout=30)
    if resp.status_code != 200:
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = resp.text[:200]
        raise RuntimeError(f"Search Console antwoordde met {resp.status_code}: {detail}")
    rows = resp.json().get("rows", [])
    data = pd.DataFrame([
        {"key": r["keys"][0], "clicks": r.get("clicks", 0), "impressions": r.get("impressions", 0),
         "ctr": r.get("ctr", 0.0), "position": r.get("position", 0.0)}
        for r in rows
    ])
    if data.empty:
        return pd.DataFrame(columns=["moment", "clicks", "impressions", "ctr", "position"])
    if hourly:
        data["moment"] = pd.to_datetime(data["key"], utc=True).dt.tz_convert("Europe/Amsterdam").dt.tz_localize(None)
        data = data[data["moment"] >= dt.datetime.now(ZoneInfo("Europe/Amsterdam")).replace(tzinfo=None) - dt.timedelta(hours=24)]
    else:
        data["moment"] = pd.to_datetime(data["key"])
    return data.drop(columns="key").sort_values("moment").reset_index(drop=True)


@st.cache_data(ttl=1800, show_spinner=False, max_entries=8)
def get_search_console_queries(period, limit=20):
    """
    De zoekopdrachten (queries) waarmee mensen je webshop in Google vonden, voor de gekozen periode (zie GSC_PERIODS): een tabel
    met kolommen query, impressions en clicks, meeste impressies eerst (daarna meeste klikken), hoogstens 'limit' rijen. Google laat
    zeldzame, anonieme zoekopdrachten weg. Geeft None als de koppeling nog niet is ingesteld; bij een storing een uitzondering.
    """
    info = _gsc_credentials_info()
    site = _get_secret("GSC_SITE_URL")
    if not info or not site:
        return None
    from google.auth.transport.requests import Request as GoogleRequest
    from google.oauth2 import service_account
    from urllib.parse import quote

    creds = service_account.Credentials.from_service_account_info(
        info, scopes=["https://www.googleapis.com/auth/webmasters.readonly"])
    creds.refresh(GoogleRequest())
    days, hourly = GSC_PERIODS[period]
    today = dt.datetime.now(ZoneInfo("America/Los_Angeles")).date()   # Search Console rekent in Pacific Time
    body = {
        "startDate": (today - dt.timedelta(days=days)).isoformat(),
        "endDate": today.isoformat(),
        # De laatste 24 uur kan alleen per uur (hourly_all); die uren tellen we hieronder per zoekopdracht op.
        "dimensions": ["HOUR", "query"] if hourly else ["query"],
        "dataState": "hourly_all" if hourly else "all",
        "rowLimit": 25000 if hourly else 1000,
    }
    url = f"https://www.googleapis.com/webmasters/v3/sites/{quote(site, safe='')}/searchAnalytics/query"
    resp = requests.post(url, json=body, headers={"Authorization": f"Bearer {creds.token}"}, timeout=30)
    if resp.status_code != 200:
        try:
            detail = resp.json().get("error", {}).get("message", "")
        except Exception:
            detail = resp.text[:200]
        raise RuntimeError(f"Search Console antwoordde met {resp.status_code}: {detail}")
    data = pd.DataFrame([
        {"hour": r["keys"][0] if hourly else None, "query": r["keys"][-1],
         "clicks": r.get("clicks", 0), "impressions": r.get("impressions", 0)}
        for r in resp.json().get("rows", [])
    ])
    if data.empty:
        return pd.DataFrame(columns=["query", "impressions", "clicks"])
    if hourly:
        moment = pd.to_datetime(data["hour"], utc=True).dt.tz_convert("Europe/Amsterdam").dt.tz_localize(None)
        data = data[moment >= dt.datetime.now(ZoneInfo("Europe/Amsterdam")).replace(tzinfo=None) - dt.timedelta(hours=24)]
    data = data.groupby("query", as_index=False)[["impressions", "clicks"]].sum()
    data = data.sort_values(["impressions", "clicks"], ascending=False).head(limit).reset_index(drop=True)
    data[["impressions", "clicks"]] = data[["impressions", "clicks"]].astype(int)
    return data


def get_database_size_mb():
    """
    Huidige grootte van de database in MB, zoals Supabase de limiet toepast: de som over alle databases
    (niet alleen die van de app). Zo geeft de grafiek op Home hetzelfde getal als de opslagmelding per mail.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(sum(pg_database_size(datname)), 0) FROM pg_database")
            size_bytes = cur.fetchone()[0]
            # De som van Postgres komt als Decimal binnen; dat laat zich niet delen door een kommagetal (zoals de
            # limiet op Home), dus eerst naar een gewoon getal.
            return float(size_bytes) / (1024 * 1024)
    finally:
        conn.close()


def get_largest_objects(limit=8):
    """
    De grootste tabellen (inclusief indexen en bijbehorende opslag), zoals Supabase ze toont onder 'Database Size'.
    Geeft (rijen, totaal_bytes) terug: rijen = lijst van (naam, bytes); het percentage is t.o.v. de huidige database.
    """
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT schemaname || '.' || relname AS naam, pg_total_relation_size(relid) AS bytes
                FROM pg_stat_user_tables
                ORDER BY bytes DESC
                LIMIT %(limit)s
                """,
                {"limit": limit},
            )
            rows = [(r[0], float(r[1])) for r in cur.fetchall()]
            cur.execute("SELECT pg_database_size(current_database())")
            total = float(cur.fetchone()[0])
            return rows, total
    finally:
        conn.close()


def get_slow_movers(limit=100):
    """
    Boeken die het langst onafgebroken in voorraad staan (op basis van listing_date —
    let op: dat veld kan meebewegen bij een latere bewerking van het boek zelf).
    Alleen echte, actieve boeken (geen wachtrij, voorraad > 0).
    """
    conn = _dict_connect()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, ean, price, listing_date
                FROM books
                WHERE id > 0 AND COALESCE(queued, FALSE) = FALSE AND COALESCE(amount, 0) > 0
                ORDER BY listing_date ASC NULLS LAST
                LIMIT %(limit)s
                """,
                {"limit": limit},
            )
            return cur.fetchall()
    finally:
        conn.close()


# ---------- Bol.com Retailer API: concurrerende aanbiedingen ----------

@st.cache_data(ttl=250, max_entries=5)
def _get_bol_access_token():
    """
    Haalt een toegangstoken op bij Bol.com's Retailer API (client_credentials-flow).
    Vereist BOL_CLIENT_ID en BOL_CLIENT_SECRET in secrets/.env (aan te maken in het
    Bol Seller Dashboard onder Instellingen > API Instellingen). Het token is 5
    minuten geldig en wordt daarom hooguit eens per 250 seconden opnieuw opgehaald,
    zoals Bol.com zelf voorschrijft (niet bij elk verzoek een nieuw token vragen).
    """
    client_id = _get_secret("BOL_CLIENT_ID")
    client_secret = _get_secret("BOL_CLIENT_SECRET")
    if not client_id or not client_secret:
        return None
    credentials = base64.b64encode(f"{client_id}:{client_secret}".encode()).decode()
    try:
        resp = requests.post(
            "https://login.bol.com/token",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "Authorization": f"Basic {credentials}",
            },
            data={"grant_type": "client_credentials"},
            timeout=10,
        )
        if resp.ok:
            return resp.json().get("access_token")
    except requests.RequestException:
        pass
    return None


@st.cache_data(ttl=600, max_entries=50)
def lookup_bol_competing_offers(ean):
    """
    Haalt actuele concurrerende aanbiedingen op bij Bol.com voor dit EAN, via de
    Retailer API (bedoeld voor eigen verkopers — geen scraping). Geeft
    (aantal_aanbieders, laagste_prijs, hoogste_prijs) terug — aantal_aanbieders is
    0 als het product bij Bol bekend is maar niemand het aanbiedt, en (None, None,
    None) bij een fout of ontbrekende sleutels.
    """
    ean = (ean or "").strip()
    if not ean or ean == "0":
        return None, None, None

    token = _get_bol_access_token()
    if not token:
        return None, None, None

    try:
        resp = requests.get(
            f"https://api.bol.com/retailer/products/{ean}/offers",
            headers={
                "Accept": "application/vnd.retailer.v10+json",
                "Authorization": f"Bearer {token}",
            },
            timeout=15,
        )
    except requests.RequestException:
        return None, None, None

    if not resp.ok:
        return None, None, None
    try:
        data = resp.json()
    except ValueError:
        return None, None, None

    offers = data.get("offers") or []
    prices = [o["price"] for o in offers if o.get("price") is not None]
    laagste = min(prices) if prices else None
    hoogste = max(prices) if prices else None
    return len(offers), laagste, hoogste


def fmt2(value):
    """Geeft een bedrag terug met altijd exact twee decimalen en een komma als
    decimaalteken (bijv. 9.5 -> '9,50')."""
    try:
        return f"{float(value):.2f}".replace(".", ",")
    except (TypeError, ValueError):
        return value


def round_down_to_45_95(price):
    """Rondt af naar het eerstvolgende bedrag eindigend op ,45 of ,95, net onder 'price'."""
    if price is None:
        return None
    p = Decimal(str(price))
    candidate = Decimal(int(p)) + Decimal("0.95")
    while candidate >= p:
        candidate -= Decimal("0.50")
    return float(candidate)


def format_price_dot(value):
    """Formatteert een bedrag met precies 2 decimalen en een komma als decimaalteken
    (voor externe bronnen zoals Boekwinkeltjes' marktinfo en Bol, die zelf vaak een
    punt gebruiken) — voor consistentie gebruikt de hele app overal een komma.
    Geeft de waarde ongewijzigd terug als hij niet om te zetten is naar een getal."""
    try:
        return f"{float(value):.2f}".replace(".", ",")
    except (TypeError, ValueError):
        return value


@st.cache_data(ttl=3600, max_entries=50)
def lookup_bol_catalog_product(ean):
    """
    Haalt catalogusgegevens op bij Bol.com voor dit EAN (titel, auteur, fabrikant,
    beschrijving, pagina's, jaar, uitvoering) — als aanvulling wanneer
    Boekwinkeltjes/ISBNdb/Google Books deze niet vonden.

    ONZEKER: dit endpoint gebruikt een generieke 'attributes'/'parties'-structuur
    waarvan Bol de exacte veldnamen niet documenteert. Deze functie zoekt op
    trefwoorden in de veldnamen, wat minder betrouwbaar is dan een exacte
    koppeling en mogelijk bijgesteld moet worden na een eerste test.

    Geeft een dict terug met evt. 'title', 'author', 'manufacturer_name',
    'manufacturer_address', 'pages', 'year', 'binding', 'description',
    'length_cm', 'width_cm', 'thickness_cm' — of None bij een fout, ontbrekende
    sleutels, of onbekend ISBN.
    """
    ean = (ean or "").strip()
    if not ean or ean == "0":
        return None

    token = _get_bol_access_token()
    if not token:
        return None

    try:
        resp = requests.get(
            f"https://api.bol.com/retailer/content/catalog-products/{ean}",
            headers={
                "Accept": "application/vnd.retailer.v10+json",
                "Accept-Language": "nl",
                "Authorization": f"Bearer {token}",
            },
            timeout=15,
        )
    except requests.RequestException:
        return None
    if not resp.ok:
        return None
    try:
        data = resp.json()
    except ValueError:
        return None

    # De 'products'-wrapper is bij sommige responsvormen aanwezig, bij andere niet
    if isinstance(data, dict) and "products" in data:
        products = data.get("products") or []
        product = products[0] if products else None
    else:
        product = data
    if not product:
        return None

    result = {}

    # Auteur/fabrikant zitten waarschijnlijk in 'parties' (naam + rol)
    for party in product.get("parties") or []:
        role = (party.get("role") or party.get("type") or "").lower()
        name = party.get("name")
        if not name:
            continue
        if "auteur" in role or "author" in role or "schrijver" in role:
            result.setdefault("author", name)
        elif "fabrikant" in role or "manufacturer" in role:
            result.setdefault("manufacturer_name", name)
        elif "uitgever" in role or "publisher" in role:
            result.setdefault("manufacturer_name", result.get("manufacturer_name") or name)

    # Overige velden zitten waarschijnlijk in 'attributes' (id + waarde), op trefwoord gezocht
    bol_dimension_candidates = []
    for attr in product.get("attributes") or []:
        attr_id = (attr.get("id") or "").lower()
        values = attr.get("values") or []
        if not values:
            continue
        value = values[0].get("value")
        if not value:
            continue
        if "gewicht" in attr_id or "weight" in attr_id:
            _wg = parse_weight_to_grams(value, values[0].get("unitId") or values[0].get("unit"))
            if _wg:
                result.setdefault("weight_g", _wg)
        elif "titel" in attr_id or "title" in attr_id:
            result.setdefault("title", value)
        elif "adres" in attr_id and ("fabrikant" in attr_id or "manufacturer" in attr_id):
            result.setdefault("manufacturer_address", value)
        elif "contact" in attr_id or "e-mail" in attr_id or "email" in attr_id:
            result.setdefault("manufacturer_contact", value)
        elif "pagina" in attr_id or "pages" in attr_id:
            result.setdefault("pages", value)
        elif "jaar" in attr_id or "verschijning" in attr_id or "publicatiedatum" in attr_id:
            year_match = re.search(r"\d{4}", str(value))
            if year_match:
                result.setdefault("year", year_match.group(0))
        elif "uitvoering" in attr_id or "bindwijze" in attr_id or "binding" in attr_id:
            result.setdefault("binding", value)
        elif "samenvatting" in attr_id or "omschrijving" in attr_id or "beschrijving" in attr_id or "description" in attr_id:
            result.setdefault("description", value)
        elif "lengte" in attr_id or "length" in attr_id or "hoogte" in attr_id or "height" in attr_id:
            parsed = _parse_single_dimension_string(value) or _parse_single_dimension_string(f"{value} cm")
            if parsed:
                bol_dimension_candidates.append(parsed)
        elif "breedte" in attr_id or "width" in attr_id:
            parsed = _parse_single_dimension_string(value) or _parse_single_dimension_string(f"{value} cm")
            if parsed:
                bol_dimension_candidates.append(parsed)
        elif "dikte" in attr_id or "thickness" in attr_id or "diepte" in attr_id or "depth" in attr_id:
            parsed = _parse_single_dimension_string(value) or _parse_single_dimension_string(f"{value} cm")
            if parsed:
                bol_dimension_candidates.append(parsed)

    # Afmetingen uit de Bol-catalogus worden bewust niet meer overgenomen (onbetrouwbaar).

    return result if result else None


@st.cache_data(ttl=3600, max_entries=50)
def lookup_bol_category_names(ean):
    """
    Haalt bij Bol.com de categorie-hiërarchie (met leesbare namen) op waarin dit
    EAN is geplaatst, via de Product Placement-endpoint. Geeft een platte lijst
    van alle categorienamen in die hiërarchie terug (van breed naar specifiek),
    of een lege lijst bij een fout/ontbrekende sleutels.
    """
    ean = (ean or "").strip()
    if not ean or ean == "0":
        return []

    token = _get_bol_access_token()
    if not token:
        return []

    try:
        resp = requests.get(
            f"https://api.bol.com/retailer/products/{ean}/placement",
            headers={
                "Accept": "application/vnd.retailer.v10+json",
                "Authorization": f"Bearer {token}",
            },
            params={"country-code": "NL"},
            timeout=15,
        )
    except requests.RequestException:
        return []
    if not resp.ok:
        return []
    try:
        data = resp.json()
    except ValueError:
        return []

    names = []

    def _walk(node_list):
        for node in node_list or []:
            name = node.get("categoryName") or node.get("name")
            if name:
                names.append(name)
            _walk(node.get("subcategories"))

    _walk(data.get("categories"))
    return names


def find_matching_category(bol_category_names, threshold=None):
    """
    Vergelijkt de Bol-categorienamen (breed naar specifiek) met de Boekwinkeltjes-
    categorieën, en geeft de best passende (category1, category2) terug —
    category2 alleen gevuld als een subcategorie goed genoeg past.
    Geeft (None, None) terug als er geen voldoende goede match is.
    """
    if not bol_category_names:
        return None, None
    if threshold is None:
        threshold = int(get_setting("category_match_threshold", "90"))

    # Eerst de specifiekste: past een Bol-categorie goed bij een subcategorie, dan geeft die ook de hoofdcategorie.
    best_sub, best_sub_ratio = None, 0.0
    for bol_name in bol_category_names:
        for c1_value, opts in CATEGORY2_OPTIONS.items():
            for value, label in opts:
                if not value:
                    continue
                ratio = SequenceMatcher(None, bol_name.lower(), label.lower()).ratio() * 100
                if ratio > best_sub_ratio:
                    best_sub_ratio, best_sub = ratio, (c1_value, value)
    if best_sub is not None and best_sub_ratio >= threshold:
        return best_sub

    best_cat1 = None
    best_cat1_ratio = 0.0
    for bol_name in bol_category_names:
        for value, label in CATEGORY1_OPTIONS:
            ratio = SequenceMatcher(None, bol_name.lower(), label.lower()).ratio() * 100
            if ratio > best_cat1_ratio:
                best_cat1_ratio = ratio
                best_cat1 = value

    if best_cat1 is None or best_cat1_ratio < threshold:
        return None, None
    return best_cat1, None


def clean_boekwinkeltjes_title_and_bijz(titel, bijz):
    """
    Boekwinkeltjes vermeldt soms een druk in de titel (bijv. 'Titel / druk1') —
    die hoort er nooit bij en wordt eraf gehaald. Gebeurt dat, dan is het
    jaartal vooraan in Bijzonderheden ook niet meer betrouwbaar en wordt dat
    ook verwijderd. Daarnaast wordt 'Gebonden' met een hoofdletter altijd naar
    kleine letters omgezet, voor consistentie.
    Geeft (titel, bijz) terug, ongewijzigd als er niets te doen was.
    """
    cleaned_titel = titel
    cleaned_bijz = bijz

    if titel:
        new_titel = re.sub(r"\s*/\s*druk\s*\d*\s*$", "", titel, flags=re.IGNORECASE).strip()
        if new_titel and new_titel != titel.strip():
            cleaned_titel = new_titel
            if bijz:
                cleaned_bijz = re.sub(r"^\s*\d{4}\s*,\s*", "", bijz)

    if cleaned_bijz:
        cleaned_bijz = cleaned_bijz.replace("Gebonden", "gebonden")

    return cleaned_titel, cleaned_bijz


# ---------- Vaste boekenprijs (Commissariaat voor de Media, devasteboekenprijs.nl) ----------
# Openbare raadpleegpagina, per ISBN één verzoek, alleen bij het aanmaken van een nieuw boek (door een mens
# in gang gezet). De site laat via robots.txt geen automatische bezoekers toe: houd het daarom bij dit lage,
# per boek enkele gebruik en bevraag de site nooit in bulk. Bij elke fout geeft de opzoeking gewoon None.
VBP_URL = "https://devasteboekenprijs.nl/raadplegen-prijzen/"


class _VbpRows(HTMLParser):
    """Leest de rijen (tr.clickable-row) van de resultaattabel: per rij de celteksten en de link."""
    def __init__(self):
        super().__init__()
        self.rows, self._row, self._cell, self._href = [], None, None, None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "tr" and "clickable-row" in (a.get("class") or ""):
            self._row, self._href = [], a.get("data-href")
        elif tag == "td" and self._row is not None:
            self._cell = []

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)

    def handle_endtag(self, tag):
        if tag == "td" and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append((self._row, self._href))
            self._row = None


@st.cache_data(ttl=30 * 24 * 3600, max_entries=300, show_spinner=False)
def _vbp_fetch(isbn13):
    """Eén opvraging. Geeft een dict, of None als het ISBN niet in het register staat; een netwerk- of
    HTTP-fout geeft een uitzondering (en wordt daardoor niet in de cache bewaard)."""
    resp = requests.get(
        VBP_URL, params={"q": isbn13, "appearance_date_search": "", "appearance_search": ""}, timeout=8,
        headers={"User-Agent": "Severein-boekbeheer (opzoeking per ISBN bij het invoeren van een nieuw boek)"},
    )
    resp.raise_for_status()
    parser = _VbpRows()
    parser.feed(resp.text)
    for cells, href in parser.rows:
        for i, cell in enumerate(cells):
            if re.sub(r"\D", "", cell) == isbn13 and len(cells) >= i + 4:
                vorm, uitgever, prijs_txt = cells[i + 1], cells[i + 2], cells[i + 3]
                m = re.search(r"(\d+)[,.](\d{2})", prijs_txt)
                if not m:
                    continue
                return {
                    "price": float(f"{m.group(1)}.{m.group(2)}"),
                    "title": cells[0], "author": cells[i - 1] if i >= 1 else "", "binding": vorm, "publisher": uitgever,
                    "url": ("https://devasteboekenprijs.nl" + href) if href and href.startswith("/") else VBP_URL,
                }
    return None


def lookup_vaste_boekenprijs(isbn13):
    """Vaste boekenprijs, titel, vorm en uitgever uit het register van het Commissariaat voor de Media.
    Geeft None als het ISBN niet bekend is of de opzoeking mislukt (nooit een uitzondering)."""
    isbn13 = re.sub(r"\D", "", isbn13 or "")
    if len(isbn13) != 13:
        return None
    try:
        return _vbp_fetch(isbn13)
    except Exception:
        return None


_TUSSENVOEGSELS = {"van", "de", "den", "der", "het", "'t", "ter", "ten", "te", "von", "vom", "zu", "la", "le", "du", "del", "della",
                   "di", "da", "dos", "das", "al", "el", "bin", "ibn", "op", "in", "aan", "onder", "over", "uit", "tot", "'s"}


_EN_AL = re.compile(r"[\s,;/]*(?:\b(?:e\.?\s?a\.?|et\.?\s?al\.?|c\.?\s?s\.?|en\s+anderen|and\s+others)(?=\s*$))", re.I)


def _sort_one_name(name):
    """Eén naam naar 'achternaam, voornaam' (zie author_to_sort_form)."""
    name = " ".join((name or "").split())
    if not name or "," in name:
        return name
    parts = name.split(" ")
    if not (2 <= len(parts) <= 5) or any(re.search(r"\d", p) or (p.isupper() and len(p) > 3 and "." not in p) for p in parts):
        return name
    # achternaam = laatste woord, plus eventuele tussenvoegsels er direct voor (van der, de, ...)
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in _TUSSENVOEGSELS:
        i -= 1
    first = parts[:i]
    if not first:
        return name
    return f"{parts[-1]}, {' '.join(first + parts[i:-1])}"


def author_to_sort_form(name):
    """Auteursnaam uit het register naar de schrijfwijze van de app:
      'Heidi Aalbrecht'                 -> 'Aalbrecht, Heidi'
      'Jan van der Berg'                -> 'Berg, Jan van der'
      'Bart Severein, Jules Severein'   -> 'Severein, Bart / Severein, Jules'
      'Bart Severein e.a.'              -> 'Severein, Bart / e.a.'   (ook 'et al', 'c.s.', 'en anderen')
    Meerdere namen worden met ' / ' gescheiden; 'e.a.' komt als aparte auteur achteraan. Een naam die al
    'achternaam, voornaam' is, blijft staan. Namen van één woord of die op een organisatie lijken blijven ongemoeid."""
    text = " ".join((name or "").split())
    if not text:
        return text
    e_a = False
    stripped = _EN_AL.sub("", text)
    if stripped != text:
        e_a, text = True, stripped.strip()
    # scheiden op ; / & en ' en ' / ' and '
    chunks = [c.strip() for c in re.split(r"\s*(?:;|/|&)\s*|\s+(?:en|and)\s+", text, flags=re.I) if c.strip()]
    names = []
    for chunk in chunks:
        if "," in chunk:
            segs = [s.strip() for s in chunk.split(",") if s.strip()]
            # alleen een lijst van namen als elk stuk uit meerdere woorden bestaat; 'Severein, Bart' is al gesorteerd
            if len(segs) > 1 and all(len(s.split()) >= 2 for s in segs):
                names.extend(segs)
                continue
        names.append(chunk)
    out = [_sort_one_name(n) for n in names]
    if e_a:
        out.append("e.a.")
    return " / ".join(out)


_VBP_BINDING_NL = {"hardback": "gebonden", "hardcover": "gebonden", "gebonden": "gebonden", "paperback": "paperback",
                   "softcover": "paperback", "pocket": "pocket"}
_BINDING_WORDS = re.compile(r"\b(gebonden|hardcover|paperback|softcover|pocket|ringband|spiraalgebonden)\b", re.I)


def apply_binding_to_bijz(bijz, vorm):
    """Zet de vorm uit het register (Hardback, Paperback, ...) in Bijzonderheden: een bestaande vormaanduiding
    wordt vervangen, anders komt hij achteraan. Onbekende vormen laten de tekst ongemoeid."""
    term = _VBP_BINDING_NL.get((vorm or "").strip().lower())
    if not term:
        return bijz
    bijz = (bijz or "").strip()
    if _BINDING_WORDS.search(bijz):
        return _BINDING_WORDS.sub(term, bijz, count=1)
    return f"{bijz}, {term}" if bijz else term


# ---------- Abebooks: laagste prijs, voor boeken die elders niet worden aangeboden ----------
# LET OP: dit gebruikt een onofficieel adres van de AbeBooks-website (geen
# gedocumenteerde API) en de robots.txt van die site staat geautomatiseerde
# toegang niet toe. Het kan dus zonder waarschuwing veranderen of geblokkeerd
# worden. Daarom is alles hieronder zo gemaakt dat een mislukking nooit de pagina
# breekt, en dat we het alleen aanroepen als een boek bij Boekwinkeltjes én Bol
# nergens te koop is (dus zelden), met maximaal één verzoek per ISBN per uur.
# Er is bewust geen enkele omweg ingebouwd als het geblokkeerd wordt.
# Het antwoord van Abebooks is niet gedocumenteerd: het lezen ervan (hieronder) is
# voorzichtig en toont bij twijfel liever niets dan een verkeerd bedrag.

ABEBOOKS_PRICING_URL = "https://www.abebooks.com/servlet/DWRestService/pricingservice"


class AbebooksError(Exception):
    """De opzoeking bij Abebooks is mislukt. 'raw' bevat (een stuk van) wat Abebooks teruggaf, voor diagnose."""

    def __init__(self, message, raw=""):
        super().__init__(message)
        self.raw = raw


@st.cache_data(ttl=3600, max_entries=50)
def _fetch_abebooks_pricing(isbn13):
    """
    Haalt het ruwe prijsantwoord van Abebooks op: één verzoek, met een korte
    time-out (het bestand waar dit op gebaseerd is heeft er geen, waardoor de
    pagina kon blijven hangen). Een mislukking geeft een AbebooksError, en die
    wordt door st.cache_data niet onthouden — een tijdelijke storing blijft dus
    niet een uur hangen. Een geslaagd antwoord (ook 'geen aanbod') wordt wel een
    uur onthouden.
    """
    payload = {
        "action": "getPricingDataByISBN",
        "isbn": isbn13,
        "container": f"pricingService-{isbn13}",
    }
    try:
        resp = requests.post(
            ABEBOOKS_PRICING_URL, data=payload, timeout=8,
            headers={"User-Agent": "Boekbeheer-prijscontrole/1.0"},
        )
    except requests.RequestException as e:
        raise AbebooksError(t('geen verbinding met Abebooks ({0})', type(e).__name__))
    if not resp.ok:
        raise AbebooksError(f"Abebooks antwoordde met HTTP {resp.status_code}", resp.text[:1500])
    try:
        return resp.json()
    except ValueError:
        raise AbebooksError("Abebooks gaf geen leesbaar (JSON-)antwoord", resp.text[:1500])


_ABE_CURRENCY_NAMES = {
    "USD": "US$", "US$": "US$", "EUR": "€", "€": "€", "GBP": "£", "£": "£", "CAD": "CA$", "AUD": "AU$",
}
# Sleutels waar 'price' in zit maar die niet de prijs van een aanbod zijn.
_ABE_PRICE_EXCLUDE = ("max", "high", "avg", "average", "ship", "post", "tax", "list", "retail", "msrp", "original", "discount", "saving")
# Sleutels die zelf al zeggen dat het om de laagste prijs gaat.
_ABE_LOWEST_HINTS = ("min", "low", "from", "best", "cheap", "start")
# Sleutels die een aantal gevonden boeken aangeven.
_ABE_COUNT_KEYS = ("count", "bookcount", "totalcount", "totalresults", "numresults", "resultcount", "numberofresults", "itemcount", "numbooks", "totalbooks")


def _abebooks_currency(text):
    """Maakt van een gevonden valuta-aanduiding iets veiligs om te tonen ('US$', '€', ...), of None."""
    if not isinstance(text, str):
        return None
    text = text.strip()
    if text.upper() in _ABE_CURRENCY_NAMES:
        return _ABE_CURRENCY_NAMES[text.upper()]
    if re.fullmatch(r"[A-Za-z$€£]{1,4}", text):  # bv. een onbekende code als 'SEK'; geen vrije tekst doorlaten
        return text
    return None


_ABE_AMOUNT_RE = re.compile(
    r"\s*(?P<pre>US\$|CA\$|AU\$|[$€£]|[A-Z]{3})?\s*(?P<num>\d[\d.,]*)\s*(?P<post>US\$|CA\$|AU\$|[$€£]|[A-Z]{3})?\s*"
)


def _abebooks_parse_amount(value):
    """
    Geeft (bedrag of None, valuta of None). Begrijpt getallen en teksten die ALLEEN
    uit een bedrag bestaan, eventueel met een valuta ervoor of erachter: 'US$ 2.40',
    '2,40', '$2.40', 'EUR 3.10' of '1.234,56'. Staat er nog iets anders in de tekst
    (andere woorden of cijfers, bijv. 'vanaf 3 verkopers: 2,40'), dan wordt er
    bewust niets gelezen: liever geen bedrag dan het verkeerde cijfer pakken.
    Een bedrag van 0 of lager telt niet.
    """
    if isinstance(value, bool):
        return None, None
    if isinstance(value, (int, float)):
        return (float(value), None) if value > 0 else (None, None)
    if not isinstance(value, str):
        return None, None
    match = _ABE_AMOUNT_RE.fullmatch(value)
    if not match:
        return None, None
    number = match.group("num").rstrip(".,")
    if "." in number and "," in number:
        decimal_sep = "." if number.rfind(".") > number.rfind(",") else ","
        thousands_sep = "," if decimal_sep == "." else "."
        number = number.replace(thousands_sep, "").replace(decimal_sep, ".")
    else:
        sep = "." if "." in number else ("," if "," in number else None)
        if sep:
            parts = number.split(sep)
            if len(parts) > 2 or len(parts[-1]) == 3:  # meerdere scheidingstekens, of 3 cijfers erachter: duizendtallen
                number = "".join(parts)
            else:
                number = parts[0] + "." + parts[1]
    try:
        amount = float(number)
    except ValueError:
        return None, None
    if not 0 < amount < 100000:
        return None, None
    return amount, _abebooks_currency(match.group("pre") or match.group("post"))


def _abebooks_walk(node, key="", path=""):
    """Geeft van alle 'bladeren' in het antwoord (pad, laatste sleutel, waarde)."""
    if isinstance(node, dict):
        for child_key, child in node.items():
            yield from _abebooks_walk(child, str(child_key), f"{path}.{child_key}" if path else str(child_key))
    elif isinstance(node, list):
        for index, child in enumerate(node):
            yield from _abebooks_walk(child, key, f"{path}[{index}]")
    else:
        yield path, key, node


def parse_abebooks_pricing(data):
    """
    Leest het ruwe antwoord van Abebooks. Geeft (status, bedrag, valuta, bron):
      'price'      - laagste bedrag gevonden; 'bron' is het veld waar het uit kwam
      'none'       - er is duidelijk geen aanbod (een aantal van 0, of een lege prijs)
      'unreadable' - niets herkenbaars; liever niets tonen dan raden
    Eerst telt wat al in de sleutel zegt dat het de laagste prijs is (minPrice,
    lowestPrice, ...); anders de laagste van de overige prijsvelden. Maximum-,
    verzend-, gemiddelde- en adviesprijzen tellen niet mee.
    """
    leaves = list(_abebooks_walk(data))

    currency_hint = None
    for _, key, value in leaves:
        if "currency" in key.lower() and isinstance(value, str) and currency_hint is None:
            currency_hint = _abebooks_currency(value)

    candidates = []  # (bedrag, valuta, pad, sleutel)
    empty_price_seen = False
    for path, key, value in leaves:
        lowered = key.lower()
        if "price" not in lowered or any(word in lowered for word in _ABE_PRICE_EXCLUDE):
            continue
        amount, currency = _abebooks_parse_amount(value)
        if amount is not None:
            candidates.append((amount, currency, path, lowered))
        elif value is None or (isinstance(value, str) and value.strip() in ("", "0", "0.00", "0,00")) or value == 0:
            empty_price_seen = True

    if candidates:
        hinted = [c for c in candidates if any(hint in c[3] for hint in _ABE_LOWEST_HINTS)]
        amount, currency, path, _ = min(hinted or candidates, key=lambda c: c[0])
        return "price", amount, currency or currency_hint, path

    zero_count_seen = any(
        key.lower() in _ABE_COUNT_KEYS and str(value).strip() == "0" for _, key, value in leaves
    )
    if zero_count_seen or empty_price_seen:
        return "none", None, None, None
    return "unreadable", None, None, None


# --- Omrekenen naar euro: de dagelijkse referentiekoersen van de Europese Centrale Bank ---
# Officiële bron, gratis en zonder sleutel, bedoeld voor machines. Gepubliceerd rond
# 16:00 op elke werkdag, voor circa 30 valuta (USD, GBP, CAD, AUD, ...), als het aantal
# eenheden vreemde valuta per 1 euro. Het is een referentiekoers: je werkelijke
# omrekenkosten (bank, creditcard) liggen er altijd net even anders — vandaar '±'.

ECB_RATES_URL = "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
_ECB_NS = "{http://www.ecb.int/vocabulary/2002-08-01/eurofxref}"
# Hoe een valuta in ons vakje getoond wordt -> ISO-code bij de ECB. Een kaal '$' is
# bewust niet opgenomen: dat kan een Amerikaanse, Canadese of Australische dollar
# zijn, en dan rekenen we liever niet om dan met de verkeerde.
_CURRENCY_DISPLAY_TO_ISO = {"US$": "USD", "£": "GBP", "CA$": "CAD", "AU$": "AUD", "€": "EUR"}


class ExchangeRateError(Exception):
    """De wisselkoersen konden niet worden opgehaald of gelezen."""


def parse_ecb_rates(xml_bytes):
    """
    Leest de ECB-feed. Geeft ({ISO-code: aantal per 1 euro}, datum als 'jjjj-mm-dd').
    Weigert alles wat niet klopt (geen koersen, onleesbaar, of een bestand met
    DTD/entiteiten, dat hoort er niet in en is een bekende manier om een
    XML-lezer te misbruiken) in plaats van door te gaan met half werk.
    """
    if b"<!DOCTYPE" in xml_bytes.upper() or b"<!ENTITY" in xml_bytes.upper():
        raise ExchangeRateError("onverwachte inhoud in het koersbestand")
    try:
        root = ET.fromstring(xml_bytes)
    except ET.ParseError as e:
        raise ExchangeRateError(f"koersbestand niet te lezen ({e})")
    rates, rate_date = {}, None
    for cube in root.iter(_ECB_NS + "Cube"):
        if "time" in cube.attrib:
            rate_date = cube.attrib["time"]
        if "currency" in cube.attrib and "rate" in cube.attrib:
            try:
                rate = float(cube.attrib["rate"])
            except ValueError:
                continue
            if rate > 0:
                rates[cube.attrib["currency"]] = rate
    if not rates:
        raise ExchangeRateError(t("geen koersen in het bestand"))
    if not (isinstance(rate_date, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", rate_date)):
        rate_date = "onbekende datum"
    return rates, rate_date


@st.cache_data(ttl=21600, max_entries=5)
def _fetch_ecb_rates():
    """Haalt de koersen op (maximaal eens per 6 uur). Een mislukking wordt niet onthouden."""
    try:
        resp = requests.get(ECB_RATES_URL, timeout=8)
        resp.raise_for_status()
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "onbekend"
        raise ExchangeRateError(t('de ECB antwoordde met een foutmelding (HTTP {0})', status))
    except requests.RequestException as e:
        raise ExchangeRateError(t('geen verbinding met de ECB ({0})', type(e).__name__))
    return parse_ecb_rates(resp.content)


def convert_to_eur(amount, display_currency):
    """
    Rekent een bedrag in 'display_currency' (zoals getoond: 'US$', '£', 'CA$', 'SEK', ...)
    om naar euro. Geeft (bedrag in euro of None, toelichting). De toelichting zegt welke
    koers is gebruikt, of waarom er niet is omgerekend; die is bedoeld voor de
    technische details, niet voor het vakje zelf.
    """
    iso = _CURRENCY_DISPLAY_TO_ISO.get(display_currency)
    if iso is None and isinstance(display_currency, str) and re.fullmatch(r"[A-Z]{3}", display_currency):
        iso = display_currency  # een ISO-code als 'SEK'; de ECB publiceert er circa 30
    if iso is None:
        return None, t("'{0}' is niet eenduidig genoeg om om te rekenen", display_currency)
    if iso == "EUR":
        return None, "het bedrag staat al in euro"
    try:
        rates, rate_date = _fetch_ecb_rates()
    except ExchangeRateError as e:
        return None, t('omrekenen naar euro lukte niet: {0}', e)
    rate = rates.get(iso)
    if rate is None:
        return None, t('de ECB publiceert geen koers voor {0}', iso)
    rate_text = f"{rate:.4f}".rstrip("0").rstrip(".").replace(".", ",")
    return round(amount / rate, 2), t('1 euro = {0} {1} (referentiekoers van de ECB, {2})', rate_text, iso, rate_date)


# Onthouden (10 min), ook een mislukte opzoeking: anders wacht elke klik op een keuzelijst opnieuw op de time-out.
@st.cache_data(ttl=600, show_spinner=False, max_entries=50)
def lookup_abebooks_lowest_price(isbn):
    """
    Zoekt het laagste bedrag voor dit ISBN bij Abebooks. Geeft altijd een dict
    terug (nooit een uitzondering), met 'status' ('price', 'none', 'unreadable' of
    'error'), 'amount', 'currency', 'source' (uit welk veld het bedrag kwam),
    'message' (bij 'error') en 'raw' (wat Abebooks teruggaf, voor controle), plus
    'amount_eur' (het omgerekende bedrag in euro, of None) en 'rate_note' (welke
    koers is gebruikt, of waarom er niet is omgerekend). Alle velden zijn altijd aanwezig.
    """
    result = {
        "status": "error", "amount": None, "currency": None, "source": None, "message": None, "raw": "",
        "amount_eur": None, "rate_note": None,
    }
    isbn13 = re.sub(r"\D", "", normalize_isbn(isbn) or "")
    if len(isbn13) != 13:
        result["message"] = t("geen geldig ISBN om op te zoeken")
        return result
    try:
        data = _fetch_abebooks_pricing(isbn13)
    except AbebooksError as e:
        result["message"] = str(e)
        result["raw"] = e.raw
        return result
    result["raw"] = json.dumps(data, ensure_ascii=False, indent=1)[:2000]
    status, amount, currency, source = parse_abebooks_pricing(data)
    result.update(status=status, amount=amount, currency=currency, source=source)
    if status == "unreadable":
        result["message"] = t("het antwoord van Abebooks bevat niets wat de app herkent")
    if status == "price" and currency:
        result["amount_eur"], result["rate_note"] = convert_to_eur(amount, currency)
    return result


def abebooks_box_line(result):
    """De regel voor het blauwe vakje, bijv. 'Op Abebooks is het laagste bedrag US$ 2,40'."""
    if result["status"] == "price":
        amount_text = f"{result['amount']:.2f}".replace(".", ",")
        if result["currency"]:
            line = t('Op Abebooks is het laagste bedrag {0} {1}', result['currency'], amount_text)
            if result.get("amount_eur") is not None:
                line += f" (± € {result['amount_eur']:.2f})".replace(".", ",")
            return line
        return t('Op Abebooks is het laagste bedrag {0} (valuta onbekend)', amount_text)
    if result["status"] == "none":
        return t("Ook op Abebooks wordt dit boek momenteel niet aangeboden.")
    return t("Abebooks kon niet worden geraadpleegd (zie de technische details hieronder).")


# ---------- cron-job.org (overzicht van de 5 geplande taken op Home) ----------
# cron-job.org hanteert een DAGLIMIET van standaard 100 API-verzoeken per dag
# (niet per minuut) — elke ververing kost hier 6 verzoeken (1 voor de lijst + 5
# voor de geschiedenis per taak). Vandaar de relatief lange cache-tijd (6 uur —
# dit hoeft niet super actueel te zijn), zodat regelmatig bezoek aan Home
# gedurende de dag niet alsnog tegen die daglimiet aanloopt.

CRON_JOB_API_BASE = "https://api.cron-job.org"


# De statuscodes van cron-job.org voor de laatste uitvoering van een taak (zie de REST API-documentatie, 'JobStatus').
CRON_JOB_STATUS_LABELS = {
    0: "Nog niet gedraaid",
    1: "✅ Geslaagd",
    2: "⚠️ Mislukt (DNS-fout)",
    3: "⚠️ Mislukt (geen verbinding)",
    4: "⚠️ Mislukt (HTTP-fout)",
    5: "⚠️ Mislukt (time-out)",
    6: "⚠️ Mislukt (te veel antwoord)",
    7: "⚠️ Mislukt (ongeldige URL)",
    8: "⚠️ Mislukt (interne fout bij cron-job.org)",
    9: "⚠️ Mislukt (onbekende reden)",
    10: "⚠️ Mislukt (controlepagina)",
}


def cron_status_label(code):
    """De tekst voor een statuscode. Een code die we niet kennen toont de code zelf, nooit een streepje: dat zou een mislukking verbergen."""
    if code is None:
        return "–"
    if code in CRON_JOB_STATUS_LABELS:
        return t(CRON_JOB_STATUS_LABELS[code])
    return t("⚠️ Onbekende status ({0})", code)


def failed_cron_jobs(jobs):
    """De taken waarvan de laatste uitvoering mislukte: elke code vanaf 2 (ook een code die we nog niet kennen)."""
    return [job for job in jobs if isinstance(job.get("lastStatus"), int) and job["lastStatus"] >= 2]


@st.cache_data(ttl=300, max_entries=20)
def get_github_workflow_runs(workflow_file, around_epoch, window_seconds=600):
    """
    De uitvoeringen van één GitHub Actions-workflow die rond een bepaald tijdstip (epoch, in seconden) zijn gestart, nieuwste eerst:
    lijst van {"created": tijdstip (UTC), "status", "conclusion", "seconds" (looptijd of None)}. Geeft (runs, foutmelding) terug.
    Op tijdstip filteren is nodig omdat sommige workflows (bijv. de webshop) elk kwartier draaien: de laatste run van een
    dagelijkse taak is dan snel niet meer te vinden in de laatste paar runs.
    """
    repo = _get_secret("GITHUB_REPO")
    token = _get_secret("GITHUB_TOKEN")
    if not repo or not token:
        return [], t("GITHUB_REPO en/of GITHUB_TOKEN zijn niet ingesteld.")
    start = dt.datetime.fromtimestamp(around_epoch - window_seconds, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    end = dt.datetime.fromtimestamp(around_epoch + window_seconds, tz=dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    try:
        resp = requests.get(
            f"https://api.github.com/repos/{repo}/actions/workflows/{workflow_file}/runs",
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
            params={"per_page": 30, "created": f"{start}..{end}"},
            timeout=15,
        )
        if not resp.ok:
            return [], f"GitHub gaf {resp.status_code} terug"
        runs = []
        for r in resp.json().get("workflow_runs", []):
            def _t(key):
                value = r.get(key)
                return dt.datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None
            created, started, updated = _t("created_at"), _t("run_started_at"), _t("updated_at")
            seconds = (updated - started).total_seconds() if started and updated and r.get("status") == "completed" else None
            runs.append({"created": created, "started": started, "status": r.get("status"), "conclusion": r.get("conclusion"), "seconds": seconds})
        return runs, None
    except (requests.RequestException, ValueError) as e:
        return [], f"Netwerkfout: {e}"


def github_run_duration_label(run):
    """Looptijd van een GitHub-run als '47s', '3m 12s' of '2u 14m'; voor een run die nog bezig is 'bezig sinds UU:MM'."""
    if run is None:
        return "–"
    if run["status"] != "completed":
        started = run.get("started") or run.get("created")
        return t("bezig sinds {0}", format_datetime_nl(started)[-8:-3]) if started else t("bezig")
    seconds = run.get("seconds")
    if seconds is None:
        return "–"
    seconds = int(round(seconds))
    if seconds < 60:
        return f"{seconds}s"
    if seconds < 3600:
        return f"{seconds // 60}m {seconds % 60:02d}s"
    return f"{seconds // 3600}u {(seconds % 3600) // 60:02d}m"


def github_run_label(run):
    """Korte tekst voor één GitHub-run: geslaagd, mislukt, bezig of geannuleerd."""
    if run is None:
        return "–"
    if run["status"] != "completed":
        return t("⏳ Bezig")
    labels = {"success": "✅ Geslaagd", "failure": "❌ Mislukt", "cancelled": "⚪ Geannuleerd", "timed_out": "❌ Time-out",
              "skipped": "⚪ Overgeslagen"}
    if run["conclusion"] in labels:
        return t(labels[run["conclusion"]])
    return f"⚠️ {run['conclusion'] or t('onbekend')}"


def github_run_for_cron_job(job, max_gap_seconds=600):
    """
    De GitHub-run die bij de laatste uitvoering van een cron-job.org-taak hoort: de workflow uit de URL van de taak, en daarin de
    run die het dichtst bij het tijdstip van die uitvoering is gestart. Geeft (run of None, foutmelding of None).
    """
    match = re.search(r"/workflows/([^/]+)/dispatches", job.get("url") or "")
    last_exec = job.get("lastExecution") or 0
    if not match or not last_exec:
        return None, None
    runs, error = get_github_workflow_runs(match.group(1), int(last_exec))
    if error:
        return None, error
    moment = dt.datetime.fromtimestamp(last_exec, tz=dt.timezone.utc)
    close = [r for r in runs if r["created"] and abs((r["created"] - moment).total_seconds()) <= max_gap_seconds]
    if not close:
        return None, None
    return min(close, key=lambda r: abs((r["created"] - moment).total_seconds())), None


@st.cache_data(ttl=21600, max_entries=5)
def get_cron_job_status():
    """
    Haalt de lijst van alle cron-job.org-taken op, met per taak: titel, laatste
    uitvoering (tijdstip, status, duur in ms) en eerstvolgende uitvoering.
    Geeft (taken, foutmelding) terug — foutmelding is None bij succes, zodat
    Home kan tonen wat er precies misging in plaats van alleen 'niets gevonden'.
    """
    api_key = _get_secret("CRON_JOB_API_KEY")
    if not api_key:
        return [], t("CRON_JOB_API_KEY is niet ingesteld.")
    try:
        resp = requests.get(
            f"{CRON_JOB_API_BASE}/jobs",
            headers={"Authorization": f"Bearer {api_key}"},
            timeout=15,
        )
        if not resp.ok:
            return [], f"cron-job.org gaf {resp.status_code} terug: {resp.text[:300]}"
        return resp.json().get("jobs", []), None
    except requests.RequestException as e:
        return [], f"Netwerkfout: {e}"




# ---------- Auteursteksten (webshop: korte tekst bovenaan een auteurspagina) ----------

def _webshop_authors_module():
    """webshop/authors.py (dezelfde groepering als de webshop gebruikt), ook vanuit het dashboard te importeren."""
    import sys
    from pathlib import Path
    root = str(Path(__file__).resolve().parent.parent)
    if root not in sys.path:
        sys.path.insert(0, root)
    from webshop import authors as webshop_authors
    return webshop_authors


@st.cache_data(ttl=300, max_entries=5)
def get_webshop_authors():
    """
    Auteurs die nu een eigen pagina in de webshop hebben (minstens 3 boeken te koop, of 2 als ze al een pagina hadden): lijst van {"slug", "name", "count"}, meeste
    boeken eerst. Zelfde regels als de webshop (webshop/authors.py en de selectie van boeken in webshop/build.py).
    """
    df = load_books()
    if df.empty:
        return []
    for col, default in (("pending_create", False), ("queued", False)):
        if col not in df.columns:
            df[col] = default
    ok = (
        (df["amount"].fillna(0) > 0) & ~df["pending_create"].fillna(False).astype(bool) & ~df["queued"].fillna(False).astype(bool)
        & df["price"].notna() & (df["price"] > 0) & df["title"].fillna("").astype(str).str.strip().ne("")
    )
    books = [{"id": int(r["id"]), "author": r["author"]} for _, r in df[ok].iterrows()]
    _mod = _webshop_authors_module()
    try:
        _conn = psycopg2.connect(get_db_url())
        try:
            with _conn.cursor() as _cur:
                _known = _mod.known_page_slugs(_cur)
        finally:
            _conn.close()
    except Exception:
        _known = set()
    _more, pages = _mod.build_authors(books, known=_known)
    titles = {int(r["id"]): str(r["title"]) for _, r in df[ok].iterrows()}
    return sorted(({"slug": p["slug"], "name": p["name"], "count": len(p["books"]),
                    "titles": [titles.get(int(b if not isinstance(b, dict) else b.get("id")), "") for b in p["books"][:3]]} for p in pages),
                  key=lambda a: (-a["count"], a["name"].lower()))


def get_author_display_names():
    """
    {slug: nette naam} voor álle auteurs met boeken te koop in de webshop, ook als dat er minder dan 3 zijn (dan is er geen pagina).
    Zo toont Auteursbeheer ook bij bewaarde teksten zonder pagina een nette naam ("N.D. Walsch" in plaats van "walsch nd").
    """
    try:
        df = load_books()
        if df.empty:
            return {}
        for col, default in (("pending_create", False), ("queued", False)):
            if col not in df.columns:
                df[col] = default
        ok = (
            (df["amount"].fillna(0) > 0) & ~df["pending_create"].fillna(False).astype(bool) & ~df["queued"].fillna(False).astype(bool)
            & df["price"].notna() & (df["price"] > 0) & df["title"].fillna("").astype(str).str.strip().ne("")
        )
        books = [{"id": int(r["id"]), "author": r["author"]} for _, r in df[ok].iterrows()]
        _more, pages = _webshop_authors_module().build_authors(books, min_page=1)
        return {p["slug"]: p["name"] for p in pages}
    except Exception:
        return {}   # alleen een nettere weergave: een fout hier mag Auteursbeheer niet stoppen


def get_author_texts():
    """{slug: {"name", "text"}} van alle bewaarde auteursteksten (ook van auteurs die nu geen pagina hebben)."""
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            try:
                cur.execute("SELECT slug, COALESCE(name, ''), COALESCE(text, '') FROM author_texts")
            except Exception:
                conn.rollback()
                return None   # tabel bestaat nog niet (auteursteksten.sql)
            return {r[0]: {"name": r[1], "text": r[2]} for r in cur.fetchall()}
    finally:
        conn.close()


def save_author_text(slug, name, text):
    """Bewaart (of wist, bij lege tekst) de tekst van een auteur. De rij blijft bestaan, zodat de naam bewaard blijft."""
    text = " ".join((text or "").split())
    conn = psycopg2.connect(get_db_url())
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO author_texts (slug, name, text, updated_at) VALUES (%(slug)s, %(name)s, %(text)s, now())
                ON CONFLICT (slug) DO UPDATE SET name = excluded.name, text = excluded.text, updated_at = now()
                """,
                {"slug": slug, "name": name, "text": text},
            )
        conn.commit()
    finally:
        conn.close()
