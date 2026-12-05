"""
weekly_status.py — De wekelijkse status-PDF: alle grafieken van Home, op een witte achtergrond.

Elke zaterdag om 7:45 (via cron-job.org en de workflow 'Wekelijkse status-PDF') wordt Home draaiend in een onzichtbare
Streamlit-sessie (als beheerder) uitgevoerd. Alle grafieken die Home dan tekent, worden zoals je ze ziet in de PDF gezet,
met hun kop en toelichting. Tabellen, 'Geplande taken' en de lijsten met laatste orders/boeken/syncs horen er niet bij.
De PDF gaat naar Dropbox (map /Status in de Dropbox-app) en per e-mail naar TODO-ontvanger STATUS_MAIL_TO (standaard bart@severein.nl).

Naam: Status_JJJJ-WW.pdf (ISO-weeknummer, met voorloopnul); titel: "Status boek- en kaartbeheersysteem - JJJJ, week W".
Is Dropbox of e-mail niet ingesteld of mislukt, dan wordt het andere kanaal toch geprobeerd en eindigt de run met een foutmelding.
"""

import datetime as dt
import io
import json
import os
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Amsterdam")
ROOT = Path(__file__).parent
DASHBOARD = ROOT / "dashboard"
DEFAULT_TO = "bart@severein.nl"
DROPBOX_FOLDER = "/Status"
CHART_WIDTH_PX = 1000
SCALE = 2


def week_labels(today=None):
    """(titel, bestandsnaam) voor de huidige ISO-week."""
    today = today or dt.datetime.now(TZ).date()
    year, week, _ = today.isocalendar()
    return f"Status boek- en kaartbeheersysteem - {year}, week {week}", f"Status_{year}-{week:02d}.pdf"


def _walk(block):
    """Alle elementen van een AppTest-boom in schermvolgorde, ook die in kolommen (st.columns) en uitklappers."""
    children = getattr(block, "children", None)
    if not isinstance(children, dict):
        return
    for key in sorted(children):
        el = children[key]
        if isinstance(getattr(el, "children", None), dict):   # een blok (kolom, uitklapper, ...): erin kijken
            yield from _walk(el)
        else:
            yield el


def collect_home_charts():
    """Draait Home en geeft een lijst van {'titel', 'figuur' (plotly-Figure), 'toelichting'}. Plus een lijst met waarschuwingen."""
    from streamlit.testing.v1 import AppTest
    import plotly.graph_objects as go

    sys.path.insert(0, str(DASHBOARD))
    os.chdir(DASHBOARD)
    at = AppTest.from_file(str(DASHBOARD / "home_page.py"), default_timeout=900)
    # Een eigen, niet-bestaande beheerder: zo wordt niemands 'laatst gezien' bijgewerkt.
    at.session_state["user"] = {"id": 0, "short_name": "status-pdf", "full_name": "Status-PDF", "role": "beheerder", "language": "nl"}
    at.run()
    problems = [str(e.value) for e in at.exception]

    charts, title, last = [], None, None
    for el in _walk(at.main):
        kind = getattr(el, "type", "")
        if kind in ("subheader", "header"):
            title, last = el.value, None
        elif kind == "plotly_chart":
            proto = el.proto
            spec = getattr(getattr(proto, "figure", None), "spec", None) or getattr(proto, "spec", None)
            if not spec:
                continue
            last = {"titel": title or "", "figuur": go.Figure(json.loads(spec)), "toelichting": ""}
            charts.append(last)
        elif kind == "caption" and last is not None and not last["toelichting"]:
            last["toelichting"] = str(el.value)
        elif kind in ("divider", "dataframe", "table"):
            last = None
    return charts, problems


def figure_png(fig):
    """Figuur als PNG met witte achtergrond (met kaleido)."""
    import plotly.io as pio

    fig.update_layout(template="plotly_white", paper_bgcolor="white", plot_bgcolor="white", font=dict(color="#222222"))
    height = int(fig.layout.height or 450)
    return pio.to_image(fig, format="png", width=CHART_WIDTH_PX, height=height, scale=SCALE), CHART_WIDTH_PX / height


def _latin1(text):
    """De ingebouwde PDF-lettertypen kennen alleen Latin-1 (€ en é kunnen wel); emoji e.d. laten we weg."""
    return "".join(c for c in str(text) if ord(c) < 256 or c == "€").strip()


