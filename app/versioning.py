"""Conservative CENTAC document relationship detection.

Relationships are suggestions only and require administrator approval.
This module never writes to the database by itself.
"""

import re
from urllib.parse import unquote, urlsplit

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .models import Chunk, Document


REVISION_WORDS = (
    r"\brevised\b|\brevision\b|\breschedul\w*|"
    r"\bextended\b|\bextension\b|\bmodified\b|\bupdated\b|"
    r"\bamended\b|\bsupplementary\b"
)
CORRECT_WORDS = r"\bcorrigendum\b|\bcorrection\b|\berrata\b|\berratum\b"
AMEND_WORDS = r"\baddendum\b|\bamendment\b|\baddenda\b"

PLACEHOLDER_TITLES = {
    "centac", "centac puducherry", "centac govt of puducherry",
    "centac - govt of puducherry", "view", "view file", "view revised",
    "view updated", "download", "download file", "click here",
    "document", "open", "home",
}

STOP_WORDS = set("""
the of and for to in a an on at by with from is are
revised revision rescheduled extended extension modified
updated amended supplementary corrigendum correction
errata erratum addendum amendment addenda
html htm php aspx htmlpages pages www com
""".split())

ROUND_WORDS = {
    "first": "1", "one": "1", "second": "2", "two": "2",
    "third": "3", "three": "3", "fourth": "4", "four": "4",
    "fifth": "5", "five": "5", "i": "1", "ii": "2",
    "iii": "3", "iv": "4", "v": "5", "vi": "6",
    "vii": "7", "viii": "8", "ix": "9", "x": "10",
}

STAGE_PATTERNS = {
    "revised_draft": r"\brevised[\s_-]+draft\b",
    "draft": r"\bdraft\b",
    "provisional": r"\bprovisional\b",
    "final": r"\bfinal\b",
}
STAGE_RANK = {"draft": 1, "revised_draft": 2, "provisional": 3, "final": 4}

UTILITY_ENDPOINTS = {
    "forget_password", "forgot_password", "reset_password",
    "password_reset", "change_password", "login", "logout",
    "signin", "signout", "captcha",
}

# Purpose labels that describe different, mutually exclusive document jobs.
# Generic labels such as "notification" are deliberately not used to create
# conflicts when a more specific label is available.
PURPOSE_FAMILIES = (
    {
        "reporting_date_extension",
        "tuition_fee_payment_extension",
        "preference_submission_extension",
        "admission_date_extension",
        "willing_candidates_list",
    },
    {
        "admitted_list", "eligible_list", "non_eligible_list",
        "vacancy_list", "allotment_list", "merit_list", "seat_matrix",
    },
    {"sample_question_paper", "question_paper"},
    {"fee_structure", "prospectus", "brochure"},
    {"counselling_schedule"},
)
EXCLUSIVE_PURPOSES = set().union(*PURPOSE_FAMILIES)
MAX_IDENTITY_CHUNKS = 3
MAX_CHARS_PER_CHUNK = 1800


