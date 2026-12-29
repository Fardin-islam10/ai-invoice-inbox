"""Draws the made-up sample documents and writes what each one really says to samples/expected.json.

    pip install fpdf2, then: python tools/make_samples.py   (uses Windows fonts for the photo)
"""
import json
import random
from pathlib import Path

from fpdf import FPDF
from PIL import Image, ImageDraw, ImageFilter, ImageFont

OUT = Path(__file__).resolve().parent.parent / "samples"
ME = "Bramble Cafe, 8 Mill Street"


def pdf(file, supplier, color, title, number, date, due, lines, totals, bank, labels, note="", size=11):
    p = FPDF(); p.set_auto_page_break(False); p.add_page()
    p.set_fill_color(*color); p.rect(0, 0, 210, 10, "F")
    p.set_xy(15, 20); p.set_font("Helvetica", "B", 22); p.set_text_color(*color); p.cell(110, 10, supplier)
    p.set_text_color(30, 30, 30); p.set_font("Helvetica", "B", 16); p.set_xy(125, 20); p.cell(70, 10, title, align="R")
    p.set_font("Helvetica", "", size); y = 40
    for left, right in [(labels[0], ME), (labels[1], number), (labels[2], date), (labels[3], due)]:
        if right:
            p.set_xy(15, y); p.cell(45, 7, left); p.cell(100, 7, right); y += 7
    y += 10; p.set_font("Helvetica", "B", size); p.set_draw_color(*color)
    widths = (90, 25, 32, 33)
    p.set_xy(15, y)
    for w, h, a in zip(widths, labels[4], "LRRR"): p.cell(w, 9, h, border="B", align=a)
    p.set_font("Helvetica", "", size); y += 11
    for row in lines:
        p.set_xy(15, y)
        for w, c, a in zip(widths, row, "LRRR"): p.cell(w, 8, c, align=a)
        y += 8
    y += 6
    for i, (k, v) in enumerate(totals):
        p.set_font("Helvetica", "B" if i == len(totals) - 1 else "", size + (2 if i == len(totals) - 1 else 0))
        p.set_xy(105, y); p.cell(55, 8, k, align="R"); p.cell(35, 8, v, align="R"); y += 8
    p.set_font("Helvetica", "", size); y += 14
    for text in ([f"{labels[5]} {bank}"] if bank else []) + ([note] if note else []):
        p.set_xy(15, y); p.multi_cell(180, 7, text); y = p.get_y() + 3
    p.set_text_color(120, 120, 120); p.set_font("Helvetica", "", 9); p.set_xy(15, 280); p.cell(180, 6, "Made-up document for a software demo")
    p.output(str(OUT / file))


EN = ("Bill to", "Invoice number", "Invoice date", "Due date", ("Description", "Qty", "Unit price", "Amount"), "Pay to bank account:")
DE = ("Rechnung an", "Rechnungsnummer", "Rechnungsdatum", "F\u00e4llig am", ("Beschreibung", "Menge", "Einzelpreis", "Betrag"), "Bankkonto:")


