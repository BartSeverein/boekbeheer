"""Alleen-lezen test: hoe geeft Boekwinkeltjes bestellingen terug? (geen gegevens van kopers, geen schrijfacties)"""
import json
import api_client


def samenvatting(naam, **filters):
    try:
        data = api_client.get_orders_page(page=1, **filters)
    except Exception as e:  # noqa: BLE001
        print(f"[{naam}] fout: {str(e)[:200]}")
        return
    if isinstance(data, dict):
        print(f"[{naam}] sleutels in antwoord: {sorted(data.keys())}")
        meta = {k: v for k, v in data.items() if not isinstance(v, (list, dict))}
        print(f"[{naam}] overige velden: {meta}")
        for k, v in data.items():
            if isinstance(v, dict):
                print(f"[{naam}] {k}: {json.dumps(v)[:300]}")
    orders = api_client._extract_list(data, "orders")
    print(f"[{naam}] {len(orders)} bestellingen op pagina 1")
    for o in orders[:8] + (["..."] if len(orders) > 16 else []) + orders[-8:] if len(orders) > 8 else orders:
        if o == "...":
            print("   ...")
            continue
        b = o.get("book") or {}
        print(f"   id={o.get('id')} datum={o.get('date')} status={o.get('status')} boek_id={b.get('id')} ean={b.get('ean')}")
    if orders:
        print(f"[{naam}] eerste datum: {orders[0].get('date')} | laatste datum: {orders[-1].get('date')}")


samenvatting("zonder filter")
# Welke filters kent de API? Staat het antwoord anders als we een datumfilter meegeven?
for naam, f in [("from", {"from": "2026-11-29"}), ("dateFrom", {"dateFrom": "2026-11-29"}),
                ("since", {"since": "2026-11-29"}), ("sort=-date", {"sort": "-date"}),
                ("order=desc", {"order": "desc"}), ("status=new", {"status": "new"})]:
    samenvatting(naam, **f)
