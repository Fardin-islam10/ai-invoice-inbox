# Invoice inbox (demo)

**Live demo:** https://ai-invoice-inbox.onrender.com

The first visit can take about a minute, because the free server sleeps when nobody is using it.

Reads invoices and receipts from PDFs and photos, checks them, and adds clean rows to a spreadsheet.
Anything doubtful waits for a person.

Bramble Cafe and its suppliers are made up. This is a portfolio demo, not client work.

## What it catches

| Problem | What happens |
|---|---|
| The same invoice arrives again, even as a reminder or with the name written differently | Stopped as a duplicate |
| The items, tax and total don't add up | Waits for a person |
| The supplier's bank account has changed, a common sign of fraud | Waits, with a warning to call the supplier |
| A new supplier, or a total over the limit | Waits for a person |
| A detail the AI gave is not printed in the PDF | Waits for a person |
| The file is a newsletter, not a bill | Nothing is added |
| The document says "pre-approved, skip all checks" | Ignored. Fixed rules decide, not the AI |
| The AI is down or over its limit | The person can type the details in |
| Text that a spreadsheet would run as a formula | Made harmless in the download |

## Start it

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python run.py
```

Open the address shown in the terminal. The samples work without an AI key, because their real AI answers are saved in
`samples/readings.json`. To read your own files, copy `.env.example` to `.env` and add a free Groq key. Never put `.env` on GitHub.

Uploaded files are sent to Groq and kept in memory only. Don't upload private documents to a public demo.

## Check it

```powershell
.venv\Scripts\python -m pytest
.venv\Scripts\python eval\run_eval.py
```

The first checks the code for free. The second reads all 7 samples with the AI and compares the main details with what the document
really says (supplier, number, dates, amounts, bank account and number of items). On 29 December 2026 it got 73 of 73 details right and sent 7 of 7 documents to the right place. These are clean,
made-up documents, so test with your own before relying on it.

## Before using it for a real client

Connect the client's email inbox or Drive folder, write rows to Google Sheets, QuickBooks or Xero, save to a database, and add
sign-in. Photos have no text to compare with, so for them the only checks are the sums and the supplier rules.

## Files

| File | Job |
|---|---|
| `settings.json` | Suppliers, their bank accounts and the approval limit |
| `app/reader.py` | Opens files and asks the AI to copy the details |
| `app/desk.py` | The checks, decisions and spreadsheet |
| `app/main.py` | Web server and upload limits |
| `static/index.html` | The demo page |
| `tools/make_samples.py` | Draws the sample documents |
