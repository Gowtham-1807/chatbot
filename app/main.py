
import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from fastapi import (
    FastAPI, APIRouter, Depends, HTTPException, Request,
    UploadFile, File, BackgroundTasks, Form
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from sqlalchemy import select, func, text
from sqlalchemy.orm import Session

from .config import settings
from .db import Base, engine, get_db, SessionLocal
from .models import Document, Chunk, AdminUser, SyncRun, ChatLog
from .security import (
    hash_password, verify_password, make_token, current_admin,
    require_admin, client_ip, chat_limiter, login_limiter
)
from .ingest import ingest_bytes
from .versioning import apply_approval
from . import llm, retrieval, chat as chatmod
from .sync import run_sync


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)
log = logging.getLogger("centac")

settings.validate()
ROOT = os.path.dirname(os.path.dirname(__file__))


def bootstrap(create_admin: bool = True):
    Base.metadata.create_all(engine)

    with SessionLocal() as db:
        if (
            create_admin
            and settings.admin_email
            and settings.admin_password
            and not db.scalar(select(AdminUser))
        ):
            if len(settings.admin_password) < 12:
                raise RuntimeError(
                    "ADMIN_PASSWORD must be at least 12 characters"
                )

            db.add(
                AdminUser(
                    email=settings.admin_email.lower(),
                    password_hash=hash_password(settings.admin_password),
                    role="admin"
                )
            )
            db.commit()
            log.info("Initial admin created")


public = APIRouter()
admin = APIRouter()


async def security_headers(request: Request, call_next):
    resp = await call_next(request)

    resp.headers["X-Content-Type-Options"] = "nosniff"
    resp.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    if request.url.path.startswith("/admin") or request.url.path == "/":
        if getattr(request.app, "mode", "") == "admin":
            resp.headers["X-Frame-Options"] = "DENY"
            resp.headers["Content-Security-Policy"] = (
                "default-src 'self'; "
                "style-src 'self' 'unsafe-inline'; "
                "script-src 'self' 'unsafe-inline'; "
                "frame-ancestors 'none'"
            )

    if settings.env == "production":
        resp.headers["Strict-Transport-Security"] = (
            "max-age=31536000; includeSubDomains"
        )

    return resp


# ---------------- PUBLIC ----------------

class ChatIn(BaseModel):
    question: str = Field(min_length=2, max_length=500)
    history: list[dict] = Field(default_factory=list, max_length=10)


@public.get("/api/health")
def health(db: Session = Depends(get_db)):
    db.execute(text("select 1"))

    last = db.scalar(
        select(SyncRun).order_by(SyncRun.id.desc())
    )

    return {
        "status": "ok",
        "llm": (llm.resolve() or {}).get("provider", "off"),
        "documents": db.scalar(select(func.count(Document.id))),
        "last_sync": (
            last.finished.isoformat()
            if last and last.finished else None
        ),
        "last_sync_status": last.status if last else None
    }


@public.post("/api/chat")
def chat(
    body: ChatIn,
    request: Request,
    db: Session = Depends(get_db)
):
    if not chat_limiter.check(client_ip(request)):
        raise HTTPException(
            429,
            "Too many questions. Please wait a minute and try again."
        )

    return chatmod.answer(db, body.question, body.history)


class FeedbackIn(BaseModel):
    chat_id: int
    rating: int = Field(ge=-1, le=1)


@public.post("/api/feedback")
def feedback(
    body: FeedbackIn,
    request: Request,
    db: Session = Depends(get_db)
):
    if not chat_limiter.check("fb" + client_ip(request)):
        raise HTTPException(429, "Too many requests")

    row = db.get(ChatLog, body.chat_id)

    if not row:
        raise HTTPException(404, "Not found")

    row.feedback = body.rating
    db.commit()

    return {"ok": True}


@public.get("/api/suggestions")
def suggestions():
    return [
        "What is the last date to apply?",
        "What are the eligibility requirements?",
        "When will counselling begin?",
        "Where can I find the latest merit list?",
        "What documents are required?",
        "What changed in the revised notification?"
    ]


@public.get("/api/documents/{doc_id}/file")
def public_file(doc_id: int, db: Session = Depends(get_db)):
    """Only crawler-sourced public documents are downloadable."""

    d = db.get(Document, doc_id)

    if (
        not d
        or d.origin != "crawler"
        or not os.path.exists(d.stored_path)
    ):
        raise HTTPException(404, "Not found")

    return FileResponse(d.stored_path, filename=d.filename)


# ---------------- ADMIN ----------------

class LoginIn(BaseModel):
    email: str
    password: str


