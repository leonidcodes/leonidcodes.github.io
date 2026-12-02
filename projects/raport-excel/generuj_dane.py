"""Tworzy przykładowe, celowo "brudne" pliki CSV ze sprzedażą (dane testowe do demo).

Każdy miesiąc to osobny plik — tak jak często eksportują je systemy kasowe.
Błędy wprowadzone celowo: różne formaty dat, przecinek dziesiętny, spacje
i wielkość liter w nazwach, duplikaty, puste wiersze, brakujące ilości.
"""
import csv
import random
from pathlib import Path

random.seed(42)
OUT = Path(__file__).parent / "dane"
OUT.mkdir(exist_ok=True)

PRODUCTS = {"Chleb żytni": 14.0, "Bagietka": 6.0, "Drożdżówka": 5.0, "Tort": 160.0, "Rogal": 3.5}
SHOPS = ["Centrum", "Krzyki", "Psie Pole"]


def messy_name(name: str) -> str:
    r = random.random()
    if r < 0.15:
        return name.upper()
    if r < 0.3:
        return f"  {name.lower()} "
    return name


for month in (1, 2, 3):
    rows = []
    for _ in range(120):
        day = random.randint(1, 28)
        product = random.choice(list(PRODUCTS))
        qty = random.randint(1, 40) if product != "Tort" else random.randint(1, 3)
        price = PRODUCTS[product]
        date = f"2026-{month:02d}-{day:02d}" if random.random() < 0.6 else f"{day:02d}.{month:02d}.2026"
        rows.append([date, random.choice(SHOPS), messy_name(product), str(qty), f"{price:.2f}".replace(".", ",")])
    rows += random.sample(rows, 5)                                   # duplikaty
    rows.insert(30, ["", "", "", "", ""])                            # pusty wiersz
    rows.insert(60, [f"2026-{month:02d}-10", "Centrum", "Bagietka", "", "6,00"])   # brak ilości
    rows.insert(90, ["31.02.2026", "Krzyki", "Rogal", "4", "3,50"])  # błędna data
    with open(OUT / f"sprzedaz_2026_{month:02d}.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f, delimiter=";")
        w.writerow(["Data", "Sklep", "Produkt", "Ilość", "Cena"])
        w.writerows(rows)

print(f"Zapisano pliki w {OUT}")
