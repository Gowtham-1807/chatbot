"""Back up the current CENTAC knowledge base, clear it, then perform a fresh full crawl.

Safety:
- Requires an explicit confirmation phrase.
- Supports SQLite databases only for automatic backup/restore.
- Keeps administrator accounts, but clears documents, chunks, sync history,
  chat logs, and the KB index version.
- Restores the previous database and document files if the fresh crawl cannot
  reach the site or discovers/downloads no documents.
"""
from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from sqlalchemy import delete, func, select
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

from app.config import settings  # noqa: E402
from app.db import Base, SessionLocal, engine  # noqa: E402
from app.models import AdminUser, ChatLog, Chunk, Document, KBState, SyncRun  # noqa: E402
from app.main import bootstrap  # noqa: E402
from app.sync import run_sync  # noqa: E402


def resolve_sqlite_path() -> Path:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database or url.database == ":memory:":
        raise RuntimeError(
            "Automatic clean-start backup currently supports file-based SQLite only. "
            "For PostgreSQL, take a pg_dump backup and use a reviewed database reset migration."
        )
    path = Path(url.database)
    return path if path.is_absolute() else (ROOT / path).resolve()


def backup_sqlite(source: Path, destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if source.exists():
        with sqlite3.connect(str(source)) as src, sqlite3.connect(str(destination)) as dst:
            src.backup(dst)


def restore_backup(db_path: Path, backup_db: Path, storage: Path, backup_storage: Path) -> None:
    engine.dispose()
    if backup_db.exists():
        db_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(backup_db, db_path)
    elif db_path.exists():
        db_path.unlink()
    if storage.exists():
        shutil.rmtree(storage)
    if backup_storage.exists():
        shutil.copytree(backup_storage, storage)
    engine.dispose()


def main() -> int:
    print("CENTAC AI — CLEAN START + FULL WEBSITE INGESTION")
    print("This will back up the current knowledge base, then clear its active documents.")
    print("Administrator accounts will be preserved. Student chat history will be cleared.")
    print("\nClose the student app, admin app, and sync worker before continuing.")
    confirmation = input('\nType exactly RESET CENTAC KNOWLEDGE BASE to continue: ').strip()
    if confirmation != "RESET CENTAC KNOWLEDGE BASE":
        print("Cancelled. Nothing was changed.")
        return 2

    db_path = resolve_sqlite_path()
    storage = Path(settings.storage_dir)
    if not storage.is_absolute():
        storage = (ROOT / storage).resolve()
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup_dir = ROOT / "data" / "backups" / f"before_clean_ingestion_{stamp}"
    backup_db = backup_dir / db_path.name
    backup_storage = backup_dir / "files"
    backup_dir.mkdir(parents=True, exist_ok=True)

    print(f"\nCreating backup: {backup_dir}")
    engine.dispose()
    backup_sqlite(db_path, backup_db)
    if storage.exists():
        shutil.copytree(storage, backup_storage, dirs_exist_ok=True)

    try:
        bootstrap(create_admin=False)
        with SessionLocal() as db:
            old_docs = db.scalar(select(func.count(Document.id))) or 0
            old_chunks = db.scalar(select(func.count(Chunk.id))) or 0
            old_admins = db.scalar(select(func.count(AdminUser.id))) or 0
            print(f"Existing records: {old_docs} documents, {old_chunks} chunks, {old_admins} admin accounts")
            # Delete child rows first for reliable behavior across SQLite configurations.
            db.execute(delete(Chunk))
            db.execute(delete(Document))
            db.execute(delete(ChatLog))
            db.execute(delete(SyncRun))
            db.execute(delete(KBState))
            db.commit()

        if storage.exists():
            shutil.rmtree(storage)
        storage.mkdir(parents=True, exist_ok=True)

        print("\nKnowledge base cleared. Starting fresh full synchronization...\n")
        sync_id = run_sync()
        if sync_id is None:
            raise RuntimeError("Another synchronization is already running. Stop all other app/worker processes and retry.")

        with SessionLocal() as db:
            run = db.get(SyncRun, sync_id)
            docs = db.scalar(select(func.count(Document.id))) or 0
            chunks = db.scalar(select(func.count(Chunk.id))) or 0
            processed = db.scalar(select(func.count(Document.id)).where(Document.processing_status == "processed")) or 0
            review = db.scalar(select(func.count(Document.id)).where(Document.needs_review.is_(True))) or 0
            failed_docs = db.scalar(select(func.count(Document.id)).where(Document.processing_status == "failed")) or 0
            no_chunks = db.scalar(select(func.count(Document.id)).where(~Document.chunks.any())) or 0
            log_text = run.log or ""
            discovered = 0
            for part in log_text.split(";"):
                if "discovered_document_links=" in part:
                    try:
                        discovered = int(part.split("discovered_document_links=", 1)[1].split(";", 1)[0])
                    except ValueError:
                        pass
            pages = run.pages_visited
            found = run.found
            status = run.status
            print("\nFRESH INGESTION REPORT")
            print(f"Sync ID: {sync_id} | Status: {status}")
            print(f"Website pages visited: {pages}")
            print(f"Document links discovered: {discovered}")
            print(f"Documents downloaded/processed by pipeline: {found}")
            print(f"Documents now in database: {docs}")
            print(f"Extracted chunks: {chunks}")
            print(f"Successfully processed: {processed}")
            print(f"Needs review: {review}")
            print(f"Failed processing records: {failed_docs}")
            print(f"Documents with no extracted chunks: {no_chunks}")
            print(f"\nBackup retained at: {backup_dir}")
            if log_text:
                print("\nSync log (first 12,000 characters):\n" + log_text[:12000])

        # Do not leave an empty KB active if the site was unreachable or yielded no resources.
        if pages == 0 or discovered == 0 or found == 0 or docs == 0:
            raise RuntimeError(
                "Fresh crawl did not establish meaningful website coverage. "
                "The previous database and files will be restored from the backup."
            )

        print("\nFresh ingestion completed. The backup is retained; it has not been deleted.")
        if status != "ok" or review or failed_docs or no_chunks:
            print("WARNING: This is a partial ingestion. Review failed, unreadable, OCR-low-quality, and inaccessible resources before launch.")
        return 0

    except Exception as exc:
        print(f"\nERROR: {type(exc).__name__}: {exc}")
        print("Restoring the previous knowledge base and source files...")
        restore_backup(db_path, backup_db, storage, backup_storage)
        print(f"Restore complete. Backup retained at: {backup_dir}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
