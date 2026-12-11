"""Document processing: PDF (text+OCR+tables), DOCX, XLSX/XLS(CSV), CSV, HTML, TXT -> page-wise chunks."""
import csv, io, logging, re
from dataclasses import dataclass, field

log = logging.getLogger("centac.processing")

@dataclass
class Piece:
    page_no: int
    text: str
    is_table: bool = False
    section: str = ""

@dataclass
class Extracted:
    pieces: list = field(default_factory=list)
    page_count: int = 0
    ocr_pages: int = 0
    low_quality_pages: int = 0
    title: str = ""
    full_text: str = ""

ALLOWED_EXT = {"pdf", "docx", "xlsx", "xls", "csv", "txt", "html", "htm"}
MAGIC = {"pdf": b"%PDF", "docx": b"PK", "xlsx": b"PK"}

def validate_file(name: str, data: bytes, max_mb: int):
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if ext not in ALLOWED_EXT:
        raise ValueError(f"File type .{ext} not allowed")
    if len(data) > max_mb * 1024 * 1024:
        raise ValueError("File too large")
    if not data:
        raise ValueError("Empty file")
    m = MAGIC.get(ext)
    if m and not data.startswith(m):
        raise ValueError("File content does not match its extension")
    if ext in ("txt", "csv", "html", "htm") and b"\x00" in data[:2048]:
        raise ValueError("Binary content in text file")
    return ext

def split_text(text: str, page_no: int, size: int = 900, overlap: int = 150, section: str = ""):
    text = re.sub(r"[ \t]+", " ", text).strip()
    if not text:
        return []
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n(?=[A-Z0-9][^\n]{0,80}\n)", text) if p.strip()]
    out, buf = [], ""
    for p in paras:
        if len(buf) + len(p) + 1 <= size:
            buf = f"{buf}\n{p}".strip()
        else:
            if buf:
                out.append(buf)
            while len(p) > size:  # hard split very long paragraphs
                cut = p.rfind(". ", 0, size)
                cut = cut + 1 if cut > size // 2 else size
                out.append(p[:cut].strip())
                p = p[max(cut - overlap, 0):].strip() if cut - overlap > 0 else p[cut:].strip()
            buf = p
    if buf:
        out.append(buf)
    return [Piece(page_no, t, False, section) for t in out if t.strip()]

def _table_to_text(rows) -> str:
    rows = [[(c or "").replace("\n", " ").strip() for c in r] for r in rows if r and any(c for c in r)]
    if not rows:
        return ""
    header = rows[0]
    lines = [" | ".join(header)]
    for r in rows[1:]:
        # row-wise key:value form makes each row independently retrievable
        lines.append("; ".join(f"{h}: {v}" for h, v in zip(header, r) if v) or " | ".join(r))
    return "\n".join(lines)

def _chunk_table(text, page_no, max_rows=10):
    lines = text.split("\n")
    head, body = lines[0], lines[1:]
    if len(body) <= max_rows:
        return [Piece(page_no, text, True, "table")]
    return [Piece(page_no, head + "\n" + "\n".join(body[i:i + max_rows]), True, "table")
            for i in range(0, len(body), max_rows)]

def extract_pdf(data: bytes, ocr_min_conf: float = 60) -> Extracted:
    import fitz
    ex = Extracted()
    doc = fitz.open(stream=data, filetype="pdf")
    if doc.is_encrypted:
        raise ValueError("PDF is password protected")
    ex.page_count = len(doc)
    ex.title = (doc.metadata or {}).get("title", "") or ""
    texts = []
    # Do not cap OCR pages: every scanned page must be attempted. A cap silently
    # leaves later pages unread, which is unacceptable for admission documents.
    for i, page in enumerate(doc, 1):
        text = page.get_text("text") or ""
        if len(text.strip()) < 40:  # scanned / image page; OCR every such page
            t, conf = _ocr_page(page)
            if t:
                text = t
                ex.ocr_pages += 1
                if conf is not None and conf < ocr_min_conf:
                    ex.low_quality_pages += 1
            elif len(page.get_images()) > 0:
                ex.low_quality_pages += 1  # image page we could not read
        table_text_blocks = []
        try:
            for tb in page.find_tables().tables:
                tt = _table_to_text(tb.extract())
                if tt:
                    table_text_blocks.append(tt)
        except Exception as e:  # table detection is best-effort
            log.debug("table detect failed p%s: %s", i, e)
        texts.append(text)
        ex.pieces += split_text(text, i)
        for tt in table_text_blocks:
            ex.pieces += _chunk_table(tt, i)
    ex.full_text = "\n".join(texts)
    return ex