def _clean(value: str) -> str:
    value = (value or "").lower()
    value = re.sub(r"\.[a-z0-9]{1,8}$", "", value)
    value = value.replace("_", " ").replace("-", " ")
    value = re.sub(r"[^a-z0-9 ]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _url_path_text(doc: Document) -> str:
    """Extract meaningful directory and filename identity from source URL."""
    url = getattr(doc, "source_url", "") or ""
    if not url:
        return ""
    try:
        path = unquote(urlsplit(url).path)
    except (ValueError, TypeError):
        return ""
    path = re.sub(r"([a-z])([A-Z])", r"\1 \2", path)
    return _clean(path)


def _is_placeholder(value: str) -> bool:
    return _clean(value) in {_clean(item) for item in PLACEHOLDER_TITLES}


def _is_utility_page(doc: Document) -> bool:
    """Identify login/password utility pages that must not be versioned."""
    filename = getattr(doc, "filename", "") or ""
    url = getattr(doc, "source_url", "") or ""
    try:
        url_basename = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    except (ValueError, TypeError):
        url_basename = ""
    filename_basename = filename.replace("\\", "/").rsplit("/", 1)[-1]
    candidates = {_clean(filename_basename), _clean(url_basename)}
    normalized_endpoints = {_clean(item) for item in UTILITY_ENDPOINTS}
    return any(candidate in normalized_endpoints for candidate in candidates)


def _sample_chunk_text(doc: Document) -> str:
    """Read a small, ordered sample of the first document chunks, if attached."""
    try:
        chunks = list(getattr(doc, "chunks", None) or [])
    except Exception:
        return ""
    chunks.sort(key=lambda chunk: (
        getattr(chunk, "page_no", 1) or 1,
        getattr(chunk, "id", 0) or 0,
    ))
    parts = []
    for chunk in chunks[:MAX_IDENTITY_CHUNKS]:
        section = (getattr(chunk, "section", "") or "").strip()
        body = (getattr(chunk, "text", "") or "").strip()
        if section:
            parts.append(section[:300])
        if body:
            parts.append(body[:MAX_CHARS_PER_CHUNK])
    return " ".join(parts)


def _source_text(doc: Document) -> str:
    """Build identity text from title, filename and source URL."""
    parts = []
    title = (getattr(doc, "title", "") or "").strip()
    filename = (getattr(doc, "filename", "") or "").strip()
    url_text = _url_path_text(doc)
    if title and not _is_placeholder(title):
        parts.append(title)
    if filename:
        parts.append(filename)
    if url_text:
        parts.append(url_text)
    return " ".join(parts)


def _combined_text(doc: Document, chunk_text: str | None = None) -> str:
    """Metadata plus a bounded sample of extracted document text."""
    if chunk_text is None:
        chunk_text = _sample_chunk_text(doc)
    return " ".join(part for part in (_source_text(doc), chunk_text or "") if part)


def _tokens(value: str) -> set[str]:
    return {
        word for word in _clean(value).split()
        if word not in STOP_WORDS and len(word) > 1 and not word.isdigit()
    }


def detect_relation(title: str) -> str:
    """Identify explicit revision or correction language."""
    text = (title or "").lower()
    if re.search(CORRECT_WORDS, text):
        return "corrects"
    if re.search(AMEND_WORDS, text):
        return "amends"
    if re.search(REVISION_WORDS, text):
        return "supersedes"
    return "none"


def _identity_tokens(doc: Document) -> set[str]:
    return _tokens(_source_text(doc))


def _comparison_tokens(doc: Document) -> set[str]:
    """Prefer meaningful titles; use source identity for placeholder titles."""
    title = (getattr(doc, "title", "") or "").strip()
    if title and not _is_placeholder(title):
        return _tokens(title)
    return _identity_tokens(doc)


def _first_match(text: str, patterns: dict) -> str | None:
    for name, pattern in patterns.items():
        if re.search(pattern, text):
            return name
    return None


def _purpose_labels(text: str) -> set[str]:
    """Return all specific purposes found in the title and first-page sample."""
    patterns = {
        "reporting_date_extension":
            r"\breporting\b.{0,100}\b(?:date|deadline|extension|extended)\b",
        "tuition_fee_payment_extension":
            r"\b(?:tuition\s+fee|fee)\b.{0,100}\b(?:payment|pay|date|deadline|extension|extended)\b"
            r"|\b(?:payment|pay)\b.{0,80}\btuition\s+fee\b",
        "preference_submission_extension":
            r"\bpreference(?:s)?\b.{0,100}\b(?:submission|submit|date|deadline|extension|extended)\b",
        "admission_date_extension":
            r"\badmission\b.{0,100}\b(?:date|deadline|extension|extended)\b",
        "willing_candidates_list":
            r"\bwilling\s+candidates?\b.{0,80}\blist\b|\blist\b.{0,80}\bwilling\s+candidates?\b",
        "non_eligible_list":
            r"\bnon\s+eligible\b.{0,80}\blist\b|\bineligible\b.{0,80}\blist\b",
        "eligible_list": r"\beligible\b.{0,80}\blist\b",
        "admitted_list": r"\badmitted\b.{0,80}\blist\b",
        "sample_question_paper":
            r"\bsample\b.{0,60}\bquestion\s+paper\b|\bquestion\s+paper\b.{0,60}\bsample\b",
        "question_paper": r"\bquestion\s+paper\b",
        "vacancy_list": r"\bvacanc(?:y|ies)\b.{0,60}\blist\b|\blist\b.{0,60}\bvacanc(?:y|ies)\b",
        "seat_matrix": r"\bseat\s*matrix\b",
        "allotment_list": r"\ballotment\b.{0,60}\blist\b|\blist\b.{0,60}\ballotment\b",
        "merit_list": r"\bmerit\s*list\b",
        "fee_structure": r"\bfee\s*structure\b|\bfee details\b",
        "government_order": r"\bgovernment order\b|\bg\s*o\s*(?:ms|rt)\b",
        "prospectus": r"\bprospectus\b",
        "brochure": r"\bbrochure\b",
        "counselling_schedule": r"\bcounselling schedule\b|\bcounseling schedule\b",
        "admission_notification": r"\badmission notification\b",
        "notification": r"\bnotification\b",
    }
    found = {name for name, pattern in patterns.items() if re.search(pattern, text)}
    if "sample_question_paper" in found:
        found.discard("question_paper")
    return found


def _protected_attributes(doc: Document, identity_text: str | None = None) -> dict:
    """Extract protected identity attributes from metadata and sampled content."""
    text = _clean(
        _combined_text(doc, identity_text)
        if identity_text is not None
        else _combined_text(doc)
    )
    attrs = {}

    # Admission stream.
    if re.search(r"\bnon\s+neet\b|\bnonneet\b", text):
        attrs["stream"] = "non-neet"
    elif re.search(r"\bneet\b|\bugneet\b", text):
        attrs["stream"] = "neet"

    # Eligibility status: non-eligible must be tested before eligible.
    if re.search(r"\bnon\s+eligible\b|\bineligible\b", text):
        attrs["eligibility"] = "non-eligible"
    elif re.search(r"\beligible\b", text):
        attrs["eligibility"] = "eligible"

    quota = _first_match(text, {
        "government": r"\b(?:government|govt)\s+quota\b",
        "management": r"\bmanagement\s+quota\b",
        "nri": r"\bnri\s+quota\b",
        "institutional": r"\binstitutional\s+quota\b",
    })
    if quota:
        attrs["quota"] = quota

    # Course level.
    if re.search(r"\bundergraduate\b|\bug\b|\bugneet\b", text):
        attrs["level"] = "ug"
    elif re.search(r"\bpostgraduate\b|\bpg\b", text):
        attrs["level"] = "pg"

    # Match dotted and spaced abbreviations (B.D.S. -> "b d s").
    course_patterns = {
        "bams": r"\bb\s*a\s*m\s*s\b",
        "bds": r"\bb\s*d\s*s\b",
        "mbbs": r"\bm\s*b\s*b\s*s\b",
        "bnys": r"\bb\s*n\s*y\s*s\b",
        "btech": r"\bb\s*tech\b|\bbachelor of technology\b",
        "barch": r"\bb\s*arch\b|\bbachelor of architecture\b",
        "bpharm": r"\bb\s*pharm\b|\bbachelor of pharmacy\b",
        "llb": r"\bl\s*l\s*b\b|\bllb\b",
        "bsc_nursing": r"\bb\s*sc nursing\b|\bbsc nursing\b",
        "bpa_music": r"\bbpa music\b|\bperforming arts music\b",
        "bpa_dance": r"\bbpa dance\b|\bperforming arts dance\b",
        "bva": r"\bbva\b|\bvisual arts\b",
        "bfa": r"\bbfa\b|\bfine arts\b",
        "fine_arts": r"\bfine arts\b",
        "engineering": r"\bengineering\b",
        "medical": r"\bmedical\b",
        "dental": r"\bdental\b",
        "nursing": r"\bnursing\b",
        "pharmacy": r"\bpharmacy\b",
        "law": r"\blaw\b",
        "arts_science": r"\barts and science\b|\barts science\b",
    }
    found_courses = {
        name for name, pattern in course_patterns.items()
        if re.search(pattern, text)
    }
    broad_to_specific = {
        "medical": {"mbbs", "bams", "bnys"},
        "dental": {"bds"},
        "engineering": {"btech"},
        "law": {"llb"},
        "nursing": {"bsc_nursing"},
        "pharmacy": {"bpharm"},
        "fine_arts": {"bfa", "bva"},
    }
    for broad, specific in broad_to_specific.items():
        if broad in found_courses and found_courses & specific:
            found_courses.discard(broad)
    if found_courses:
        attrs["course"] = found_courses

    # UG NON-NEET programme groups are distinct populations.
    if attrs.get("stream") == "non-neet":
        if re.search(r"\barts\b.{0,50}\bscience\b|\bscience\b.{0,50}\bcommerce\b", text):
            attrs["programme_group"] = "arts_science_commerce"
        elif re.search(r"\bprofessional\b", text):
            attrs["programme_group"] = "professional"

    # Reservation categories.
    categories = ("overall", "obc", "ews", "mbc", "bcm", "ebc", "sc", "st", "general", "pwd")
    found_categories = {
        item for item in categories if re.search(rf"\b{item}\b", text)
    }
    if found_categories:
        attrs["category"] = found_categories

    # Counselling rounds.
    round_words = (
        r"first|second|third|fourth|fifth|one|two|three|four|five|"
        r"iv|iii|ii|vi|vii|viii|ix|x|i|\d{1,2}"
    )
    round_match = re.search(rf"\b(?:round|r)\s*(?:no\s*)?({round_words})\b", text)
    if not round_match:
        round_match = re.search(rf"\b({round_words})\s+round\b", text)
    if round_match:
        value = round_match.group(1)
        attrs["round"] = ROUND_WORDS.get(value, value)

    # Special round descriptors.
    special = set()
    if re.search(r"\bmop\s*up\b", text):
        special.add("mop-up")
    if re.search(r"\bstray\b", text):
        special.add("stray")
    if re.search(r"\bspecial\b", text):
        special.add("special")
    if special:
        attrs["special_round"] = special

    # Academic year is kept separate from publication/extraction dates.
    year_match = re.search(r"\b(20\d{2})\s*[-/]\s*(20\d{2}|\d{2})\b", text)
    if year_match:
        start = int(year_match.group(1))
        end = int(year_match.group(2))
        if end < 100:
            end += (start // 100) * 100
            if end < start:
                end += 100
        attrs["academic_year"] = (start, end)

    # Exam/question-paper year: only capture a year near explicit exam wording.
    # Remove full calendar-date stamps first so a publication date such as
    # 25-11-2024 cannot be mistaken for the exam year in a title.
    raw_identity_text = _combined_text(doc, identity_text) if identity_text is not None else _combined_text(doc)
    exam_text = re.sub(
        r"\b(?:\d{1,2}[-/]\d{1,2}[-/]20\d{2}|20\d{2}[-/]\d{1,2}[-/]\d{1,2})\b",
        " ",
        raw_identity_text,
    )
    exam_text = _clean(exam_text)
    exam_year_match = re.search(
        r"(?:question\s+papers?|entrance\s+examination|entrance\s+exam|"
        r"examination\s+for|exam\s+for).{0,70}?\b(20\d{2})\b",
        exam_text,
    )
    if not exam_year_match:
        exam_year_match = re.search(
            r"\b(20\d{2})\b.{0,70}?"
            r"(?:question\s+papers?|entrance\s+examination|entrance\s+exam)",
            exam_text,
        )
    if exam_year_match:
        attrs["exam_year"] = int(exam_year_match.group(1))

    purposes = _purpose_labels(text)
    if purposes:
        attrs["purpose"] = purposes

    institutions = {
        "pims": r"\bpims\b",
        "smvmch": r"\bsmvmch\b",
        "svmcri": r"\bsvmcri\b",
        "jipmer": r"\bjipmer\b",
        "bpk": r"\bbpk\b|\bharathiyar palkalaikoodam\b",
    }
    found_institutions = {
        name for name, pattern in institutions.items()
        if re.search(pattern, text)
    }
    if found_institutions:
        attrs["institution"] = found_institutions

    # Candidate geography and candidate status are separate attributes.
    if re.search(r"\bother states?\b", text):
        attrs["cohort"] = "other-states"
    elif re.search(r"\bpuducherry\b|\bpondicherry\b", text):
        attrs["cohort"] = "puducherry"

    if re.search(r"\bfresh\s+candidates?\b|\bnew\s+candidates?\b", text):
        attrs["candidate_status"] = "fresh"
    elif re.search(r"\bexisting\s+candidates?\b|\balready\s+registered\b", text):
        attrs["candidate_status"] = "existing"

    go_match = re.search(r"\bg\s*o\s*(?:ms|rt)?\s*(?:no\.?\s*)?(\d+)\b", text)
    if go_match:
        attrs["government_order_number"] = go_match.group(1)

    stages = {
        name for name, pattern in STAGE_PATTERNS.items()
        if re.search(pattern, text)
    }
    if "revised_draft" in stages:
        stages.discard("draft")
    if stages:
        attrs["stage"] = stages

    return attrs


def _temporal_stage(attrs: dict) -> int | None:
    """Return the highest identified document stage."""
    stages = attrs.get("stage", set())
    ranks = [STAGE_RANK[stage] for stage in stages if stage in STAGE_RANK]
    return max(ranks) if ranks else None


def _purpose_conflicts(mine: set[str], theirs: set[str]) -> bool:
    for family in PURPOSE_FAMILIES:
        left = mine & family
        right = theirs & family
        if left and right and left.isdisjoint(right):
            return True
    return False


def identity_conflicts(
    doc: Document,
    other: Document,
    doc_text: str | None = None,
    other_text: str | None = None,
) -> list[str]:
    """Return identity dimensions that explicitly disagree."""
    conflicts = []
    if _is_utility_page(doc) or _is_utility_page(other):
        return ["non-admission utility page"]

    if (
        getattr(doc, "category", None)
        and getattr(other, "category", None)
        and doc.category != other.category
    ):
        conflicts.append("document category")

    mine = _protected_attributes(doc, doc_text)
    theirs = _protected_attributes(other, other_text)

    scalar_keys = (
        "stream", "eligibility", "quota", "level", "round",
        "academic_year", "exam_year", "programme_group", "candidate_status",
        "cohort", "government_order_number",
    )
    set_keys = (
        "course", "category", "special_round", "institution",
    )

    for key in scalar_keys:
        if key in mine and key in theirs and mine[key] != theirs[key]:
            conflicts.append(key)

    for key in set_keys:
        if (
            key in mine and key in theirs
            and mine[key].isdisjoint(theirs[key])
        ):
            conflicts.append(key)

    if (
        "purpose" in mine and "purpose" in theirs
        and _purpose_conflicts(mine["purpose"], theirs["purpose"])
    ):
        conflicts.append("document purpose")

    mine_stage = _temporal_stage(mine)
    theirs_stage = _temporal_stage(theirs)
    if (
        mine_stage is not None and theirs_stage is not None
        and mine_stage < theirs_stage
    ):
        conflicts.append("document stage moves backwards")

    return conflicts


def _sort_key(doc: Document):
    return doc.id


def _matching_dimensions(mine: dict, theirs: dict) -> int:
    """Count independent, positive identity matches."""
    meaningful = (
        "stream", "level", "course", "quota", "round", "special_round",
        "academic_year", "exam_year", "programme_group", "purpose",
        "institution", "cohort", "candidate_status",
        "government_order_number",
    )
    matches = 0
    for key in meaningful:
        if key not in mine or key not in theirs:
            continue
        left, right = mine[key], theirs[key]
        if left == right:
            # Generic-only purpose matches do not count as strong evidence.
            if key == "purpose" and not (left & EXCLUSIVE_PURPOSES):
                continue
            matches += 1
        elif isinstance(left, set) and isinstance(right, set) and not left.isdisjoint(right):
            if key == "purpose" and not ((left & right) & EXCLUSIVE_PURPOSES):
                continue
            matches += 1
    return matches


def _identity_is_sufficient(
    doc: Document,
    other: Document,
    doc_text: str | None = None,
    other_text: str | None = None,
) -> bool:
    """Require at least two independent identity matches plus shared metadata."""
    if _is_utility_page(doc) or _is_utility_page(other):
        return False
    mine = _protected_attributes(doc, doc_text)
    theirs = _protected_attributes(other, other_text)
    shared_tokens = _identity_tokens(doc) & _identity_tokens(other)
    if len(shared_tokens) < 2:
        return False
    return _matching_dimensions(mine, theirs) >= 2


def _batch_chunk_text(db: Session, document_ids: list[int]) -> dict[int, str]:
    """Fetch at most the first three chunks per document in one query."""
    ids = [item for item in set(document_ids) if item is not None]
    if not ids:
        return {}
    ranked = (
        select(
            Chunk.document_id.label("document_id"),
            Chunk.page_no.label("page_no"),
            Chunk.section.label("section"),
            Chunk.text.label("text"),
            func.row_number().over(
                partition_by=Chunk.document_id,
                order_by=(Chunk.page_no, Chunk.id),
            ).label("rn"),
        )
        .where(Chunk.document_id.in_(ids))
        .subquery()
    )
    rows = db.execute(
        select(ranked.c.document_id, ranked.c.section, ranked.c.text)
        .where(ranked.c.rn <= MAX_IDENTITY_CHUNKS)
        .order_by(ranked.c.document_id, ranked.c.rn)
    ).all()

    result: dict[int, list[str]] = {}
    for document_id, section, body in rows:
        parts = result.setdefault(document_id, [])
        if section:
            parts.append(str(section)[:300])
        if body:
            parts.append(str(body)[:MAX_CHARS_PER_CHUNK])
    return {key: " ".join(value) for key, value in result.items()}


def propose_relation(db: Session, doc: Document) -> None:
    """Suggest a relationship only with strong identity evidence."""
    if _is_utility_page(doc):
        return

    # Never replace an approved relationship or an existing administrator/reviewer
    # selection. Suggestions remain separate from approval.
    if getattr(doc, "relation_approved", False) or getattr(doc, "related_to_id", None):
        return

    # Check metadata first. If the revision marker exists only in OCR text,
    # fetch a bounded first-page sample instead of loading every chunk through
    # the ORM relationship.
    doc_text = ""
    relation = detect_relation(_source_text(doc))
    if relation == "none":
        doc_text = _batch_chunk_text(db, [doc.id]).get(doc.id, "")
        relation = detect_relation(doc_text)
    if relation == "none":
        return

    mine_tokens = _comparison_tokens(doc)
    if len(mine_tokens) < 2:
        return

    candidates = list(db.scalars(
        select(Document).where(
            Document.category == doc.category,
            Document.id != doc.id,
        )
    ).all())

    older = [item for item in candidates if _sort_key(item) < _sort_key(doc)]
    if not older:
        return

    chunk_texts = _batch_chunk_text(db, [doc.id] + [item.id for item in older])
    doc_text = chunk_texts.get(doc.id, doc_text)
    best = None
    best_score = 0.0

    for other in older:
        other_text = chunk_texts.get(other.id, "")
        if identity_conflicts(doc, other, doc_text, other_text):
            continue
        if not _identity_is_sufficient(doc, other, doc_text, other_text):
            continue

        their_tokens = _comparison_tokens(other)
        union = mine_tokens | their_tokens
        if not union:
            continue
        score = len(mine_tokens & their_tokens) / len(union)
        if score > best_score:
            best = other
            best_score = score

    if best is not None and best_score >= 0.80 and not doc.relation_approved:
        doc.related_to_id = best.id
        doc.relation = relation
        doc.needs_review = True
        doc.review_reason = (
            f"Possible {relation} of #{best.id} "
            f"({(best.title or '')[:60]}), "
            f"identity similarity {best_score:.2f}; "
            "administrator approval required"
        )


def apply_approval(db: Session, doc: Document) -> None:
    """Apply a relationship only after explicit administrator approval."""
    if _is_utility_page(doc):
        raise ValueError("Utility pages cannot be approved as document revisions")

    if not doc.related_to_id:
        raise ValueError("Cannot approve without a target document")

    if doc.relation not in {"supersedes", "amends", "corrects"}:
        raise ValueError("Invalid relationship type")

    previous = db.get(Document, doc.related_to_id)
    if previous is None or previous.id == doc.id:
        raise ValueError("Invalid target document")

    if _is_utility_page(previous):
        raise ValueError("Utility pages cannot be approved as document revisions")

    # Load first-page identity samples for both documents before approval.
    chunk_texts = _batch_chunk_text(db, [doc.id, previous.id])
    doc_text = chunk_texts.get(doc.id, "")
    previous_text = chunk_texts.get(previous.id, "")

    conflicts = identity_conflicts(doc, previous, doc_text, previous_text)
    if conflicts:
        raise ValueError(
            "Documents have conflicting identity attributes: "
            + ", ".join(conflicts)
        )

    if not _identity_is_sufficient(doc, previous, doc_text, previous_text):
        raise ValueError("Insufficient matching identity evidence for approval")

    doc.relation_approved = True
    doc.needs_review = False

    if doc.relation == "supersedes":
        previous.lifecycle = "superseded"
