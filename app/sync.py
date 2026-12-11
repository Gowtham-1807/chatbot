import logging, threading
from datetime import datetime, timezone
from sqlalchemy import select, func
from .db import SessionLocal
from .models import SyncRun, Document
from .crawler import crawl
from .ingest import ingest_bytes
from . import retrieval

log = logging.getLogger("centac.sync")
_lock = threading.Lock()

def run_sync() -> int | None:
    """One full synchronisation. Safe to call concurrently (second call is skipped)."""
    if not _lock.acquire(blocking=False):
        return None
    db = SessionLocal()
    run = SyncRun()
    db.add(run); db.commit()
    try:
        def on_doc(url, data, name, title):
            _, outcome = ingest_bytes(db, data, name, url=url, origin="crawler", title=title)
            if outcome == "new": run.new += 1
            elif outcome == "updated": run.updated += 1
            elif outcome == "failed": run.failed += 1

        def on_page(url, html):
            from bs4 import BeautifulSoup
            if len(BeautifulSoup(html, "html.parser").get_text(" ", strip=True)) < 300:
                return
            _, outcome = ingest_bytes(db, html, (url.rstrip("/").rsplit("/", 1)[-1] or "home") + ".html", url=url, origin="crawler")
            if outcome == "new": run.new += 1
            elif outcome == "updated": run.updated += 1

        stats = crawl(on_doc, on_page)
        run.pages_visited, run.found = stats["pages"], stats["found"]
        run.failed += stats["failed"]
        summary = (f"Coverage summary: visited_pages={stats['pages']}; "
                   f"discovered_document_links={stats.get('discovered_documents', 0)}; "
                   f"downloaded_or_direct_documents={stats['found']}; failed={stats['failed']}")
        run.log = summary + ("\n" + "\n".join(stats["errors"][:100]) if stats["errors"] else "")
        existing = db.scalar(select(func.count(Document.id))) or 0
        if stats["pages"] == 0 and existing > 0:
            run.status = "failed"
            run.log += "\nNo pages reachable - website down or blocked. Existing knowledge kept unchanged."
        else:
            run.status = "partial" if run.failed else "ok"
        retrieval.bump(db)
    except Exception as e:
        log.exception("sync failed")
        run.status, run.log = "failed", f"{type(e).__name__}: {e}"
    finally:
        run.finished = datetime.now(timezone.utc)
        db.commit(); rid = run.id; db.close()
        _lock.release()
    if run.status in ("failed", "partial"):
        log.error("SYNC %s status=%s - admin attention needed", rid, run.status)
    return rid