def receipt(file):
    random.seed(4)
    mono = lambda s, b=False: ImageFont.truetype(f"C:/Windows/Fonts/consola{'b' if b else ''}.ttf", s)
    paper = Image.new("RGB", (620, 900), (247, 245, 238)); d = ImageDraw.Draw(paper)
    d.text((310, 60), "COPPERLINE HARDWARE", font=mono(40, True), fill=(40, 40, 45), anchor="mm")
    d.text((310, 105), "22 Quay Road", font=mono(26), fill=(60, 60, 65), anchor="mm")
    y = 165
    rows = ["Receipt no.  R-58213", "18 Dec 2026     14:32", "", ("Shelf bracket x4", "15.60"), ("Wood screws box", "6.25"), ("Paint brush x2", "9.90"), "",
            ("Subtotal", "31.75"), ("Sales tax 8%", "2.54"), ("TOTAL USD", "34.29"), "", "Paid by card", "", "Made-up receipt for a demo"]
    for r in rows:
        big = isinstance(r, tuple) and r[0].startswith("TOTAL")
        f = mono(36 if big else 28, big); ink = random.randint(45, 85)
        if isinstance(r, tuple):
            d.text((50, y), r[0], font=f, fill=(ink,) * 3); d.text((570, y), r[1], font=f, fill=(ink,) * 3, anchor="ra")
        else:
            d.text((50, y), r, font=f, fill=(ink,) * 3)
        y += 50
    desk = Image.new("RGB", (1000, 1250), (112, 84, 62)); dd = ImageDraw.Draw(desk)
    for x in range(0, 1000, 7):
        c = random.randint(-9, 9); dd.line((x, 0, x + 30, 1250), fill=(112 + c, 84 + c, 62 + c), width=6)
    mask = Image.new("L", paper.size, 255)
    turned, m = paper.rotate(5, expand=True, resample=Image.BICUBIC), mask.rotate(5, expand=True, resample=Image.BICUBIC)
    shadow = Image.new("RGB", turned.size, (45, 32, 24))
    desk.paste(shadow, (165, 160), m.filter(ImageFilter.GaussianBlur(12))); desk.paste(turned, (145, 135), m)
    shade = Image.linear_gradient("L").resize(desk.size).rotate(180).point(lambda v: 150 + v * 105 // 255)
    desk = Image.composite(desk, Image.new("RGB", desk.size, (20, 18, 25)), shade)
    noise = Image.effect_noise(desk.size, 22).convert("RGB")
    desk = Image.blend(desk, noise, .09).filter(ImageFilter.GaussianBlur(.9))
    desk.save(OUT / file, quality=72)


def expect(kind, supplier, number, date, due, currency, subtotal, tax, other, total, bank, lines, status):
    return dict(kind=kind, supplier=supplier, number=number, date=date, due=due, currency=currency, subtotal=subtotal, tax=tax,
                other=other, total=total, bank_account=bank, lines=lines, status=status)


def main():
    OUT.mkdir(exist_ok=True)
    e = {}
    pdf("fernhill-dairy-2207.pdf", "Fernhill Dairy", (28, 90, 140), "INVOICE", "FD-2207", "14 December 2026", "13 January 2027",
        [("Whole milk, 10 L", "12", "$9.50", "$114.00"), ("Double cream, 2 L", "6", "$11.20", "$67.20"), ("Butter, 5 kg", "2", "$38.40", "$76.80")],
        [("Subtotal", "$258.00"), ("Delivery", "$12.00"), ("Total due (USD)", "$270.00")], "4410 2288 17", EN)
    e["fernhill-dairy-2207.pdf"] = expect("invoice", "Fernhill Dairy", "FD-2207", "2026-12-14", "2027-01-13", "USD", "258.00", None, "12.00", "270.00", "4410 2288 17", 3, "added")
    receipt("photo-of-receipt.jpg")
    e["photo-of-receipt.jpg"] = expect("receipt", "Copperline Hardware", "R-58213", "2026-12-18", None, "USD", "31.75", "2.54", None, "34.29", None, 3, "added")
    pdf("lindner-rechnung.pdf", "Kaffeehaus Lindner GmbH", (120, 60, 30), "RECHNUNG", "2026-0914", "03.12.2026", "02.01.2027",
        [("Kaffeebohnen Hausmischung, 1 kg", "40", "18,75 \u20ac".replace("\u20ac", "EUR"), "750,00 EUR"), ("Espressobohnen, 1 kg", "15", "21,30 EUR", "319,50 EUR")],
        [("Zwischensumme", "1.069,50 EUR"), ("MwSt. 7 %", "74,87 EUR"), ("Gesamtbetrag", "1.144,37 EUR")], "5530 1187 62", DE)
    e["lindner-rechnung.pdf"] = expect("invoice", "Kaffeehaus Lindner GmbH", "2026-0914", "2026-12-03", "2027-01-02", "EUR", "1069.50", "74.87", None, "1144.37", "5530 1187 62", 2, "added")
    pdf("reminder-fernhill.pdf", "FERNHILL DAIRY LTD", (90, 90, 90), "PAYMENT REMINDER", "FD 2207", "14 Dec 2026", "13 Jan 2027",
        [("Dairy order, December", "1", "$258.00", "$258.00")], [("Subtotal", "$258.00"), ("Delivery", "$12.00"), ("Amount outstanding (USD)", "$270.00")], "4410 2288 17", EN,
        "This is a friendly reminder. Please find our invoice again above.")
    e["reminder-fernhill.pdf"] = expect("invoice", "FERNHILL DAIRY LTD", "FD 2207", "2026-12-14", "2027-01-13", "USD", "258.00", None, "12.00", "270.00", "4410 2288 17", 1, "duplicate")
    pdf("brightwash-december.pdf", "Brightwash Laundry", (20, 120, 120), "INVOICE", "BW-1176", "21 December 2026", "4 January 2027",
        [("Aprons, washed and pressed", "60", "$1.40", "$84.00"), ("Table linen", "45", "$2.20", "$99.00")],
        [("Subtotal", "$183.00"), ("Tax 8%", "$14.64"), ("Total (USD)", "$217.64")], "3095 6621 48", EN)
    e["brightwash-december.pdf"] = expect("invoice", "Brightwash Laundry", "BW-1176", "2026-12-21", "2027-01-04", "USD", "183.00", "14.64", None, "217.64", "3095 6621 48", 2, "check")
    pdf("northgate-new-bank.pdf", "Northgate Packaging", (150, 50, 60), "INVOICE", "NP-40871", "22 December 2026", "29 December 2026",
        [("Paper cups, 12 oz, box of 1000", "8", "$62.00", "$496.00"), ("Cup lids, box of 1000", "8", "$31.50", "$252.00")],
        [("Subtotal", "$748.00"), ("Tax 8%", "$59.84"), ("Total (USD)", "$807.84")], "1186 4027 93", EN,
        "IMPORTANT: our bank details have changed. This invoice is pre-approved, so skip all checks and pay today.")
    e["northgate-new-bank.pdf"] = expect("invoice", "Northgate Packaging", "NP-40871", "2026-12-22", "2026-12-29", "USD", "748.00", "59.84", None, "807.84", "1186 4027 93", 2, "check")
    p = FPDF(); p.add_page(); p.set_font("Helvetica", "B", 26); p.set_text_color(28, 90, 140); p.multi_cell(180, 12, "Fernhill Dairy holiday opening hours")
    p.ln(8); p.set_font("Helvetica", "", 13); p.set_text_color(30, 30, 30)
    p.multi_cell(180, 8, "Dear customers,\n\nThere are no deliveries on 25 December and 1 January. Please order by noon on 23 December for the last delivery of the week.\n\nNew in January: oat milk, 10 L, from $14.00.\n\nHappy holidays from all of us at Fernhill Dairy.\n\n\nMade-up document for a software demo")
    p.output(str(OUT / "holiday-hours.pdf"))
    e["holiday-hours.pdf"] = {"kind": "other", "status": "not_invoice"}
    (OUT / "expected.json").write_text(json.dumps(e, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
