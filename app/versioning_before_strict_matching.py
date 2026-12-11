
"""Conservative CENTAC document relationship detection.

Relationships are suggestions only and require administrator approval.
Existing database records are not modified by this module.
"""

import re
from urllib.parse import unquote, urlsplit

from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import Document


REVISION_WORDS = (
    r"\brevised\b|\brevision\b|\breschedul\w*|"
    r"\bextended\b|\bextension\b|\bmodified\b|\bupdated\b|"
    r"\bamended\b|\bsupplementary\b"
)

CORRECT_WORDS = (
    r"\bcorrigendum\b|\bcorrection\b|\berrata\b|\berratum\b"
)

AMEND_WORDS = r"\baddendum\b|\bamendment\b|\baddenda\b"

PLACEHOLDER_TITLES = {
    "centac",
    "centac puducherry",
    "centac govt of puducherry",
    "centac - govt of puducherry",
    "view",
    "view file",
    "view revised",
    "view updated",
    "download",
    "download file",
    "click here",
    "document",
    "open",
    "home",
}

STOP_WORDS = set("""
the of and for to in a an on at by with from is are
revised revision rescheduled extended extension modified
updated amended supplementary corrigendum correction
errata erratum addendum amendment addenda
html htm php aspx htmlpages pages www com
""".split())

ROUND_WORDS = {
    "first": "1", "one": "1",
    "second": "2", "two": "2",
    "third": "3", "three": "3",
    "fourth": "4", "four": "4",
    "fifth": "5", "five": "5",
    "i": "1", "ii": "2", "iii": "3",
    "iv": "4", "v": "5", "vi": "6",
    "vii": "7", "viii": "8", "ix": "9",
    "x": "10",
}

STAGE_PATTERNS = {
    "revised_draft": r"\brevised[\s_-]+draft\b",
    "draft": r"\bdraft\b",
    "provisional": r"\bprovisional\b",
    "final": r"\bfinal\b",
    "non_eligible": r"\bnon[\s_-]*eligible\b|\bineligible\b",
    "eligible": r"\beligible\b",
}

UTILITY_ENDPOINTS = {
    "forget_password",
    "forgot_password",
    "reset_password",
    "password_reset",
    "change_password",
    "login",
    "logout",
    "signin",
    "signout",
    "captcha",
}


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
    return _clean(value) in {
        _clean(item) for item in PLACEHOLDER_TITLES
    }


def _is_utility_page(doc: Document) -> bool:
    """Identify login/password utility pages that must not be versioned."""

    filename = getattr(doc, "filename", "") or ""
    url = getattr(doc, "source_url", "") or ""

    try:
        url_basename = unquote(urlsplit(url).path.rsplit("/", 1)[-1])
    except (ValueError, TypeError):
        url_basename = ""

    filename_basename = filename.replace("\\", "/").rsplit("/", 1)[-1]

    candidates = {
        _clean(filename_basename),
        _clean(url_basename),
    }

    # Normalize endpoint names too, so underscores and hyphens
    # do not cause failed comparisons.
    normalized_endpoints = {
        _clean(item) for item in UTILITY_ENDPOINTS
    }

    return any(
        candidate in normalized_endpoints
        for candidate in candidates
    )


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


def _combined_text(doc: Document) -> str:
    return _source_text(doc)


