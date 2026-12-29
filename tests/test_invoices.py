import csv
import io
import json
from datetime import date
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.desk import Desk
from app.main import ROOT, create_app
from app.reader import CannotOpen, CannotRead, Document, GroqReader, clean, open_document

SETTINGS = json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
EXPECTED = json.loads((ROOT / "samples" / "expected.json").read_text(encoding="utf-8"))
READINGS = json.loads((ROOT / "samples" / "readings.json").read_text(encoding="utf-8"))
SAMPLE = lambda name: (ROOT / "samples" / name).read_bytes()  # noqa: E731
GOOD = {"kind": "invoice", "supplier": "Fernhill Dairy", "number": "FD-1", "date": "2026-12-01", "due": "2026-12-31", "currency": "USD", "bank_account": "4410 2288 17",
        "subtotal": "100.00", "tax": "8.00", "other": None, "total": "108.00", "lines": [{"description": "Milk", "quantity": "1", "unit_price": "100.00", "amount": "100.00"}]}


@pytest.fixture
def desk():
    return Desk(SETTINGS, today=lambda: date(2026, 12, 29))


def add(desk, name="a.pdf", text="", **changes):
    return desk.add(name, uuid4().bytes, Document([b"x"], text), {**GOOD, **changes}, "test")


def says(doc):
    return " ".join(p["text"] for p in doc["problems"])


def test_every_sample_goes_to_the_right_place(desk):
    for name, want in EXPECTED.items():
        data = SAMPLE(name)
        doc = desk.add(name, data, open_document(data), READINGS[name]["fields"], "saved")
        assert doc["status"] == want["status"], (name, says(doc))
    assert [r["number"] for r in desk.rows()] == ["FD-2207", "R-58213", "2026-0914"]
    assert desk.rows()[1]["supplier"] == "Copperline Hardware"  # printed in capitals on the receipt


def test_good_invoice_is_added(desk):
    assert add(desk)["status"] == "added" and desk.rows()[0]["approved_by"] == "Checks passed"


@pytest.mark.parametrize("changes, words", [
    ({"total": "118.00"}, "total should be 108.00"), ({"subtotal": "90.00", "total": "98.00"}, "items add up to 100.00"),
    ({"bank_account": "9999 9999 99"}, "bank account is different"), ({"supplier": "Nobody Knows"}, "new supplier"),
    ({"total": None}, "total is missing"), ({"number": None}, "invoice number is missing"), ({"date": "2027-06-01", "due": None}, "in the future"),
    ({"due": "2026-11-01"}, "due before"), ({"kind": "credit_note"}, "credit note"),
    ({"subtotal": "2000.00", "tax": None, "total": "2000.00", "lines": []}, "over 1,500"),
])
def test_doubtful_invoices_wait_for_a_person(desk, changes, words):
    doc = add(desk, **changes)
    assert doc["status"] == "check" and words in says(doc) and desk.rows() == []


@pytest.mark.parametrize("changes", [{"subtotal": "108.00", "lines": []}, {"subtotal": "110.00", "other": "-10.00", "lines": []}, {"kind": "receipt", "number": None}])
def test_tax_included_discounts_and_receipts_without_number_pass(desk, changes):
    assert add(desk, **changes)["status"] == "added"


def test_duplicates_are_caught_however_the_name_and_number_are_written(desk):
    add(desk)
    doc = add(desk, "b.pdf", supplier="FERNHILL DAIRY LTD.", number="fd 1")
    assert doc["status"] == "duplicate"
    with pytest.raises(ValueError):
        desk.approve(doc["id"])
    assert "may be a duplicate" in says(add(desk, "c.pdf", number="FD-2"))
    assert add(desk, "d.pdf", supplier="Copperline Hardware", bank_account=None)["status"] == "added"


def test_a_rejected_copy_does_not_block_the_right_one(desk):
    desk.reject(add(desk, total="999.00")["id"])
    assert add(desk)["status"] == "added"


def test_details_the_ai_made_up_are_caught(desk):
    text = "Fernhill Dairy invoice FD-1 account 4410 2288 17 total 108,00"
    assert add(desk, text=text)["status"] == "added"
    other = Desk(SETTINGS, today=desk.today)
    doc = add(other, text="Fernhill Dairy invoice")
    assert all(w in says(doc) for w in ("total is not printed", "number is not printed", "bank account is not printed"))


def test_corrections_are_checked_again_and_need_approval(desk):
    doc = add(desk, total="118.00")
    desk.save(doc["id"], {"total": "108.00"})
    assert doc["problems"] == [] and desk.rows() == []
    desk.approve(doc["id"])
    assert desk.rows()[0]["approved_by"] == "Person"
    with pytest.raises(ValueError):
        desk.save(doc["id"], {"total": "1.00"})


def test_each_problem_points_to_its_box(desk):
    assert [p["field"] for p in add(desk, total="118.00", bank_account="9999", due=None)["problems"]] == ["total", "bank_account"]
    assert [p["field"] for p in add(desk, number=None)["problems"]][0] == "number"


def test_missing_details_cannot_be_approved(desk):
    with pytest.raises(ValueError, match="missing"):
        desk.approve(add(desk, total=None)["id"])


def test_spreadsheet_cannot_run_a_formula_and_credit_is_negative(desk):
    desk.approve(add(desk, supplier='=HYPERLINK("http://x")')["id"])
    desk.approve(add(desk, kind="credit_note", number="C-1")["id"])
    rows = list(csv.reader(io.StringIO(desk.csv().lstrip("\ufeff"))))
    assert rows[1][0].startswith("'=") and rows[2][9] == "-108.00"


