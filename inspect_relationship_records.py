from sqlalchemy import inspect
from app.db import SessionLocal
from app.models import Document

db = SessionLocal()

try:
    ids = [
        2, 3, 4, 15, 16, 18, 19, 21, 22, 23, 24, 25,
        66, 73, 76, 84, 85, 93, 108, 116, 118, 156,
        369, 501, 508, 512, 676, 714, 779, 802, 843,
        864, 890, 899, 949, 957
    ]

    columns = [
        column.key
        for column in inspect(Document).columns
        if not any(word in column.key.lower() for word in [
            "content", "text", "chunk", "embedding", "vector"
        ])
    ]

    for doc_id in ids:
        doc = db.get(Document, doc_id)

        if doc is None:
            continue

        print("\n" + "=" * 80)
        print("DOCUMENT ID:", doc_id)

        for field in columns:
            value = getattr(doc, field, None)

            if value is not None:
                value = str(value)
                if len(value) > 500:
                    value = value[:500] + "..."

                print(f"{field}: {value}")

finally:
    db.close()