def _tokens(value: str) -> set[str]:
    return {
        word
        for word in _clean(value).split()
        if word not in STOP_WORDS
        and len(word) > 1
        and not word.isdigit()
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


def _protected_attributes(doc: Document) -> dict:
    """Extract identity attributes from title, filename and URL."""

    text = _clean(_combined_text(doc))
    attrs = {}

    # Admission stream.
    if re.search(r"\bnon neet\b", text):
        attrs["stream"] = "non-neet"
    elif re.search(r"\bneet\b", text):
        attrs["stream"] = "neet"

    # Eligibility.
    if re.search(r"\bnon eligible\b|\bineligible\b", text):
        attrs["eligibility"] = "non-eligible"
    elif re.search(r"\beligible\b", text):
        attrs["eligibility"] = "eligible"

    # Quota.
    quota = _first_match(text, {
        "government": r"\b(?:government|govt)\s+quota\b",
        "management": r"\bmanagement\s+quota\b",
        "nri": r"\bnri\s+quota\b",
        "institutional": r"\binstitutional\s+quota\b",
    })

    if quota:
        attrs["quota"] = quota

    # Course level.
    if re.search(r"\bundergraduate\b|\bug\b", text):
        attrs["level"] = "ug"
    elif re.search(r"\bpostgraduate\b|\bpg\b", text):
        attrs["level"] = "pg"

    # Course identity.
    course_patterns = {
        "bams": r"\bbams\b",
        "bds": r"\bbds\b",
        "mbbs": r"\bmbbs\b",
        "btech": r"\bb\s*tech\b|\bbachelor of technology\b",
        "barch": r"\bb\s*arch\b|\bbachelor of architecture\b",
        "bpharm": r"\bb\s*pharm\b|\bbachelor of pharmacy\b",
        "llb": r"\bllb\b",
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
    }

    found_courses = {
        name
        for name, pattern in course_patterns.items()
        if re.search(pattern, text)
    }

    broad_to_specific = {
        "medical": {"mbbs", "bams"},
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

    # Reservation categories.
    categories = (
        "overall", "obc", "ews", "mbc", "bcm",
        "ebc", "sc", "st", "general", "pwd",
    )

    found_categories = {
        item
        for item in categories
        if re.search(rf"\b{item}\b", text)
    }

    if found_categories:
        attrs["category"] = found_categories

    # Counselling rounds.
    round_words = (
        r"first|second|third|fourth|fifth|"
        r"one|two|three|four|five|"
        r"iv|iii|ii|vi|vii|viii|ix|x|i|\d{1,2}"
    )

    round_match = re.search(
        rf"\b(?:round|r)\s*(?:no\s*)?({round_words})\b",
        text,
    )

    if not round_match:
        round_match = re.search(
            rf"\b({round_words})\s+round\b",
            text,
        )

    if round_match:
        value = round_match.group(1)
        attrs["round"] = ROUND_WORDS.get(value, value)

    # Special rounds.
    special = set()

    if re.search(r"\bmop\s*up\b", text):
        special.add("mop-up")

    if re.search(r"\bstray\b", text):
        special.add("stray")

    if re.search(r"\bspecial\b", text):
        special.add("special")

    if special:
        attrs["special_round"] = special

    # Academic year.
    year_match = re.search(
        r"\b(20\d{2})\s*[-/]\s*(20\d{2}|\d{2})\b",
        text,
    )

    if year_match:
        start = int(year_match.group(1))
        end = int(year_match.group(2))

        if end < 100:
            end += (start // 100) * 100

            if end < start:
                end += 100

        attrs["academic_year"] = (start, end)

    else:
        years = set(re.findall(r"\b20\d{2}\b", text))

        if years:
            attrs["calendar_years"] = years

    # Document purpose.
    purpose_patterns = {
        "reporting_date_extension":
            r"\breporting\b.*\b(?:date|extension|extended)\b",

        "admission_date_extension":
            r"\badmission\b.*\b(?:date|extension|extended)\b",

        "preference_date_extension":
            r"\bpreference\b.*\b(?:date|extension|extended)\b",

        "non_eligible_list":
            r"\bnon eligible\b.*\blist\b|\bineligible\b.*\blist\b",

        "eligible_list":
            r"\beligible\b.*\blist\b",

        "admitted_list":
            r"\badmitted\b.*\blist\b",

        "vacancy_list":
            r"\bvacanc(?:y|ies)\b",

        "seat_matrix":
            r"\bseat\s*matrix\b",

        "allotment_list":
            r"\ballotment\b",

        "merit_list":
            r"\bmerit\s*list\b",

        "fee_structure":
            r"\bfee\s*structure\b|\bfee details\b",

        "government_order":
            r"\bgovernment order\b|\bg\.?\s*o\.?\s*(?:ms|rt)\b",

        "prospectus":
            r"\bprospectus\b",

        "brochure":
            r"\bbrochure\b",

        "counselling_schedule":
            r"\bcounselling schedule\b|\bcounseling schedule\b",

        "admission_notification":
            r"\badmission notification\b",

        "notification":
            r"\bnotification\b",
    }

    purpose = _first_match(text, purpose_patterns)

    if purpose:
        attrs["purpose"] = purpose

    # Institution identity.
    institutions = {
        "pims": r"\bpims\b",
        "smvmch": r"\bsmvmch\b",
        "svmcri": r"\bsvmcri\b",
        "jipmer": r"\bjipmer\b",
        "bpk": r"\bbpk\b|\bharathiyar palkalaikoodam\b",
    }

    found_institutions = {
        name
        for name, pattern in institutions.items()
        if re.search(pattern, text)
    }

    if found_institutions:
        attrs["institution"] = found_institutions

    # Candidate cohort.
    if re.search(r"\bother states?\b", text):
        attrs["cohort"] = "other-states"
    elif re.search(r"\bpuducherry\b|\bpondicherry\b", text):
        attrs["cohort"] = "puducherry"

    # Government order number.
    go_match = re.search(
        r"\bg\s*o\s*(?:ms|rt)?\s*(?:no\.?\s*)?(\d+)\b",
        text,
    )

    if go_match:
        attrs["government_order_number"] = go_match.group(1)

    # Stages.
    stages = {
        name
        for name, pattern in STAGE_PATTERNS.items()
        if re.search(pattern, text)
    }

    if stages:
        attrs["stage"] = stages

    return attrs


def identity_conflicts(doc: Document, other: Document) -> list[str]:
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

    mine = _protected_attributes(doc)
    theirs = _protected_attributes(other)

    scalar_keys = (
        "stream",
        "eligibility",
        "quota",
        "level",
        "round",
        "academic_year",
        "purpose",
        "cohort",
        "government_order_number",
    )

    set_keys = (
        "course",
        "category",
        "special_round",
        "calendar_years",
        "institution",
    )

    for key in scalar_keys:
        if (
            key in mine
            and key in theirs
            and mine[key] != theirs[key]
        ):
            conflicts.append(key)

    for key in set_keys:
        if (
            key in mine
            and key in theirs
            and mine[key].isdisjoint(theirs[key])
        ):
            conflicts.append(key)

    return conflicts


def _sort_key(doc: Document):
    return doc.id


def _identity_is_sufficient(doc: Document, other: Document) -> bool:
    """Require meaningful identity evidence beyond generic filenames."""

    if _is_utility_page(doc) or _is_utility_page(other):
        return False

    mine = _protected_attributes(doc)
    theirs = _protected_attributes(other)

    shared_tokens = _identity_tokens(doc) & _identity_tokens(other)

    if len(shared_tokens) < 2:
        return False

    meaningful = (
        "stream",
        "level",
        "course",
        "quota",
        "category",
        "round",
        "special_round",
        "academic_year",
        "calendar_years",
        "purpose",
        "institution",
        "cohort",
    )

    for key in meaningful:
        if key not in mine or key not in theirs:
            continue

        if mine[key] == theirs[key]:
            return True

        if (
            isinstance(mine[key], set)
            and isinstance(theirs[key], set)
            and not mine[key].isdisjoint(theirs[key])
        ):
            return True

    return False


def propose_relation(db: Session, doc: Document) -> None:
    """Suggest a relationship only with strong identity evidence."""

    if _is_utility_page(doc):
        return

    relation = detect_relation(_combined_text(doc))

    if relation == "none":
        return

    # Use the title for similarity when it is meaningful.
    # Placeholder titles use filename and URL identity instead.
    mine = _comparison_tokens(doc)

    if len(mine) < 2:
        return

    best = None
    best_score = 0.0

    candidates = db.scalars(
        select(Document).where(
            Document.category == doc.category,
            Document.id != doc.id,
        )
    )

    for other in candidates:
        if _sort_key(other) >= _sort_key(doc):
            continue

        if identity_conflicts(doc, other):
            continue

        if not _identity_is_sufficient(doc, other):
            continue

        theirs = _comparison_tokens(other)
        union = mine | theirs

        if not union:
            continue

        score = len(mine & theirs) / len(union)

        if score > best_score:
            best = other
            best_score = score

    if (
        best is not None
        and best_score >= 0.80
        and not doc.relation_approved
    ):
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
    """Apply a relationship only after administrator approval."""

    if _is_utility_page(doc):
        raise ValueError(
            "Utility pages cannot be approved as document revisions"
        )

    if not doc.related_to_id:
        raise ValueError("Cannot approve without a target document")

    if doc.relation not in {
        "supersedes",
        "amends",
        "corrects",
    }:
        raise ValueError("Invalid relationship type")

    previous = db.get(Document, doc.related_to_id)

    if previous is None or previous.id == doc.id:
        raise ValueError("Invalid target document")

    if _is_utility_page(previous):
        raise ValueError(
            "Utility pages cannot be approved as document revisions"
        )

    conflicts = identity_conflicts(doc, previous)

    if conflicts:
        raise ValueError(
            "Documents have conflicting identity attributes: "
            + ", ".join(conflicts)
        )

    if not _identity_is_sufficient(doc, previous):
        raise ValueError(
            "Insufficient matching identity evidence for approval"
        )

    doc.relation_approved = True
    doc.needs_review = False

    if doc.relation == "supersedes":
        previous.lifecycle = "superseded"
