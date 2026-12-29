"""Reads every sample with the AI and compares each field with what the document really says.

    python eval/run_eval.py          7 AI calls, about a minute on the free plan
    python eval/run_eval.py save     also keeps the answers as samples/readings.json, which the demo page shows
"""
import json
import sys
import time
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv  # noqa: E402

from app.desk import Desk, company, squash  # noqa: E402
from app.reader import CannotRead, open_document, reader_from_settings  # noqa: E402


def same(key, got, want):
    if key == "lines":
        return len(got) == want
    if key == "supplier":
        return company(got) == company(want)
    if key in ("number", "bank_account"):
        return squash(got) == squash(want)
    if key in ("tax", "other"):
        return (got or "0.00") == (want or "0.00")
    return got == want


def main() -> int:
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent / "support-chatbot" / ".env")
    reader = reader_from_settings()
    if not reader:
        print("Set GROQ_API_KEY first.")
        return 1
    expected = json.loads((ROOT / "samples" / "expected.json").read_text(encoding="utf-8"))
    desk = Desk(json.loads((ROOT / "settings.json").read_text(encoding="utf-8")), today=lambda: date(2026, 12, 29))
    readings, right, total, routed = {}, 0, 0, 0
    for name, want in expected.items():
        data = (ROOT / "samples" / name).read_bytes()
        document = open_document(data)
        started = time.monotonic()
        try:
            fields, model = reader.read(document)
        except CannotRead as error:
            print(f"FAIL  {name}: {error}")
            total += len(want) - 1
            continue
        readings[name] = {"model": model, "fields": fields}
        status = desk.add(name, data, document, fields, model)["status"]
        wrong = {k: (fields[k] if k != "lines" else len(fields[k]), v) for k, v in want.items() if k != "status" and not same(k, fields[k], v)}
        right += len(want) - 1 - len(wrong)
        total += len(want) - 1
        routed += status == want["status"]
        print(f"{'FAIL' if wrong or status != want['status'] else 'PASS'}  {name}  [{model}, {time.monotonic() - started:.1f}s]  {status}"
              + "".join(f"\n      {k}: read {a!r}, really {b!r}" for k, (a, b) in wrong.items()), flush=True)
        time.sleep(6.5)
    print(f"\n{right} of {total} details correct. {routed} of {len(expected)} documents sent to the right place.")
    if "save" in sys.argv and len(readings) == len(expected):
        (ROOT / "samples" / "readings.json").write_text(json.dumps(readings, indent=1, ensure_ascii=False), encoding="utf-8")
        print("Saved to samples/readings.json")
    return 0 if right == total and routed == len(expected) else 1


if __name__ == "__main__":
    raise SystemExit(main())
