"""Łączy miesięczne pliki CSV ze sprzedażą i tworzy raport Excel.

Użycie:
    python raport.py [folder_z_csv] [plik_wyjściowy.xlsx]

Domyślnie czyta ./dane/*.csv i zapisuje ./raport_sprzedazy.xlsx.
Wymaga: pip install openpyxl
"""
import csv
import sys
from collections import defaultdict
from datetime import date, datetime
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

MONEY = '#,##0.00 "zł"'
HEADER_FILL = PatternFill("solid", fgColor="2A5BD7")
HEADER_FONT = Font(bold=True, color="FFFFFF")
TOTAL_FONT = Font(bold=True)
THIN = Side(style="thin", color="D0D4DB")
MONTHS_PL = ["", "Styczeń", "Luty", "Marzec", "Kwiecień", "Maj", "Czerwiec", "Lipiec",
             "Sierpień", "Wrzesień", "Październik", "Listopad", "Grudzień"]


def parse_date(text: str) -> date:
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d/%m/%Y"):
        try:
            return datetime.strptime(text.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(f"nieprawidłowa data: {text!r}")


def parse_number(text: str) -> float:
    cleaned = text.strip().replace(" ", "").replace(" ", "").replace(",", ".")
    if not cleaned:
        raise ValueError("puste pole")
    return float(cleaned)


def normalize_name(text: str) -> str:
    text = " ".join(text.split())
    return text[:1].upper() + text[1:].lower() if text else text


def load(folder: Path):
    clean, rejected, seen = [], [], set()
    files = sorted(folder.glob("*.csv"))
    if not files:
        sys.exit(f"Brak plików CSV w folderze {folder}")
    for path in files:
        with open(path, encoding="utf-8-sig", newline="") as f:
            sample = f.read(2048)
            f.seek(0)
            delimiter = ";" if sample.count(";") >= sample.count(",") else ","
            reader = csv.reader(f, delimiter=delimiter)
            next(reader, None)  # nagłówek
            for line_no, row in enumerate(reader, start=2):
                if not any(cell.strip() for cell in row):
                    continue  # pusty wiersz — pomijamy po cichu
                where = f"{path.name}:{line_no}"
                try:
                    if len(row) < 5:
                        raise ValueError("za mało kolumn")
                    record = {
                        "data": parse_date(row[0]),
                        "sklep": normalize_name(row[1]),
                        "produkt": normalize_name(row[2]),
                        "ilosc": int(parse_number(row[3])),
                        "cena": parse_number(row[4]),
                    }
                except ValueError as exc:
                    rejected.append((where, ";".join(row), str(exc)))
                    continue
                key = tuple(record.values())
                if key in seen:
                    rejected.append((where, ";".join(row), "duplikat"))
                    continue
                seen.add(key)
                record["wartosc"] = round(record["ilosc"] * record["cena"], 2)
                clean.append(record)
    return clean, rejected, len(files)


def style_header(ws, row: int, ncols: int):
    for col in range(1, ncols + 1):
        c = ws.cell(row=row, column=col)
        c.fill, c.font = HEADER_FILL, HEADER_FONT
        c.alignment = Alignment(horizontal="center", vertical="center")


def autofit(ws, min_width=10, max_width=60):
    for col in ws.columns:
        width = max((len(str(c.value)) for c in col if c.value is not None), default=0)
        ws.column_dimensions[get_column_letter(col[0].column)].width = max(min_width, min(max_width, width + 2))


def build(clean, rejected, n_files, out: Path):
    wb = Workbook()

    # --- Podsumowanie: produkty x miesiące ---
    ws = wb.active
    ws.title = "Podsumowanie"
    months = sorted({(r["data"].year, r["data"].month) for r in clean})
    products = sorted({r["produkt"] for r in clean})
    table = defaultdict(float)
    for r in clean:
        table[(r["produkt"], (r["data"].year, r["data"].month))] += r["wartosc"]

    ws["A1"] = "Raport sprzedaży"
    ws["A1"].font = Font(bold=True, size=16)
    ws["A2"] = (f"Plików: {n_files} · poprawnych wierszy: {len(clean)} · odrzuconych: {len(rejected)} · "
                f"wygenerowano {datetime.now():%Y-%m-%d %H:%M}")
    ws["A2"].font = Font(italic=True, color="5D636E")

    head = 4
    headers = ["Produkt"] + [f"{MONTHS_PL[m]} {y}" for y, m in months] + ["Razem"]
    ws.append([])
    for col, value in enumerate(headers, start=1):
        ws.cell(row=head, column=col, value=value)
    style_header(ws, head, len(headers))

    for i, product in enumerate(products, start=head + 1):
        ws.cell(row=i, column=1, value=product)
        for j, ym in enumerate(months, start=2):
            ws.cell(row=i, column=j, value=round(table[(product, ym)], 2)).number_format = MONEY
        last = get_column_letter(len(months) + 1)
        total = ws.cell(row=i, column=len(months) + 2, value=f"=SUM(B{i}:{last}{i})")
        total.number_format, total.font = MONEY, TOTAL_FONT

    total_row = head + len(products) + 1
    ws.cell(row=total_row, column=1, value="Razem").font = TOTAL_FONT
    for col in range(2, len(headers) + 1):
        letter = get_column_letter(col)
        c = ws.cell(row=total_row, column=col, value=f"=SUM({letter}{head + 1}:{letter}{total_row - 1})")
        c.number_format, c.font = MONEY, TOTAL_FONT
        c.border = Border(top=Side(style="medium"))
    for row in ws.iter_rows(min_row=head, max_row=total_row, max_col=len(headers)):
        for c in row:
            c.border = Border(left=THIN, right=THIN, top=c.border.top if c.border.top.style else THIN, bottom=THIN)
    ws.freeze_panes = ws.cell(row=head + 1, column=2)
    autofit(ws, min_width=14)
    ws.column_dimensions["A"].width = 18

    chart = BarChart()
    chart.type, chart.grouping, chart.overlap = "col", "stacked", 100
    chart.title, chart.y_axis.title = "Sprzedaż wg miesięcy", "zł"
    data = Reference(ws, min_col=1, max_col=len(months) + 1, min_row=head + 1, max_row=total_row - 1)
    cats = Reference(ws, min_col=2, max_col=len(months) + 1, min_row=head)
    chart.add_data(data, from_rows=True, titles_from_data=True)
    chart.set_categories(cats)
    chart.width, chart.height = 18, 9
    ws.add_chart(chart, f"A{total_row + 3}")

    # --- Sprzedaż wg sklepów ---
    ws_s = wb.create_sheet("Sklepy")
    ws_s.append(["Sklep", "Liczba transakcji", "Wartość"])
    style_header(ws_s, 1, 3)
    by_shop = defaultdict(lambda: [0, 0.0])
    for r in clean:
        by_shop[r["sklep"]][0] += 1
        by_shop[r["sklep"]][1] += r["wartosc"]
    for shop, (cnt, val) in sorted(by_shop.items(), key=lambda kv: -kv[1][1]):
        ws_s.append([shop, cnt, round(val, 2)])
        ws_s.cell(row=ws_s.max_row, column=3).number_format = MONEY
    autofit(ws_s, min_width=16)

    # --- Dane po czyszczeniu ---
    ws_d = wb.create_sheet("Dane")
    ws_d.append(["Data", "Sklep", "Produkt", "Ilość", "Cena", "Wartość"])
    style_header(ws_d, 1, 6)
    for r in sorted(clean, key=lambda r: (r["data"], r["sklep"], r["produkt"])):
        ws_d.append([r["data"], r["sklep"], r["produkt"], r["ilosc"], r["cena"], r["wartosc"]])
        row = ws_d.max_row
        ws_d.cell(row=row, column=1).number_format = "yyyy-mm-dd"
        ws_d.cell(row=row, column=5).number_format = MONEY
        ws_d.cell(row=row, column=6).number_format = MONEY
    ws_d.auto_filter.ref = ws_d.dimensions
    ws_d.freeze_panes = "A2"
    autofit(ws_d, min_width=12)

    # --- Odrzucone wiersze (do sprawdzenia przez klienta) ---
    ws_r = wb.create_sheet("Odrzucone")
    ws_r.append(["Plik:wiersz", "Zawartość", "Powód"])
    style_header(ws_r, 1, 3)
    for item in rejected:
        ws_r.append(list(item))
    autofit(ws_r)

    wb.save(out)


def main():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # polskie znaki w konsoli Windows
    here = Path(__file__).parent
    folder = Path(sys.argv[1]) if len(sys.argv) > 1 else here / "dane"
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else here / "raport_sprzedazy.xlsx"
    clean, rejected, n_files = load(folder)
    build(clean, rejected, n_files, out)
    total = sum(r["wartosc"] for r in clean)
    print(f"Gotowe: {out.name} — {len(clean)} wierszy, {len(rejected)} odrzuconych, łącznie {total:,.2f} zł")


if __name__ == "__main__":
    main()