def test_files_that_cannot_be_opened():
    for data in (b"", b"hello", b"%PDF-1.7 broken", b"GIF89a" + b"0" * 50):
        with pytest.raises(CannotOpen):
            open_document(data)


def test_pdf_has_text_and_photo_does_not():
    assert "FD-2207" in open_document(SAMPLE("fernhill-dairy-2207.pdf")).text
    photo = open_document(SAMPLE("photo-of-receipt.jpg"))
    assert photo.text == "" and Image.open(io.BytesIO(photo.pages[0])).format == "JPEG"


def raw(**changes):
    return {**GOOD, "subtotal": 100, "tax": 8, "total": 108, "charges": None, "discount": None, "lines": [], **changes}


def groq(handler):
    return GroqReader("test", http=httpx.Client(transport=httpx.MockTransport(handler)))


def answer(content):
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})


def test_text_and_photos_use_the_right_model():
    sent = []
    reader = groq(lambda r: sent.append(json.loads(r.content)) or answer(json.dumps(raw())))
    assert reader.read(Document([b"x"], "text"))[0]["total"] == "108.00"
    reader.read(Document([b"x"], ""))
    assert sent[0]["model"] != sent[1]["model"] and sent[1]["messages"][1]["content"][1]["type"] == "image_url"


@pytest.mark.parametrize("response", [httpx.Response(429), httpx.Response(200, text="oops"), answer("{}"), answer("[]"), answer(json.dumps(raw(kind="hack"))),
                                      answer(json.dumps(raw()).replace("108", "1e99"))])
def test_unusable_ai_answers(response):
    with pytest.raises(CannotRead):
        groq(lambda _: response).read(Document([b"x"], "text"))


def test_impossible_dates_become_empty():
    assert clean(raw(date="2026-02-31"))["date"] is None


@pytest.mark.parametrize("charges, discount, other", [(None, None, None), (12, None, "12.00"), (None, 16, "-16.00"), (12, -16, "-4.00")])
def test_charges_and_discount_become_one_amount(charges, discount, other):
    assert clean(raw(charges=charges, discount=discount))["other"] == other


def web(reader=None):
    client = TestClient(create_app(SETTINGS, reader))
    return client, str(uuid4())


def upload(client, demo, data, name="x.pdf"):
    return client.post(f"/api/upload?demo={demo}&name={name}", content=data)


def test_web_upload_fix_and_approve():
    client, demo = web(groq(lambda _: httpx.Response(429)))
    r = upload(client, demo, SAMPLE("fernhill-dairy-2207.pdf")).json()
    assert r["docs"][0]["status"] == "check" and "Type the details in" in r["docs"][0]["problems"][0]["text"]
    fields = {k: GOOD[k] for k in ("supplier", "number", "date", "currency", "total")}
    decide = lambda **b: client.post("/api/decide", json={"demo": demo, "doc": r["doc"], **b})  # noqa: E731
    assert decide(do="approve", fields={**fields, "total": "lots"}).status_code == 422
    assert decide(do="approve", fields={**fields, "date": "31/12/2026"}).status_code == 422
    assert decide(do="approve").status_code == 409
    assert len(decide(do="approve", fields=fields).json()["rows"]) == 1
    sheet = client.get(f"/api/sheet/{demo}.csv")
    assert "Fernhill Dairy" in sheet.text and "attachment" in sheet.headers["content-disposition"]
    assert client.get(f"/api/page/{demo}/{r['doc']}/0").headers["content-type"] == "image/jpeg"
    assert client.get(f"/api/page/{demo}/{r['doc']}/5").status_code == 404


def test_the_same_file_twice_uses_the_ai_once():
    calls = []
    client, demo = web(groq(lambda _: calls.append(1) or answer(json.dumps(raw()))))
    upload(client, demo, SAMPLE("fernhill-dairy-2207.pdf"))
    r = upload(client, demo, SAMPLE("fernhill-dairy-2207.pdf"), "copy.pdf").json()
    assert len(calls) == 1 and r["docs"][1]["status"] == "duplicate"


def test_web_limits_and_visitors_kept_apart():
    client, demo = web()
    assert upload(client, demo, b"0" * (4 * 1024 * 1024 + 1)).status_code == 413
    assert upload(client, demo, b"not a pdf").status_code == 422
    doc = client.post("/api/sample", json={"demo": demo, "name": "fernhill-dairy-2207.pdf"}).json()["doc"]
    assert client.get(f"/api/page/{uuid4()}/{doc}/0").status_code == 404
    assert client.post("/api/sample", json={"demo": demo, "name": "../settings.json"}).status_code == 404
    codes = [upload(client, demo, b"not a pdf").status_code for _ in range(5)]
    assert codes[-1] == 429
    for path in ("/.env", "/settings.json", "/samples/readings.json", "/%2e%2e/settings.json"):
        assert client.get(path).status_code in (400, 404)
    assert client.post("/api/restart", json={"demo": demo}).json()["docs"] == []


def test_not_an_invoice_can_be_corrected_by_a_person(desk):
    doc = add(desk, kind="other")
    assert doc["status"] == "not_invoice"
    desk.save(doc["id"], {})
    assert doc["fields"]["kind"] == "invoice" and doc["status"] == "check"
