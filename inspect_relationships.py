
from sqlalchemy import select
from app.db import SessionLocal
from app.models import Document

CHECK_IDS = [
    2, 3, 4, 5, 7, 8, 13, 18, 51, 46,
    73, 66, 84, 76, 118, 86, 155, 62,
    191, 173, 199, 149, 279, 273, 297,
    280, 346, 332, 448, 442, 463, 143,
    507, 501, 519, 518, 553, 126, 571,
    570, 890, 313, 899, 676
]

db = SessionLocal()

try:
    for doc_id in CHECK_IDS:
        doc = db.get(Document, doc_id)

        if doc is None:
            continue

        target = (
            db.get(Document, doc.related_to_id)
            if doc.related_to_id else None
        )

        print("\n" + "=" * 90)
        print(f"DOCUMENT #{doc.id}")
        print("Title:", doc.title)
        print("Filename:", doc.filename)
        print("URL:", doc.source_url)
        print("Category:", doc.category)

        if target:
            print(f"\nTARGET #{target.id}")
            print("Title:", target.title)
            print("Filename:", target.filename)
            print("URL:", target.source_url)
            print("Category:", target.category)

finally:
    db.close()
