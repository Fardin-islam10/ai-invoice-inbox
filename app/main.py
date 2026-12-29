"""Web server for the demo page. Every visitor gets a private desk, kept in memory only."""
import json
import logging
import time
from collections import OrderedDict, defaultdict, deque
from decimal import Decimal, InvalidOperation
from pathlib import Path
from threading import Lock
from typing import Literal
from uuid import UUID

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, field_validator

from .desk import Desk
from .reader import CannotOpen, CannotRead, amount, iso, open_document, reader_from_settings

ROOT = Path(__file__).resolve().parent.parent
MAX_BYTES = 4 * 1024 * 1024
MAX_DESKS, MAX_DOCS = 60, 20
log = logging.getLogger("invoices")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
FROM_AI = object()


class Demo(BaseModel):
    demo: UUID


class Sample(Demo):
    name: str = Field(max_length=80)


class Fields(BaseModel):
    supplier: str | None = Field(default=None, max_length=120)
    number: str | None = Field(default=None, max_length=60)
    date: str | None = None
    due: str | None = None
    currency: str | None = Field(default=None, pattern=r"^([A-Za-z]{3})?$")
    bank_account: str | None = Field(default=None, max_length=60)
    subtotal: str | None = None
    tax: str | None = None
    other: str | None = None
    total: str | None = None

    @field_validator("date", "due")
    @classmethod
    def real_date(cls, v):
        if v and not iso(v):
            raise ValueError("Use a real date.")
        return iso(v)

    @field_validator("subtotal", "tax", "other", "total")
    @classmethod
    def real_amount(cls, v):
        if not (v or "").strip():
            return None
        try:
            return amount(Decimal(v.strip()))
        except InvalidOperation as error:
            raise ValueError("Use a number such as 12.50.") from error

    @field_validator("supplier", "number", "currency", "bank_account")
    @classmethod
    def tidy(cls, v, info):
        v = " ".join((v or "").split()) or None
        return v.upper() if v and info.field_name == "currency" else v


class Decision(Demo):
    doc: UUID
    do: Literal["save", "approve", "reject"]
    fields: Fields | None = None


def create_app(settings: dict | None = None, reader=FROM_AI) -> FastAPI:
    load_dotenv(ROOT / ".env")
    load_dotenv(ROOT.parent / "support-chatbot" / ".env")  # shares the free AI key with the first demo, if it is there
    settings = settings or json.loads((ROOT / "settings.json").read_text(encoding="utf-8"))
    reader = reader_from_settings() if reader is FROM_AI else reader
    saved = json.loads((ROOT / "samples" / "readings.json").read_text(encoding="utf-8"))
    samples = {name: (ROOT / "samples" / name).read_bytes() for name in saved}
    log.info("Uploads are read by: %s", "Groq" if reader else "nobody, because there is no AI key")
    desks: OrderedDict[str, Desk] = OrderedDict()
    uploads: dict[str, deque] = defaultdict(deque)
    lock = Lock()
    app = FastAPI(title="Invoice inbox demo", docs_url=None, redoc_url=None, openapi_url=None)

    def get(demo: UUID) -> Desk:
        with lock:
            key = str(demo)
            if key not in desks:
                desks[key] = Desk(settings)
                if len(desks) > MAX_DESKS:
                    desks.popitem(last=False)
            desks.move_to_end(key)
            return desks[key]

    def room(desk: Desk) -> None:
        if len(desk.docs) >= MAX_DOCS:
            raise HTTPException(409, "This desk is full. Start over to add more files.")

    def limit(request: Request) -> None:
        """5 uploads per visitor in 10 minutes, to protect the AI limit."""
        with lock:
            now, times = time.monotonic(), uploads[request.client.host if request.client else ""]
            while times and times[0] < now - 600:
                times.popleft()
            if len(times) >= 5:
                raise HTTPException(429, "You can upload 5 files in 10 minutes. Please wait a little.")
            times.append(now)

    @app.get("/api/samples")
    def list_samples():
        return {"company": settings["company"], "samples": list(saved), "ai": reader is not None}

    @app.post("/api/sample")
    def add_sample(body: Sample):
        if body.name not in saved:
            raise HTTPException(404, "There is no sample with that name.")
        desk, data = get(body.demo), samples[body.name]
        room(desk)
        doc = desk.add(body.name, data, open_document(data), saved[body.name]["fields"], saved[body.name]["model"])
        return {"doc": doc["id"], **desk.view()}

    @app.post("/api/upload")
    async def upload(request: Request, demo: UUID, name: str = "file"):
        desk = get(demo)
        room(desk)
        data = b""
        async for chunk in request.stream():
            data += chunk
            if len(data) > MAX_BYTES:
                raise HTTPException(413, "This file is over 4 MB. Try a smaller one.")
        limit(request)

        def work():
            try:
                document = open_document(data)
            except CannotOpen as error:
                raise HTTPException(422, str(error)) from error
            fields, model = None, "nobody"
            if reader and not desk.seen(data):
                try:
                    fields, model = reader.read(document)
                except CannotRead:
                    pass
            return desk.add(" ".join(name.split())[:80] or "file", data, document, fields, model)

        doc = await run_in_threadpool(work)
        return {"doc": doc["id"], **desk.view()}

    @app.get("/api/page/{demo}/{doc}/{number}")
    def page(demo: UUID, doc: UUID, number: int):
        try:
            pages = get(demo).get(str(doc))["pages"]
        except KeyError as error:
            raise HTTPException(404, "Not found.") from error
        if not 0 <= number < len(pages):
            raise HTTPException(404, "Not found.")
        return Response(pages[number], media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})

    @app.post("/api/decide")
    def decide(body: Decision):
        desk = get(body.demo)
        try:
            if body.do == "reject":
                desk.reject(str(body.doc))
            else:
                if body.fields:
                    desk.save(str(body.doc), body.fields.model_dump(exclude_unset=True))
                if body.do == "approve":
                    desk.approve(str(body.doc))
        except KeyError as error:
            raise HTTPException(404, "This demo has restarted. Add the files again.") from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return desk.view()

    @app.post("/api/restart")
    def restart(body: Demo):
        with lock:
            desks.pop(str(body.demo), None)
        return get(body.demo).view()

    @app.get("/api/sheet/{demo}.csv")
    def sheet(demo: UUID):
        return Response(get(demo).csv(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="invoices.csv"'})

    @app.get("/")
    def home():
        return FileResponse(ROOT / "static" / "index.html")

    app.mount("/", StaticFiles(directory=ROOT / "static"))
    return app
