
import re
from datetime import date


# More specific document types must be checked before general keywords.
# Keep these category names compatible with retrieval.py and main.py.
RULES = [
    (
        "Allotment Results",
        r"\ballot(?:ment|ments|ted)?\b"
        r"|\badmitted\s+(?:candidates?|students?|list)\b"
        r"|\bseat\s+allotted\b",
    ),
    (
        "Merit Lists",
        r"\bmerit\s+list\b"
	r"|\brank\s+list\b"
	r"|\bselection\s+list\b"
	r"|\bprovisional\s+merit\b"
	r"|\beligible\s+(?:candidates?\s+)?list\b"
    ),
    (
        "Seat Matrices",
        r"\bseat\s+matrix\b"
        r"|\bseat\s+position\b"
        r"|\bseat\s+availability\b"
        r"|\bvacanc(?:y|ies)\b"
        r"|\bvacant\s+seats?\b"
        r"|\bintake\b",
    ),
    (
        "Government Orders",
        r"\bg\.?\s*o\.?\s*(?:ms\.?)?\s*(?:no\.?)?\b"
        r"|\bgovernment\s+orders?\b"
        r"|\bcorrigendum\s+to\s+government\b"
        r"|\bcircular\b"
        r"|\boffice\s+memorandum\b",
    ),
    (
        "Fee Structures",
        r"\bfee\s+structure\b"
        r"|\btuition\s+fee\b"
        r"|\bfees?\b",
    ),
    (
        "Prospectuses",
        r"\bprospectus\b"
        r"|\bbrochure\b"
        r"|\binformation\s+bulletin\b"
        r"|\bhandbook\b",
    ),
    (
        "Eligibility Criteria",
	r"\beligibility\s+(?:criteria|conditions|requirements)\b"
	r"|\bminimum\s+eligibility\b"
	r"|\bqualification\s+(?:criteria|requirements)\b"
	r"|\bnativity\s+requirements?\b"
	r"|\bdomicile\s+requirements?\b"
    ),
    (
        "Reservation Rules",
        r"\breservation\b"
        r"|\broster\b"
        r"|\bcommunal\b"
        r"|\bquota\b"
        r"|\bews\b"
        r"|\bpwd\b",
    ),
    (
        "Counselling Schedules",
        r"\bcounsel(?:l)?ing\b"
        r"|\bschedule\b"
        r"|\bchoice\s+filling\b"
        r"|\boption\s+entry\b"
        r"|\bweb\s+options?\b"
        r"|\breporting\s+date\b"
        r"|\bpreference\s+date\b",
    ),
    (
        "Admission Notifications",
        r"\bnotification\b"
        r"|\bnotice\b"
        r"|\badmission\s+announcement\b"
        r"|\bapplication\s+form\b",
    ),
    (
        "Important Announcements",
        r"\bannouncement\b"
        r"|\bpress\s+release\b"
        r"|\bimportant\s+information\b",
    ),
]


def _match_category(value: str) -> str | None:
    value = (value or "").lower()

    for category, pattern in RULES:
        if re.search(pattern, value, re.IGNORECASE):
            return category

    return None


def classify(title: str, text: str = "") -> str:
    """
    Classify using the document title first.
    Use the beginning of extracted text only when the title is inconclusive.
    """

    category = _match_category(title)

    if category:
        return category

    category = _match_category((text or "")[:5000])

    return category or "Other Admission Documents"


_MONTHS = {
    month: index
    for index, month in enumerate(
        [
            "jan", "feb", "mar", "apr", "may", "jun",
            "jul", "aug", "sep", "oct", "nov", "dec"
        ],
        1,
    )
}


def find_date(text: str) -> str | None:
    """
    Best-effort date extraction.
    Returns ISO format YYYY-MM-DD or None.
    """

    head = (text or "")[:2500]

    # YYYY-MM-DD
    for match in re.finditer(
        r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b",
        head,
    ):
        year, month, day = map(int, match.groups())

        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue

    # DD/MM/YYYY, DD-MM-YYYY, DD.MM.YYYY
    for match in re.finditer(
        r"\b(\d{1,2})[./-](\d{1,2})[./-](\d{4})\b",
        head,
    ):
        day, month, year = map(int, match.groups())

        try:
            return date(year, month, day).isoformat()
        except ValueError:
            continue

    # 5th June 2026
    for match in re.finditer(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+"
        r"([A-Za-z]{3,9})\.?,?\s+(\d{4})\b",
        head,
        re.IGNORECASE,
    ):
        day = int(match.group(1))
        month_name = match.group(2)[:3].lower()
        year = int(match.group(3))

        if month_name in _MONTHS:
            try:
                return date(
                    year,
                    _MONTHS[month_name],
                    day,
                ).isoformat()
            except ValueError:
                continue

    return None
