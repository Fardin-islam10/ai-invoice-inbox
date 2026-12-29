"""The checks: what goes straight into the sheet, and what waits for a person."""
import csv
import hashlib
import io
import re
from datetime import date, timedelta
from decimal import Decimal
from threading import RLock
from uuid import uuid4

from .reader import AMOUNTS, TEXTS, Document

NAMES = {"supplier": "supplier", "number": "invoice number", "date": "date", "currency": "currency", "total": "total"}
EMPTY = {"kind": "invoice", **{k: None for k in TEXTS + AMOUNTS}, "lines": []}
COLUMNS = [("Supplier", "supplier"), ("Number", "number"), ("Type", "kind"), ("Date", "date"), ("Due", "due"), ("Currency", "currency"),
           ("Subtotal", "subtotal"), ("Tax", "tax"), ("Other charges", "other"), ("Total", "total")]


def squash(text: str | None) -> str:
    return re.sub(r"[\W_]", "", text or "").lower()


def company(text: str | None) -> str:
    """'FERNHILL DAIRY LTD' and 'Fernhill Dairy' are the same supplier."""
    return squash(re.sub(r"\b(ltd|limited|llc|inc|gmbh|co|corp|plc)\b\.?", "", (text or "").lower()))


def printed_amounts(text: str) -> set[str]:
    """Every number in the text as digits only, so 1.144,37 and 1,144.37 both become 114437."""
    return {re.sub(r"\D", "", n) for n in re.findall(r"\d(?:[\d.,'\u00a0]*\d)?", text)}


