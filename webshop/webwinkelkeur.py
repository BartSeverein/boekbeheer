"""
webshop/webwinkelkeur.py — WebwinkelKeur-API: beoordelingen ophalen (voor de footer) en uitnodigingen versturen (na verzending).

Instellingen (omgevingsvariabelen / GitHub-secrets):
  WEBWINKELKEUR_ID    het webshop-ID uit het WebwinkelKeur-dashboard (Installatie > API voor ontwikkelaars)
  WEBWINKELKEUR_CODE  de API-sleutel uit hetzelfde scherm (alleen op de server gebruiken, nooit in de pagina's)
  WEBWINKELKEUR_DELAY aantal dagen na verzending voordat de uitnodiging wordt verstuurd (standaard 5)
Zonder ID en sleutel doet dit bestand niets en gaat alles verder zoals voorheen.
"""
import requests

BASE = "https://dashboard.webwinkelkeur.nl/api/1.0"


def configured(cfg):
    return bool(cfg.get("wwk_id") and cfg.get("wwk_code"))


def fetch_summary(cfg, log=print):
    """{'avg': 4.19, 'amount': 26} (schaal 1-5) of None als er niets (bruikbaars) is."""
    if not configured(cfg):
        return None
    try:
        r = requests.get(f"{BASE}/ratings_summary.json", params={"id": cfg["wwk_id"], "code": cfg["wwk_code"]}, timeout=20)
        data = r.json() if r.ok else None
        if not data or data.get("status") != "success":
            log(f"WebwinkelKeur: beoordelingen niet opgehaald ({r.status_code}: {(data or {}).get('message', '')}).")
            return None
        d = data.get("data") or {}
        avg, amount = float(d.get("rating_average") or 0), int(d.get("amount") or 0)
        return {"avg": avg, "amount": amount} if amount > 0 and avg > 0 else None
    except Exception as exc:
        log(f"WebwinkelKeur: beoordelingen niet opgehaald ({exc}).")
        return None


def send_invitation(cfg, email, name, order_no, log=print):
    """Zet een uitnodiging in de wachtrij van WebwinkelKeur. Dubbele (zelfde e-mail en bestelling) wordt daar genegeerd."""
    if not configured(cfg) or not email:
        return False
    body = {"email": email, "order": str(order_no), "language": "nl", "delay": int(cfg.get("wwk_delay") or 0),
            "client": "boekbeheer-webshop"}
    if name:
        body["customer_name"] = name
    try:
        r = requests.post(f"{BASE}/invitations.json", params={"id": cfg["wwk_id"], "code": cfg["wwk_code"]}, json=body, timeout=20)
        data = r.json() if r.content else {}
        ok = data.get("status") == "success"
        log(f"WebwinkelKeur: uitnodiging voor bestelling #{order_no}: {data.get('message') or r.status_code}.")
        return ok
    except Exception as exc:
        log(f"WebwinkelKeur: uitnodiging voor bestelling #{order_no} mislukt ({exc}).")
        return False