@admin.post("/api/admin/login")
def login(
    body: LoginIn,
    request: Request,
    db: Session = Depends(get_db)
):
    if not login_limiter.check(client_ip(request)):
        raise HTTPException(
            429,
            "Too many attempts. Try again later."
        )

    u = db.scalar(
        select(AdminUser).where(
            AdminUser.email == body.email.lower().strip()
        )
    )

    now = datetime.now(timezone.utc)

    if (
        u
        and u.locked_until
        and u.locked_until.replace(tzinfo=timezone.utc) > now
    ):
        raise HTTPException(423, "Account temporarily locked")

    if not u or not verify_password(body.password, u.password_hash):
        if u:
            u.failed_logins += 1

            if u.failed_logins >= 5:
                u.locked_until = now + timedelta(minutes=15)
                u.failed_logins = 0

            db.commit()

        raise HTTPException(401, "Invalid email or password")

    u.failed_logins = 0
    db.commit()

    return {
        "token": make_token(u),
        "role": u.role
    }


def _doc(d: Document):
    return {
        "id": d.id,
        "title": d.title,
        "category": d.category,
        "status": d.processing_status,
        "lifecycle": d.lifecycle,
        "url": d.source_url,
        "published_date": d.published_date,
        "pages": d.page_count,
        "ocr_pages": d.ocr_pages,
        "relation": d.relation,
        "related_to_id": d.related_to_id,
        "relation_approved": d.relation_approved,
        "needs_review": d.needs_review,
        "review_reason": d.review_reason,
        "error": d.error,
        "origin": d.origin,
        "first_seen": d.first_seen.isoformat()
    }


@admin.get("/api/admin/documents")
def list_docs(
    needs_review: bool | None = None,
    status: str | None = None,
    _=Depends(current_admin),
    db: Session = Depends(get_db)
):
    q = select(Document).order_by(
        Document.id.desc()
    ).limit(500)

    if needs_review is not None:
        q = q.where(Document.needs_review == needs_review)

    if status:
        q = q.where(Document.processing_status == status)

    return [_doc(d) for d in db.scalars(q)]


CATS = [
    "Admission Notifications",
    "Prospectuses",
    "Eligibility Criteria",
    "Counselling Schedules",
    "Merit Lists",
    "Seat Matrices",
    "Allotment Results",
    "Reservation Rules",
    "Government Orders",
    "Fee Structures",
    "Important Announcements",
    "Other Admission Documents"
]


class DocPatch(BaseModel):
    title: str | None = Field(None, max_length=500)
    category: str | None = None
    published_date: str | None = Field(
        None,
        pattern=r"^\d{4}-\d{2}-\d{2}$"
    )
    lifecycle: str | None = Field(
        None,
        pattern="^(current|superseded|historical)$"
    )
    related_to_id: int | None = None
    relation: str | None = Field(
        None,
        pattern="^(supersedes|amends|corrects|none)$"
    )
    approve_relation: bool = False
    needs_review: bool | None = None


@admin.patch("/api/admin/documents/{doc_id}")
def patch_doc(
    doc_id: int,
    p: DocPatch,
    _=Depends(require_admin),
    db: Session = Depends(get_db)
):
    d = db.get(Document, doc_id)

    if not d:
        raise HTTPException(404, "Not found")

    if p.category is not None:
        if p.category not in CATS:
            raise HTTPException(422, "Unknown category")

        d.category = p.category

    for f in (
        "title",
        "published_date",
        "lifecycle",
        "relation",
        "needs_review"
    ):
        v = getattr(p, f)

        if v is not None:
            setattr(d, f, v)

    if p.related_to_id is not None:
        if (
            p.related_to_id == d.id
            or not db.get(Document, p.related_to_id)
        ):
            raise HTTPException(422, "Bad related document")

        d.related_to_id = p.related_to_id

    if p.approve_relation:
        try:
            apply_approval(db, d)

        except ValueError as e:
            db.rollback()

            raise HTTPException(
                status_code=422,
                detail=str(e)
            )

    try:
        db.commit()
        retrieval.bump(db)

    except Exception:
        db.rollback()
        raise

    return _doc(d)


@admin.post("/api/admin/documents/{doc_id}/reprocess")
def reprocess(
    doc_id: int,
    _=Depends(require_admin),
    db: Session = Depends(get_db)
):
    d = db.get(Document, doc_id)

    if not d or not os.path.exists(d.stored_path):
        raise HTTPException(404, "Not found")

    with open(d.stored_path, "rb") as f:
        data = f.read()

    filename = d.filename
    source_url = d.source_url
    origin = d.origin
    title = d.title

    db.query(Chunk).filter(
        Chunk.document_id == d.id
    ).delete()

    db.delete(d)
    db.commit()

    nd, outcome = ingest_bytes(
        db,
        data,
        filename,
        source_url,
        origin,
        title
    )

    retrieval.bump(db)

    return _doc(nd)


@admin.post("/api/admin/upload")
async def upload(
    file: UploadFile = File(...),
    title: str = Form(""),
    _=Depends(require_admin),
    db: Session = Depends(get_db)
):
    data = await file.read(
        settings.max_upload_mb * 1024 * 1024 + 1
    )

    try:
        d, outcome = ingest_bytes(
            db,
            data,
            file.filename or "upload",
            "",
            "upload",
            title[:300]
        )

    except ValueError as e:
        raise HTTPException(422, str(e))

    retrieval.bump(db)

    return {
        "outcome": outcome,
        "document": _doc(d)
    }


