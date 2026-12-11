"""Polite, domain-restricted crawler. Only hosts in CRAWL_HOSTS are ever crawled (SSRF-safe, redirects re-validated).
Google Drive file links discovered on official pages are downloaded safely via their direct export endpoint."""
import logging, re, time
from urllib.parse import parse_qs, unquote, urljoin, urlparse, urldefrag
from urllib.robotparser import RobotFileParser
import httpx
from bs4 import BeautifulSoup
from .config import settings

log = logging.getLogger("centac.crawler")
DOC_EXT = (".pdf", ".docx", ".xlsx", ".xls", ".csv", ".txt")
UA = "CENTAC-AI-Assistant/1.0 (+official admissions assistant)"
_DRIVE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{15,}$")
_DRIVE_FILE_RE = re.compile(r"^/file/d/([A-Za-z0-9_-]{15,})(?:/|$)")
_DRIVE_HOSTS = {"drive.google.com", "drive.usercontent.google.com", "docs.google.com"}
LINK_TITLES: dict = {}

def allowed(url: str) -> bool:
    p = urlparse(url)
    return p.scheme in ("http", "https") and (p.hostname or "").lower() in settings.crawl_hosts

def drive_file_id(url: str) -> str | None:
    """Extract a Google Drive file ID from a share/open/uc URL, or return None."""
    p = urlparse(url)
    host = (p.hostname or "").lower()
    if p.scheme not in ("http", "https") or host not in ("drive.google.com", "docs.google.com"):
        return None
    m = _DRIVE_FILE_RE.match(p.path)
    if m:
        return m.group(1)
    if p.path in ("/open", "/uc"):
        fid = (parse_qs(p.query).get("id") or [""])[0]
        if _DRIVE_ID_RE.match(fid):
            return fid
    return None

def _drive_host_allowed(url: str) -> bool:
    p = urlparse(url)
    host = (p.hostname or "").lower()
    return p.scheme == "https" and (host in _DRIVE_HOSTS or host.endswith(".googleusercontent.com"))

def _filename_from_cd(cd: str) -> str:
    m = re.search(r"filename\*\s*=\s*UTF-8''([^;]+)", cd, re.I)
    if m:
        return unquote(m.group(1)).strip().strip('"')
    m = re.search(r'filename\s*=\s*"([^"]+)"', cd, re.I) or re.search(r"filename\s*=\s*([^;\s]+)", cd, re.I)
    return m.group(1).strip() if m else ""

def _doc_bucket(title: str, url: str) -> tuple[int, str]:
    t = f"{title} {url}".lower()
    is_2026 = 1 if "2026" in t else 0
    if any(k in t for k in ("fee", "tuition")):
        return is_2026, "fee"
    if any(k in t for k in ("brochure", "prospectus", "information bulletin", "eligibility criteria")):
        return is_2026, "brochure"
    if any(k in t for k in ("seat matrix", "vacanc", "schedule", "counselling", "counseling", "g.o.")):
        return is_2026, "schedule"
    if any(k in t for k in ("notice", "notification", "extension", "last date", "revised")):
        return is_2026, "notice"
    return is_2026, "list"

def _doc_course(title: str, url: str) -> str:
    t = f"{title} {url}".lower()
    if any(k in t for k in ("b.arch", "barch", "architecture")):
        return "b_arch"
    if any(k in t for k in ("b.tech", "btech", "lateral entry")):
        return "b_tech"
    if any(k in t for k in ("fine arts", "b.f.a", "bharathiyar")):
        return "fine_arts"
    if any(k in t for k in ("pg dental", "pg-dental", "m.d.s", "mds")):
        return "pg_dental"
    if any(k in t for k in ("pg medical", "pg-medical", "m.d./m.s", "pg neet")):
        return "pg_medical"
    if any(k in t for k in ("ug neet", "ug-neet", "mbbs", "bds", "bams", "ayush")):
        return "ug_neet"
    if any(k in t for k in ("ug non-neet", "non-neet", "b.v.sc", "nursing", "b.pharm", "b.sc", "paramedical", "arts", "law", "llb")):
        return "ug_non_neet"
    return "general"

def _select_docs(candidates: list, limit: int) -> list:
    """Round-robin across courses and document categories (2026 first) so every course and doc type is covered."""
    cat_rank = {"fee": 5, "brochure": 4, "schedule": 3, "notice": 2, "list": 1}
    courses = ["b_arch", "b_tech", "fine_arts", "ug_non_neet", "ug_neet", "pg_dental", "pg_medical", "general"]
    by_course = {c: {b: [] for b in cat_rank} for c in courses}
    for item in candidates:
        c = _doc_course(item[3], item[0])
        is_2026, b = _doc_bucket(item[3], item[0])
        by_course[c][b].append((is_2026, item))
    course_queues = {}
    for c in courses:
        for b in cat_rank:
            by_course[c][b].sort(key=lambda x: x[0], reverse=True)
        q = []
        while any(by_course[c].values()):
            for b in ("fee", "brochure", "schedule", "notice", "list"):
                if by_course[c][b]:
                    q.append(by_course[c][b].pop(0)[1])
        course_queues[c] = q
    out = []
    while len(out) < limit and any(course_queues.values()):
        for c in courses:
            if course_queues[c]:
                out.append(course_queues[c].pop(0))
                if len(out) >= limit:
                    break
    return out

