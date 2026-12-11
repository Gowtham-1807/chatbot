
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Document
from app.versioning import (
    identity_conflicts,
    _identity_is_sufficient,
    _is_utility_page,
)

db = SessionLocal()

try:
    relationships = db.scalars(
        select(Document)
        .where(Document.related_to_id.is_not(None))
        .order_by(Document.id)
    ).all()

    safe = []
    conflicts = []
    insufficient = []
    missing = []
    utility = []

    for doc in relationships:
        target = db.get(Document, doc.related_to_id)

        if target is None:
            missing.append(doc)
            continue

        if _is_utility_page(doc) or _is_utility_page(target):
            utility.append((doc, target))
            continue

        reasons = identity_conflicts(doc, target)

        if reasons:
            conflicts.append((doc, target, reasons))
        elif not _identity_is_sufficient(doc, target):
            insufficient.append((doc, target))
        else:
            safe.append((doc, target))

    print("\n========== RELATIONSHIP AUDIT ==========")
    print("Total relationships:", len(relationships))
    print("Potentially safe:", len(safe))
    print("Identity conflicts:", len(conflicts))
    print("Insufficient identity:", len(insufficient))
    print("Missing targets:", len(missing))
    print("Utility page matches:", len(utility))

    print("\n========== POTENTIALLY SAFE MATCHES ==========")

    for doc, target in safe:
        print(
            f"\n#{doc.id} {doc.title or doc.filename}"
            f"\n    -> #{target.id} {target.title or target.filename}"
            f"\n    Relation: {doc.relation}"
            f"\n    Approved: {doc.relation_approved}"
        )

    print("\n========== FIRST 20 CONFLICTS ==========")

    for doc, target, reasons in conflicts[:20]:
        print(
            f"\n#{doc.id} {doc.title or doc.filename}"
            f"\n    -> #{target.id} {target.title or target.filename}"
            f"\n    Conflicts: {', '.join(reasons)}"
        )

    print("\n========== FIRST 20 INSUFFICIENT MATCHES ==========")

    for doc, target in insufficient[:20]:
        print(
            f"\n#{doc.id} {doc.title or doc.filename}"
            f"\n    -> #{target.id} {target.title or target.filename}"
        )

finally:
    db.close()
