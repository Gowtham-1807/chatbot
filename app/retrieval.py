"""Hybrid retrieval: BM25 keyword + exact-phrase + domain synonym expansion + metadata filters
(+ optional dense embeddings if EMBED_MODEL is set and sentence-transformers is installed)."""
import math, os, re, threading
from collections import Counter
from sqlalchemy import select
from sqlalchemy.orm import Session
from .models import Chunk, Document, KBState

SYN = [
    {"deadline", "last", "date", "closing", "close", "due", "till", "until", "end", "time"},
    {"apply", "application", "register", "registration", "submit", "submission"},
    {"eligible", "eligibility", "qualify", "qualification", "criteria", "requirement", "requirements", "can"},
    {"domicile", "nativity", "native", "resident", "outside", "puducherry", "pondicherry"},
    {"fee", "fees", "payment", "pay", "tuition", "charges", "cost"},
    {"counselling", "counseling", "round", "choice", "filling"},
    {"merit", "rank", "ranking", "list"},
    {"seat", "seats", "matrix", "vacancy", "intake"},
    {"allotment", "allotted", "allocation", "allocated", "alloted"},
    {"document", "documents", "certificate", "certificates", "verification", "required"},
    {"phone", "helpline", "helpdesk", "contact", "number", "email"},
    {"course", "courses", "programme", "programmes", "branch", "branches"},
    {"cutoff", "cut", "mark", "marks", "score", "percentile"},
    {"arch", "barch", "architecture"},
    {"btech", "engineering", "lateral"},
]
STOP = set("the a an is are was were be to of in on for and or what when where which who how do does i my me can will should it this that with at by from about there any".split())
INTENTS = [
    ("allotment", r"allot"), ("merit_list", r"merit|rank"), ("seat_matrix", r"seat|vacan|matrix"),
    ("fees", r"\bfees?\b|payment|tuition"), ("counselling", r"counsel|round|choice fill"),
    ("deadline", r"last date|deadline|closing|due date|by when|how much time|till when|start date|begin|when"),
    ("eligibility", r"eligib|qualif|criteria|nativity|domicile|outside|minimum marks|can i apply"),
    ("reservation", r"reserv|quota|category|ews|obc|sc/st|mbc"),
    ("documents", r"document|certificate|verification|required"),
    ("procedure", r"how (to|do)|procedure|process|apply"),
    ("comparison", r"chang|differ|compar|revised|original|previous|earlier|old"),
]
COMPARE_RE = re.compile(r"chang|differ|compar|original|previous|earlier|older|old |history|before|superseded|first notification", re.I)

def tokenize(s: str):
    return [w for w in re.findall(r"[a-z0-9]+", s.lower()) if w not in STOP and len(w) > 1]

def stem(w: str) -> str:
    for suf in ("ing", "ed", "es", "s"):
        if w.endswith(suf) and len(w) - len(suf) >= 4:
            return w[: -len(suf)]
    return w

def expand(tokens):
    out = list(tokens)
    for t in tokens:
        for grp in SYN:
            if t in grp:
                out += [g for g in grp if g not in tokens][:6]
    return out

def classify_intent(q: str) -> str:
    ql = q.lower()
    for name, pat in INTENTS:
        if re.search(pat, ql):
            return name
    return "general"

INTENT_CATS = {
    "allotment": {"Allotment Results"}, "merit_list": {"Merit Lists"}, "seat_matrix": {"Seat Matrices"},
    "fees": {"Fee Structures", "Prospectuses"}, "counselling": {"Counselling Schedules", "Prospectuses"},
    "deadline": {"Admission Notifications", "Counselling Schedules", "Important Announcements"},
    "eligibility": {"Eligibility Criteria", "Prospectuses", "Admission Notifications"},
    "reservation": {"Reservation Rules", "Prospectuses"}, "documents": {"Prospectuses", "Admission Notifications"},
}

class Hit:
    __slots__ = ("chunk_id", "doc_id", "title", "category", "page", "text", "is_table", "url", "date", "lifecycle",
                 "score", "doc_status", "related_to", "relation", "approved", "section", "needs_review",
                 "file_type", "title_toks")
    def __init__(self, **kw):
        for k, v in kw.items(): setattr(self, k, v)

