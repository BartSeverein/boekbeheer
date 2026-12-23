"""
categorie_test.py — ALLEEN LEZEN. Laat zien wat de Boekwinkeltjes-API over categorieën teruggeeft:
  1. GET /categories: de lijst met nieuwe categorieën (structuur en eerste items);
  2. een paar boeken uit GET /books: welke velden er zijn (categoryId, category1, category2, category3) en hun waarden.
Er wordt niets opgeslagen of gewijzigd.
"""
import json

import api_client

print("=== GET /categories ===")
try:
    data = api_client._request("GET", "/categories")
except Exception as e:   # noqa: BLE001
    data = None
    print(f"Mislukt: {e}")
if data is not None:
    text = json.dumps(data, ensure_ascii=False, indent=1)
    print(f"Type: {type(data).__name__}; lengte van de JSON: {len(text)} tekens")
    print(text[:3500])
    items = api_client._extract_list(data, "categories") if isinstance(data, (dict, list)) else []
    print(f"\nAantal items op het hoogste niveau: {len(items)}")
    if items and isinstance(items[0], dict):
        print("Velden van een item:", sorted(items[0].keys()))

print("\n=== Eerste boeken uit GET /books ===")
page = api_client.get_books_page(page=1, per_page=5)
books = api_client._extract_list(page, "books")
for b in books[:5]:
    print({k: b.get(k) for k in ("id", "title", "categoryId", "category1", "category2", "category3") if k in b or k == "categoryId"})
if books:
    print("Alle velden van een boek:", sorted(books[0].keys()))