class Desk:
    def __init__(self, settings: dict, today=date.today):
        self.settings, self.today = settings, today
        self.docs: list[dict] = []
        self.lock = RLock()

    # ---------- adding documents ----------

    def seen(self, data: bytes) -> dict | None:
        key = hashlib.sha256(data).hexdigest()
        return next((d for d in self.docs if d["hash"] == key and d["status"] != "rejected"), None)

    def add(self, name: str, data: bytes, document: Document, fields: dict | None, read_by: str) -> dict:
        with self.lock:
            same = self.seen(data)
            doc = {"id": str(uuid4()), "name": name, "hash": hashlib.sha256(data).hexdigest(), "pages": document.pages, "text": document.text,
                   "fields": dict(same["fields"] if same else fields or EMPTY), "read_by": "same file" if same else read_by, "by_person": False}
            doc["problems"] = [self._block(f"This is the same file as {same['name']}.", "duplicate")] if same else self.check(doc)
            if not same and fields is None:
                doc["problems"].insert(0, self._warn("The AI could not read this file. Type the details in yourself."))
            doc["status"] = self._status(doc)
            self.docs.append(doc)
            return doc

    @staticmethod
    def _block(text, code="missing", field=None):
        return {"text": text, "code": code, "blocks": True, "field": field}

    @staticmethod
    def _warn(text, code="check", field=None):
        return {"text": text, "code": code, "blocks": False, "field": field}

    @staticmethod
    def _status(doc: dict) -> str:
        if doc["fields"]["kind"] == "other":
            return "not_invoice"
        if any(p["code"] == "duplicate" for p in doc["problems"]):
            return "duplicate"
        return "check" if doc["problems"] else "added"

    # ---------- checks ----------

    def check(self, doc: dict) -> list[dict]:
        f = doc["fields"]
        if f["kind"] == "other":
            return []
        found = []
        needed = [k for k in NAMES if not f[k] and not (k == "number" and f["kind"] == "receipt")]
        found += [self._block(f"The {NAMES[k]} is missing.", field=k) for k in needed]
        found += self._duplicates(doc)
        found += self._sums(f)
        if doc["text"] and not doc["by_person"]:
            found += self._not_printed(f, doc["text"])
        found += self._supplier(f)
        if f["kind"] == "credit_note":
            found.append(self._warn("This is a credit note, so the supplier owes you this money."))
        if f["date"] and date.fromisoformat(f["date"]) > self.today() + timedelta(days=1):
            found.append(self._warn("The date is in the future.", field="date"))
        if f["date"] and f["due"] and f["due"] < f["date"]:
            found.append(self._warn("It is due before it was sent.", field="due"))
        limit = self.settings["approval_limit"]
        if f["total"] and Decimal(f["total"]) > limit:
            found.append(self._warn(f"The total is over {limit:,}, so a person must approve it.", field="total"))
        return found

    def _duplicates(self, doc: dict) -> list[dict]:
        f = doc["fields"]
        for other in self.docs:
            o = other["fields"]
            if other is doc or other["status"] not in ("added", "check") or company(o["supplier"]) != company(f["supplier"]) or not company(f["supplier"]):
                continue
            if f["number"] and squash(f["number"]) == squash(o["number"]) and f["kind"] == o["kind"]:
                return [self._block(f"{o['supplier']} {o['number']} is already here, from {other['name']}.", "duplicate", "number")]
            if f["total"] and (f["total"], f["date"], f["currency"]) == (o["total"], o["date"], o["currency"]):
                return [self._warn(f"Same supplier, date and total as {other['name']}. It may be a duplicate.", field="total")]
        return []

    def _sums(self, f: dict) -> list[dict]:
        found = []
        n = {k: Decimal(f[k]) if f[k] is not None else None for k in AMOUNTS}
        parts = [x["amount"] for x in f["lines"]]
        if parts and all(p is not None for p in parts):
            lines = sum(map(Decimal, parts))
            targets = [t for t in (n["subtotal"], n["total"]) if t is not None]
            if targets and all(abs(lines - t) > Decimal("0.02") for t in targets):
                found.append(self._warn(f"The items add up to {lines:,.2f}, but the document says {targets[0]:,.2f}.", field="subtotal" if n["subtotal"] is not None else "total"))
        if n["subtotal"] is not None and n["total"] is not None:
            should = n["subtotal"] + (n["tax"] or 0) + (n["other"] or 0)
            tax_included = n["subtotal"] + (n["other"] or 0)
            if min(abs(should - n["total"]), abs(tax_included - n["total"])) > Decimal("0.02"):
                found.append(self._warn(f"The total should be {should:,.2f}, but the document says {n['total']:,.2f}.", field="total"))
        return found

    def _not_printed(self, f: dict, text: str) -> list[dict]:
        """Catches anything the AI made up. Photos have no text to compare with, so the sums are their check."""
        found, numbers = [], printed_amounts(text)
        if f["total"]:
            digits = f["total"].replace(".", "").replace("-", "").lstrip("0")
            if not {digits, digits.removesuffix("00")} & {x.lstrip("0") for x in numbers}:
                found.append(self._warn("This total is not printed in the document.", field="total"))
        for k, label in (("number", "number"), ("bank_account", "bank account")):
            if f[k] and squash(f[k]) not in squash(text):
                found.append(self._warn(f"This {label} is not printed in the document.", field=k))
        return found

    def _known(self, f: dict) -> dict | None:
        return next((s for s in self.settings["suppliers"] if company(s["name"]) == company(f["supplier"])), None)

    def _supplier(self, f: dict) -> list[dict]:
        if not f["supplier"]:
            return []
        known = self._known(f)
        if not known:
            return [self._warn(f"{f['supplier']} is a new supplier.", field="supplier")]
        if f["bank_account"] and known["bank_account"] and squash(f["bank_account"]) != squash(known["bank_account"]):
            return [self._warn(f"The bank account is different from the one on file ({known['bank_account']}). "
                               "Call the supplier on a number you already have before paying.", "bank", "bank_account")]
        return []

    # ---------- decisions by a person ----------

    def get(self, doc_id: str) -> dict:
        doc = next((d for d in self.docs if d["id"] == doc_id), None)
        if not doc:
            raise KeyError(doc_id)
        return doc

    def save(self, doc_id: str, fields: dict) -> dict:
        """Keep a person's corrections and run the checks again. It still needs their approval."""
        with self.lock:
            doc = self.get(doc_id)
            if doc["status"] in ("added", "rejected"):
                raise ValueError("This document is already finished.")
            doc["fields"] = {**doc["fields"], **fields}
            if doc["fields"]["kind"] == "other":  # a person says it is an invoice after all
                doc["fields"]["kind"] = "invoice"
            doc["by_person"] = True
            doc["problems"] = self.check(doc)
            doc["status"] = "duplicate" if any(p["code"] == "duplicate" for p in doc["problems"]) else "check"
            return doc

    def approve(self, doc_id: str) -> dict:
        with self.lock:
            doc = self.get(doc_id)
            if doc["status"] == "added":
                return doc
            if doc["status"] != "check":
                raise ValueError("This document cannot be approved.")
            doc["problems"] = self.check(doc)
            if stop := next((p for p in doc["problems"] if p["blocks"]), None):
                doc["status"] = self._status(doc)
                raise ValueError(stop["text"])
            doc["status"], doc["by_person"] = "added", True
            return doc

    def reject(self, doc_id: str) -> dict:
        with self.lock:
            doc = self.get(doc_id)
            doc["status"] = "rejected"
            return doc

    # ---------- the sheet ----------

    def rows(self) -> list[dict]:
        out = []
        for d in self.docs:
            if d["status"] == "added":
                f = dict(d["fields"])
                if f["kind"] == "credit_note":  # reduces what is owed
                    f.update({k: f"{-abs(Decimal(f[k])):.2f}" for k in AMOUNTS if f[k] is not None})
                f["kind"] = f["kind"].replace("_", " ")
                f["supplier"] = (self._known(f) or {"name": f["supplier"]})["name"]  # one spelling per supplier
                out.append({"id": d["id"], "file": d["name"], "approved_by": "Person" if d["by_person"] else "Checks passed",
                            **{k: f[k] or "" for _, k in COLUMNS}})
        return out

    def csv(self) -> str:
        def safe(value, key):  # stops a spreadsheet from running text that looks like a formula
            return "'" + value if key not in AMOUNTS and value[:1] in ("=", "+", "-", "@", "\t") else value
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow([c for c, _ in COLUMNS] + ["Approved by", "File"])
        for r in self.rows():
            writer.writerow([safe(r[k], k) for _, k in COLUMNS] + [r["approved_by"], safe(r["file"], "file")])
        return "\ufeff" + out.getvalue()  # the mark at the start makes Excel show accents correctly

    def view(self) -> dict:
        with self.lock:
            hidden = ("hash", "pages", "text")
            return {"docs": [{**{k: v for k, v in d.items() if k not in hidden}, "pages": len(d["pages"])} for d in self.docs], "rows": self.rows()}