class Index:
    def __init__(self):
        self.lock = threading.Lock()
        self.items, self.df, self.avgdl, self.tf, self.dense, self.n = [], Counter(), 1, [], None, 0
        self.dirty, self.loaded_version = True, -1
        self.embedder = None
        model = os.environ.get("EMBED_MODEL")
        if model:
            try:
                from sentence_transformers import SentenceTransformer
                self.embedder = SentenceTransformer(model)
            except Exception:
                self.embedder = None

    def invalidate(self):
        self.dirty = True

    def build(self, db: Session, version: int = 0):
        rows = db.execute(select(Chunk, Document).join(Document, Chunk.document_id == Document.id)
                          .where(Document.processing_status.in_(["processed", "needs_review"]))).all()
        items, tf, df, total = [], [], Counter(), 0
        for c, d in rows:
            title_toks = {stem(t) for t in tokenize(d.title or "")}
            meta = Hit(chunk_id=c.id, doc_id=d.id, title=d.title, category=d.category, page=c.page_no, text=c.text,
                       is_table=c.is_table, url=d.source_url, date=d.published_date, lifecycle=d.lifecycle, score=0,
                       doc_status=d.processing_status, related_to=d.related_to_id, relation=d.relation,
                       approved=d.relation_approved, section=c.section, needs_review=d.needs_review,
                       file_type=d.file_type, title_toks=title_toks)
            toks = [stem(t) for t in tokenize(f"{d.title} {d.category} {c.text}")]
            cnt = Counter(toks)
            items.append(meta); tf.append(cnt); total += len(toks)
            for t in cnt: df[t] += 1
        dense = None
        if self.embedder and items:
            import numpy as np
            dense = self.embedder.encode([i.text for i in items], normalize_embeddings=True, show_progress_bar=False)
        with self.lock:
            self.items, self.tf, self.df, self.n = items, tf, df, len(items)
            self.avgdl = (total / len(items)) if items else 1
            self.dense, self.dirty, self.loaded_version = dense, False, version

    def ensure(self, db):
        v = db.scalar(select(KBState.version).where(KBState.id == 1)) or 0
        if self.dirty or v != self.loaded_version:
            self.build(db, v)

    def search(self, db: Session, query: str, k: int = 6, include_history: bool = False):
        self.ensure(db)
        with self.lock:
            items, tfs, df, n, avgdl, dense = self.items, self.tf, self.df, self.n, self.avgdl, self.dense
        if not n:
            return [], 0.0
        base = [stem(t) for t in tokenize(query)]
        if not base:
            return [], 0.0
        base_set = set(base)
        id_tokens = [t for t in base_set if t.isdigit() and len(t) >= 5]
        q_terms = [stem(t) for t in expand(tokenize(query))]
        intent = classify_intent(query)
        cats = INTENT_CATS.get(intent, set())
        phrase = " ".join(tokenize(query))
        qdense = None
        if self.embedder is not None and dense is not None:
            qdense = self.embedder.encode([query], normalize_embeddings=True)[0]
        scored = []
        for i, (h, tf) in enumerate(zip(items, tfs)):
            if not include_history and (h.lifecycle != "current"):
                continue
            dl = sum(tf.values()) or 1
            s = 0.0
            for t in q_terms:
                f = tf.get(t, 0)
                if not f: continue
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                w = 1.0 if t in base else 0.35  # expanded synonyms count less
                s += w * idf * (f * 2.2) / (f + 1.2 * (0.25 + 0.75 * dl / avgdl))
            if s <= 0 and qdense is None:
                continue
            if phrase and phrase in " ".join(tokenize(h.text)):
                s *= 1.5
            if id_tokens and any(tf.get(t, 0) for t in id_tokens):
                s *= 3.0
            if h.title_toks:
                s *= 1.0 + 0.5 * (len(base_set & h.title_toks) / len(base_set))
            if h.file_type in ("html", "htm"):
                s *= 0.7
            if h.category in cats: s *= 1.25
            if h.is_table and intent in ("seat_matrix", "merit_list", "fees", "allotment", "counselling", "reservation"):
                s *= 1.2
            if h.needs_review: s *= 0.9
            if qdense is not None:
                s = 0.6 * s + 6.0 * float(dense[i] @ qdense)
            scored.append((s, i))
        if not scored:
            return [], 0.0
        scored.sort(reverse=True)
        top = scored[: max(k * 3, 12)]
        # prefer newer within a version chain on equal footing
        out, per_doc = [], Counter()
        for s, i in top:
            h = items[i]
            if per_doc[h.doc_id] >= 3: continue
            per_doc[h.doc_id] += 1
            out.append(Hit(**{a: getattr(h, a) for a in Hit.__slots__ if a != "score"}, score=s))
            if len(out) >= k: break
        # confidence: query-term coverage in best chunk + score strength
        best = out[0]
        btoks = set(stem(t) for t in tokenize(f"{best.title} {best.text}"))
        def covered(t):
            alts = {t}
            for grp in SYN:
                if any(stem(g) == t for g in grp):
                    alts |= {stem(g) for g in grp}
            return bool(alts & btoks)
        cov = sum(1 for t in set(base) if covered(t)) / len(set(base))
        strength = min(1.0, best.score / 12.0)
        return out, round(0.65 * cov + 0.35 * strength, 3)

index = Index()


def bump(db: Session):
    """Call after ANY change to documents/chunks/metadata. All processes reload on their next question."""
    st = db.get(KBState, 1)
    if st: st.version += 1
    else: db.add(KBState(id=1, version=1))
    db.commit()
    index.invalidate()