class Fetcher:
    def __init__(self):
        self.client = httpx.Client(headers={"User-Agent": UA}, timeout=30, follow_redirects=False)
        self.robots = {}

    def ok_by_robots(self, url):
        host = urlparse(url).netloc
        if host not in self.robots:
            rp = RobotFileParser()
            try:
                r = self.client.get(f"{urlparse(url).scheme}://{host}/robots.txt")
                rp.parse(r.text.splitlines() if r.status_code == 200 else [])
            except Exception:
                rp.parse([])
            self.robots[host] = rp
        return self.robots[host].can_fetch(UA, url)

    def get(self, url, max_bytes, hops=5, allow_drive=False):
        for _ in range(hops):
            if not (allowed(url) or (allow_drive and _drive_host_allowed(url))):
                raise ValueError(f"blocked host: {url}")
            with self.client.stream("GET", url) as r:
                if r.status_code in (301, 302, 303, 307, 308):
                    url = urljoin(url, r.headers.get("location", ""))
                    continue
                r.raise_for_status()
                buf = bytearray()
                for part in r.iter_bytes():
                    buf += part
                    if len(buf) > max_bytes:
                        raise ValueError("download exceeds size limit")
                cd = r.headers.get("content-disposition", "")
                return bytes(buf), r.headers.get("content-type", ""), str(r.url), cd
        raise ValueError("too many redirects")

def _download_doc(f: Fetcher, doc_entry: tuple, max_bytes: int, on_document, stats: dict):
    source_url, fetch_url, is_drive, title = doc_entry
    try:
        data, ctype, final, cd = f.get(fetch_url, max_bytes, allow_drive=is_drive)
    except Exception as e:
        stats["failed"] += 1
        stats["errors"].append(f"{source_url}: {e}"[:200])
        return
    if is_drive and "html" in ctype.lower() and not data.startswith(b"%PDF"):
        # Google Drive virus-scan warning or private file page — do not ingest HTML error as a document
        stats["errors"].append(f"{source_url}: skipped non-document Drive response ({ctype})"[:200])
        return
    name = _filename_from_cd(cd) or urlparse(final).path.rsplit("/", 1)[-1] or ""
    if not name or name in ("uc", "download", "view"):
        slug = re.sub(r"[^A-Za-z0-9._-]+", "_", title).strip("_")[:80] or "document"
        name = f"{slug}.pdf"
    if "." not in name:
        name += ".pdf"
    stats["found"] += 1
    try:
        on_document(source_url, data, name, title)
    except Exception as e:
        stats["failed"] += 1
        stats["errors"].append(f"{source_url}: {e}"[:200])

def crawl(on_document, on_page=None, delay=0.5):
    """Discover pages & documents. on_document(url, data, filename, title) / on_page(url, html_bytes).
    Returns stats dict. Raises nothing for per-URL failures; they are counted."""
    f = Fetcher()
    max_bytes = settings.max_download_mb * 1024 * 1024
    queue, seen, docs_seen, doc_candidates = list(settings.crawl_start_urls), set(), set(), []
    stats = {"pages": 0, "found": 0, "discovered_documents": 0, "failed": 0, "errors": []}
    while queue and stats["pages"] < settings.crawl_max_pages:
        url = urldefrag(queue.pop(0))[0]
        if url in seen or not allowed(url):
            continue
        seen.add(url)
        if not f.ok_by_robots(url):
            continue
        try:
            data, ctype, final, cd = f.get(url, max_bytes)
        except Exception as e:
            stats["failed"] += 1
            stats["errors"].append(f"{url}: {e}"[:200])
            continue
        time.sleep(delay)
        low = final.lower().split("?")[0]
        if low.endswith(DOC_EXT) or "pdf" in ctype.lower():
            stats["found"] += 1
            docs_seen.add(final)
            name = _filename_from_cd(cd) or urlparse(final).path.rsplit("/", 1)[-1] or "document.pdf"
            if "." not in name:
                name += ".pdf"
            try:
                on_document(final, data, name, LINK_TITLES.get(final, ""))
            except Exception as e:
                stats["failed"] += 1
                stats["errors"].append(f"{final}: {e}"[:200])
            continue
        if "html" not in ctype.lower():
            continue
        stats["pages"] += 1
        soup = BeautifulSoup(data, "html.parser")
        if on_page:
            try:
                on_page(final, data)
            except Exception as e:
                stats["errors"].append(f"page {final}: {e}"[:200])
        for a in soup.find_all("a", href=True):
            link = urldefrag(urljoin(final, a["href"]))[0]
            link_text = a.get_text(" ", strip=True)
            fid = drive_file_id(link)
            if fid:
                canon = f"https://drive.google.com/file/d/{fid}/view"
                if canon not in docs_seen:
                    docs_seen.add(canon)
                    LINK_TITLES[canon] = link_text
                    doc_candidates.append((canon, f"https://drive.google.com/uc?export=download&id={fid}", True, link_text))
                continue
            if not allowed(link) or link in seen:
                continue
            if link.lower().split("?")[0].endswith(DOC_EXT):
                if link not in docs_seen:
                    docs_seen.add(link)
                    LINK_TITLES[link] = link_text
                    doc_candidates.append((link, link, False, link_text))
            else:
                if "archive" in link.lower():
                    queue.append(link)
                else:
                    queue.insert(0, link) if len(queue) < 20 else queue.append(link)
    # Download every discovered document by default. A positive CRAWL_MAX_DOCS is
    # an explicit operator-imposed cap, never an implicit sampling limit.
    stats["discovered_documents"] = len(doc_candidates)
    limit = settings.crawl_max_docs if settings.crawl_max_docs > 0 else len(doc_candidates)
    for entry in _select_docs(doc_candidates, limit):
        _download_doc(f, entry, max_bytes, on_document, stats)
        time.sleep(delay)
    return stats
