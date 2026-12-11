"""Run one complete CENTAC crawl/ingestion and print an auditable coverage report."""
from app.sync import run_sync
from app.db import SessionLocal
from app.models import Document, Chunk, SyncRun
from sqlalchemy import select, func

if __name__ == "__main__":
    run_id = run_sync()
    if run_id is None:
        raise SystemExit("A synchronization is already running. Check the admin dashboard.")
    db = SessionLocal()
    try:
        run = db.get(SyncRun, run_id)
        docs = db.scalar(select(func.count(Document.id))) or 0
        chunks = db.scalar(select(func.count(Chunk.id))) or 0
        pending = db.scalar(select(func.count(Document.id)).where(Document.needs_review.is_(True))) or 0
        failed = db.scalar(select(func.count(Document.id)).where(Document.processing_status == "failed")) or 0
        empty = db.scalar(select(func.count(Document.id)).where(~Document.chunks.any())) or 0
        print("\nCENTAC FULL INGESTION REPORT")
        print(f"Sync ID: {run.id}; status: {run.status}")
        print(f"Website pages visited: {run.pages_visited}")
        print(f"Discovered/downloaded documents (sync found count): {run.found}")
        print(f"New documents: {run.new}; updated: {run.updated}; failures: {run.failed}")
        print(f"Total document records in knowledge base: {docs}")
        print(f"Total extracted chunks: {chunks}")
        print(f"Documents requiring review: {pending}")
        print(f"Failed processing records: {failed}; documents with no chunks: {empty}")
        print("\nSync log:")
        print(run.log or "No errors reported.")
        if run.status != "ok" or failed or empty or pending:
            print("\nACTION REQUIRED: review failed, empty, OCR-low-quality, and version-conflict documents before relying on all answers.")
    finally:
        db.close()
