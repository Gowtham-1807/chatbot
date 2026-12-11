
import hashlib
import logging
import os
import re
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .models import Document, Chunk
from .processing import validate_file, extract
from .classify import classify, find_date
from .versioning import propose_relation, identity_conflicts


log = logging.getLogger("centac.ingest")


def _safe_name(name: str) -> str:
    return (
        re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(name))[:120]
        or "file"
    )


PLACEHOLDER_TITLES = {
    "view",
    "view file",
    "download",
    "download file",
    "click here",
    "document",
    "open",
}


def _is_placeholder_title(value: str) -> bool:
    return (value or "").strip().lower() in PLACEHOLDER_TITLES


def _choose_document_title(
    listing_title: str,
    extracted_title: str,
    filename: str
) -> str:
    """Choose a meaningful title instead of generic website link text."""

    if listing_title and not _is_placeholder_title(listing_title):
        return listing_title.strip()

    if extracted_title and not _is_placeholder_title(extracted_title):
        return extracted_title.strip()

    return os.path.splitext(os.path.basename(filename))[0]


def ingest_bytes(
    db: Session,
    data: bytes,
    filename: str,
    url: str = "",
    origin: str = "crawler",
    title: str = ""
):
    """Returns (document, outcome) with outcome in new|updated|unchanged|failed."""

    ext = validate_file(
        filename,
        data,
        settings.max_upload_mb if origin == "upload"
        else settings.max_download_mb
    )

    h = hashlib.sha256(data).hexdigest()

    same = db.scalar(
        select(Document).where(Document.content_hash == h)
    )

    if same:
        same.last_seen = datetime.now(timezone.utc)

        if url and not same.source_url:
            same.source_url = url

        db.commit()
        return same, "unchanged"

    prior = (
        db.scalar(
            select(Document)
            .where(Document.source_url == url)
            .order_by(Document.id.desc())
        )
        if url else None
    )

    os.makedirs(settings.storage_dir, exist_ok=True)

    stored = os.path.join(
        settings.storage_dir,
        f"{h[:16]}_{_safe_name(filename)}"
    )

    with open(stored, "wb") as f:
        f.write(data)

    doc = Document(
        source_url=url,
        filename=filename,
        stored_path=stored,
        file_type=ext,
        content_hash=h,
        origin=origin,
        title=title or filename
    )

    db.add(doc)

    try:
        ex = extract(ext, data, settings.ocr_min_conf)

        doc.title = _choose_document_title(
            title,
            ex.title,
            filename
        )

        doc.page_count = ex.page_count
        doc.ocr_pages = ex.ocr_pages

        doc.category = classify(
            f"{doc.title} {filename}",
            ex.full_text
        )

        # Prefer official listing date, then filename date,
        # then a date extracted from the document itself.
        listing_date = (
            find_date(title)
            if title and not _is_placeholder_title(title)
            else None
        )

        filename_date = find_date(filename)

        doc.published_date = (
            listing_date
            or filename_date
            or find_date(ex.full_text)
        )

        if not ex.pieces:
            doc.processing_status = "needs_review"
            doc.needs_review = True
            doc.review_reason = (
                "No text could be extracted (scanned/unreadable?)"
            )

        elif ex.low_quality_pages:
            doc.processing_status = "needs_review"
            doc.needs_review = True
            doc.review_reason = (
                f"{ex.low_quality_pages} page(s) with low OCR quality"
            )

            doc.chunks = [
                Chunk(
                    page_no=p.page_no,
                    section=p.section,
                    is_table=p.is_table,
                    text=p.text
                )
                for p in ex.pieces
            ]

        else:
            doc.processing_status = "processed"

            doc.chunks = [
                Chunk(
                    page_no=p.page_no,
                    section=p.section,
                    is_table=p.is_table,
                    text=p.text
                )
                for p in ex.pieces
            ]

        db.flush()

        # Handle changed content at the same URL conservatively.
        if prior:
            conflicts = identity_conflicts(doc, prior)

            # A changed document category is also a reason to avoid
            # automatically suggesting a supersedes relationship.
            if doc.category != prior.category:
                conflicts.append("document category")

            doc.needs_review = True

            if conflicts:
                reason = (
                    "Same URL content changed, but identity conflicts "
                    "were detected: "
                    + ", ".join(conflicts)
                    + f" (previous document #{prior.id}); "
                    "manual review required"
                )

                doc.review_reason = (
                    f"{doc.review_reason}; "
                    if doc.review_reason else ""
                ) + reason

            else:
                doc.related_to_id = prior.id
                doc.relation = "supersedes"

                reason = (
                    f"File at same URL changed "
                    f"(previous document #{prior.id})"
                )

                doc.review_reason = (
                    f"{doc.review_reason}; "
                    if doc.review_reason else ""
                ) + reason

        else:
            propose_relation(db, doc)

        db.commit()

        return doc, ("updated" if prior else "new")

    except Exception as e:
        log.exception("processing failed for %s", filename)

        doc.processing_status = "failed"
        doc.error = str(e)[:500]

        db.commit()

        return doc, "failed"