@admin.post("/api/admin/sync")
def trigger_sync(
    bg: BackgroundTasks,
    _=Depends(require_admin)
):
    bg.add_task(run_sync)
    return {"started": True}


@admin.get("/api/admin/sync-runs")
def sync_runs(
    _=Depends(current_admin),
    db: Session = Depends(get_db)
):
    return [
        {
            "id": r.id,
            "started": r.started.isoformat(),
            "finished": (
                r.finished.isoformat() if r.finished else None
            ),
            "status": r.status,
            "pages": r.pages_visited,
            "found": r.found,
            "new": r.new,
            "updated": r.updated,
            "failed": r.failed,
            "log": r.log[:2000]
        }
        for r in db.scalars(
            select(SyncRun).order_by(
                SyncRun.id.desc()
            ).limit(30)
        )
    ]


@admin.get("/api/admin/chats")
def chats(
    low_confidence: bool = False,
    unanswered: bool = False,
    _=Depends(current_admin),
    db: Session = Depends(get_db)
):
    q = select(ChatLog).order_by(
        ChatLog.id.desc()
    ).limit(200)

    if unanswered:
        q = q.where(ChatLog.answered == False)  # noqa

    if low_confidence:
        q = q.where(ChatLog.confidence < 0.5)

    return [
        {
            "id": c.id,
            "created": c.created.isoformat(),
            "question": c.question,
            "answer": c.answer[:600],
            "confidence": c.confidence,
            "answered": c.answered,
            "feedback": c.feedback,
            "correction": c.correction,
            "sources": c.sources
        }
        for c in db.scalars(q)
    ]


class CorrIn(BaseModel):
    correction: str = Field(max_length=2000)


@admin.post("/api/admin/chats/{cid}/correction")
def correction(
    cid: int,
    b: CorrIn,
    _=Depends(current_admin),
    db: Session = Depends(get_db)
):
    c = db.get(ChatLog, cid)

    if not c:
        raise HTTPException(404, "Not found")

    c.correction = b.correction
    db.commit()

    return {"ok": True}


@admin.get("/api/admin/analytics")
def analytics(
    _=Depends(current_admin),
    db: Session = Depends(get_db)
):
    cnt = lambda q: db.scalar(q) or 0

    top = db.execute(
        select(
            ChatLog.question,
            func.count(ChatLog.id).label("n")
        )
        .group_by(ChatLog.question)
        .order_by(func.count(ChatLog.id).desc())
        .limit(10)
    ).all()

    return {
        "documents": cnt(select(func.count(Document.id))),
        "processed": cnt(
            select(func.count(Document.id)).where(
                Document.processing_status == "processed"
            )
        ),
        "pending_review": cnt(
            select(func.count(Document.id)).where(
                Document.needs_review == True
            )
        ),  # noqa
        "failed": cnt(
            select(func.count(Document.id)).where(
                Document.processing_status == "failed"
            )
        ),
        "ocr_pages": cnt(select(func.sum(Document.ocr_pages))),
        "questions": cnt(select(func.count(ChatLog.id))),
        "unanswered": cnt(
            select(func.count(ChatLog.id)).where(
                ChatLog.answered == False
            )
        ),  # noqa
        "avg_latency_ms": int(
            cnt(select(func.avg(ChatLog.latency_ms)))
        ),
        "thumbs_down": cnt(
            select(func.count(ChatLog.id)).where(
                ChatLog.feedback == -1
            )
        ),
        "top_questions": [
            {"q": q, "n": n}
            for q, n in top
        ]
    }


# ---------------- STATIC PAGES ----------------

@public.get("/", include_in_schema=False)
@public.get("/ask", include_in_schema=False)
def student_page():
    return FileResponse(
        os.path.join(ROOT, "student", "index.html")
    )


@admin.get("/", include_in_schema=False)
@admin.get("/admin", include_in_schema=False)
def admin_page():
    return FileResponse(
        os.path.join(ROOT, "admin", "index.html")
    )


def build(mode: str) -> FastAPI:
    """mode: student | admin | all."""

    @asynccontextmanager
    async def lifespan(app):
        bootstrap(create_admin=mode in ("admin", "all"))
        yield

    dev = settings.env != "production"

    app = FastAPI(
        title=f"CENTAC AI ({mode})",
        version="1.1.0",
        lifespan=lifespan,
        docs_url="/api/docs" if dev else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if dev else None
    )

    app.mode = mode

    origins = (
        settings.allowed_origins
        if mode in ("student", "all")
        else []
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["GET", "POST", "PATCH"],
        allow_headers=["Content-Type", "Authorization"],
        max_age=600
    )

    app.middleware("http")(security_headers)

    if mode in ("student", "all"):
        app.include_router(public)

        app.mount(
            "/widget",
            StaticFiles(directory=os.path.join(ROOT, "widget")),
            name="widget"
        )

    if mode == "admin":
        # Admin app: health + staff routes + admin page.
        # No chat or public file download.
        for r in list(public.routes):
            if r.path == "/api/health":
                app.router.routes.append(r)

    if mode in ("admin", "all"):
        app.include_router(admin)

    return app


app = build("all")