def _ocr_page(page):
    png = None
    try:
        import pytesseract
        from PIL import Image
        pix = page.get_pixmap(dpi=200)
        png = pix.tobytes("png")
        img = Image.open(io.BytesIO(png))
        d = pytesseract.image_to_data(img, lang="eng", output_type=pytesseract.Output.DICT)
        words = [(w, float(c)) for w, c in zip(d["text"], d["conf"]) if w.strip() and float(c) >= 0]
        if words:
            text = pytesseract.image_to_string(img, lang="eng")
            if text.strip():
                return text, sum(c for _, c in words) / len(words)
    except Exception as e:
        log.debug("Tesseract OCR unavailable/failed: %s", e)
    try:
        from . import llm
        if png is None:
            png = page.get_pixmap(dpi=200).tobytes("png")
        text = llm.ocr_image(png)
        if text:
            return text, 85.0
    except Exception as e:
        log.warning("OCR fallback failed: %s", e)
    return "", None

def extract_docx(data: bytes) -> Extracted:
    import docx
    d = docx.Document(io.BytesIO(data))
    ex = Extracted(page_count=1)
    paras = [p.text for p in d.paragraphs if p.text.strip()]
    ex.title = paras[0][:200] if paras else ""
    ex.full_text = "\n\n".join(paras)
    ex.pieces += split_text(ex.full_text, 1)
    for t in d.tables:
        tt = _table_to_text([[c.text for c in r.cells] for r in t.rows])
        if tt:
            ex.pieces += _chunk_table(tt, 1)
    return ex

def extract_xlsx(data: bytes) -> Extracted:
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    ex = Extracted(page_count=len(wb.sheetnames))
    for i, ws in enumerate(wb.worksheets, 1):
        rows = [[("" if c is None else str(c)) for c in r] for r in ws.iter_rows(values_only=True)]
        tt = _table_to_text(rows)
        if tt:
            ex.full_text += f"\n{ws.title}\n{tt}"
            for p in _chunk_table(tt, i):
                p.section = ws.title
                ex.pieces.append(p)
    ex.title = wb.sheetnames[0] if wb.sheetnames else ""
    return ex

def extract_xls(data: bytes) -> Extracted:
    """Read legacy .xls workbooks instead of silently rejecting a discovered file."""
    import xlrd
    book = xlrd.open_workbook(file_contents=data)
    ex = Extracted(page_count=book.nsheets)
    for i in range(book.nsheets):
        sheet = book.sheet_by_index(i)
        rows = [[("" if sheet.cell_value(r, c) is None else str(sheet.cell_value(r, c)))
                 for c in range(sheet.ncols)] for r in range(sheet.nrows)]
        tt = _table_to_text(rows)
        if tt:
            ex.full_text += f"\n{sheet.name}\n{tt}"
            for piece in _chunk_table(tt, i + 1):
                piece.section = sheet.name
                ex.pieces.append(piece)
    ex.title = book.sheet_names()[0] if book.nsheets else ""
    return ex


def extract_csv(data: bytes) -> Extracted:
    text = data.decode("utf-8", errors="replace")
    rows = list(csv.reader(io.StringIO(text)))
    tt = _table_to_text(rows)
    return Extracted(pieces=_chunk_table(tt, 1) if tt else [], page_count=1, full_text=tt)

def extract_html(data: bytes) -> Extracted:
    from bs4 import BeautifulSoup
    soup = BeautifulSoup(data, "html.parser")
    for t in soup(["script", "style", "nav", "header", "footer", "aside", "noscript", "form"]):
        t.decompose()
    ex = Extracted(page_count=1, title=(soup.title.string.strip() if soup.title and soup.title.string else ""))
    for tb in soup.find_all("table"):
        rows = [[c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])] for tr in tb.find_all("tr")]
        tt = _table_to_text(rows)
        if tt:
            ex.pieces += _chunk_table(tt, 1)
        tb.decompose()
    text = soup.get_text("\n", strip=True)
    ex.full_text = text
    ex.pieces = split_text(text, 1) + ex.pieces
    return ex

def extract_txt(data: bytes) -> Extracted:
    text = data.decode("utf-8", errors="replace")
    return Extracted(pieces=split_text(text, 1), page_count=1, full_text=text, title=text.strip().split("\n")[0][:200])

def extract(ext: str, data: bytes, ocr_min_conf: float = 60) -> Extracted:
    if ext == "pdf": return extract_pdf(data, ocr_min_conf)
    if ext == "docx": return extract_docx(data)
    if ext in ("xlsx",): return extract_xlsx(data)
    if ext == "xls": return extract_xls(data)
    if ext == "csv": return extract_csv(data)
    if ext in ("html", "htm"): return extract_html(data)
    if ext == "txt": return extract_txt(data)
    raise ValueError(f"Unsupported type {ext}")