def build_pdf(title, charts, notes=()):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.lib.units import cm
    from reportlab.platypus import Image, KeepTogether, Paragraph, SimpleDocTemplate, Spacer

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm, bottomMargin=1.6 * cm,
                            title=_latin1(title), author="Boek- en kaartbeheersysteem")
    h1 = ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=18, leading=22, textColor=colors.black, spaceAfter=4)
    sub = ParagraphStyle("sub", fontName="Helvetica", fontSize=9, leading=11, textColor=colors.HexColor("#555555"), spaceAfter=10)
    h2 = ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=colors.black, spaceBefore=8, spaceAfter=3)
    cap = ParagraphStyle("cap", fontName="Helvetica", fontSize=8, leading=10, textColor=colors.HexColor("#555555"), spaceAfter=8)

    width = A4[0] - 3.6 * cm
    story = [Paragraph(_latin1(title), h1),
             Paragraph(f"Gemaakt op {dt.datetime.now(TZ):%d-%m-%Y %H:%M}", sub)]
    for note in notes:
        story.append(Paragraph(_latin1(note), cap))
    for chart in charts:
        png, ratio = chart["png"], chart["ratio"]
        height = min(width / ratio, 12 * cm)
        block = [Paragraph(_latin1(chart["titel"]), h2), Image(io.BytesIO(png), width=height * ratio, height=height)]
        if chart["toelichting"]:
            block.append(Paragraph(_latin1(chart["toelichting"]), cap))
        else:
            block.append(Spacer(1, 6))
        story.append(KeepTogether(block))
    doc.build(story)
    return buf.getvalue()


def upload_to_dropbox(filename, data):
    """Zet de PDF in /Status van de Dropbox-app (overschrijft dezelfde naam). Geeft het pad terug."""
    import requests
    import dropbox_backup as dbx

    if not dbx.is_configured():
        raise dbx.DropboxError("Dropbox is niet ingesteld (DROPBOX_APP_KEY/SECRET/REFRESH_TOKEN ontbreken)")
    token = dbx.get_access_token()
    path = f"{DROPBOX_FOLDER}/{filename}"
    resp = requests.post(
        dbx.UPLOAD_URL,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/octet-stream",
                 "Dropbox-API-Arg": json.dumps({"path": path, "mode": "overwrite", "mute": True})},
        data=data, timeout=300)
    dbx._check(resp, "Uploaden naar Dropbox")
    return resp.json().get("path_display") or path


def run():
    title, filename = week_labels()
    charts, problems = collect_home_charts()
    if not charts:
        raise RuntimeError("Home gaf geen enkele grafiek terug" + (f": {problems[0]}" if problems else ""))

    rendered, skipped = [], []
    for c in charts:
        try:
            c["png"], c["ratio"] = figure_png(c["figuur"])
            rendered.append(c)
        except Exception as exc:   # één onleesbare grafiek mag de rest niet tegenhouden
            skipped.append(f"{c['titel'] or '(zonder kop)'}: {type(exc).__name__}")
    if not rendered:
        raise RuntimeError("Geen enkele grafiek kon als afbeelding worden gemaakt (is kaleido met Chrome beschikbaar?): " + "; ".join(skipped))

    notes = []
    if skipped:
        notes.append("Niet getoond: " + "; ".join(skipped))
    if problems:
        notes.append("Meldingen bij het opbouwen van Home: " + "; ".join(p[:120] for p in problems))
    pdf = build_pdf(title, rendered, notes)
    print(f"PDF gemaakt: {filename}, {len(rendered)} grafieken, {len(pdf) / 1024:.0f} kB")

    errors = []
    try:
        print("Dropbox:", upload_to_dropbox(filename, pdf))
    except Exception as exc:
        errors.append(f"Dropbox: {exc}")
    try:
        from notifications import send_email
        body = f"In de bijlage de wekelijkse status van het boek- en kaartbeheersysteem ({len(rendered)} grafieken)."
        if notes:
            body += "\n\n" + "\n".join(notes)
        send_email(title, body, attachments=[(filename, pdf, "application/pdf")], to=os.environ.get("STATUS_MAIL_TO") or DEFAULT_TO)
        print("E-mail verstuurd.")
    except Exception as exc:
        errors.append(f"E-mail: {exc}")
    if errors:
        raise RuntimeError("; ".join(errors))


if __name__ == "__main__":
    run()
