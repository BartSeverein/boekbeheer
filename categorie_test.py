"""
categorie_test.py — ALLEEN LEZEN. Haalt alle boeken bij Boekwinkeltjes op en toont welke waarden category1/category2/category3
daar nu in staan (met aantallen), zodat te zien is in welke notatie de nieuwe categorieën via de API gaan.
Er worden geen boekgegevens opgeslagen of gewijzigd en niets naar de database geschreven.
"""
from collections import Counter

import api_client

c1, c2, pair, c3 = Counter(), Counter(), Counter(), Counter()
total = 0
for book in api_client.iter_all_books():
    total += 1
    a, b, c = book.get("category1"), book.get("category2"), book.get("category3")
    c1[a] += 1
    c2[b] += 1
    c3[c] += 1
    pair[(a, b)] += 1
print(f"\n{total} boeken bekeken.\n")
print("category1 (waarde: aantal):")
for k, n in c1.most_common(60):
    print(f"  {k!r}: {n}")
print("\nhoogste combinaties category1 / category2:")
for (a, b), n in pair.most_common(40):
    print(f"  {a!r} / {b!r}: {n}")
print(f"\ncategory2 verschillende waarden: {len(c2)}; category3 verschillende waarden: {len(c3)}")
