# CENTAC AI – Student Assistance Chatbot

A FastAPI-based CENTAC admission assistant with a public student chat, a separate staff-only admin console, a website crawler, document/OCR processing, hybrid retrieval, version review, and an embeddable widget.

## Important: what is included

- Existing knowledge base snapshot: 189 document records and 3,735 extracted chunks from the supplied project archive.
- Original downloaded files are retained under `data/files/`.
- Local SQLite database is retained, but bundled administrator accounts and chat history have been removed. Create your own admin credentials in `.env`.
- No `.env` containing private keys/passwords and no virtual environment are included. Never commit your real `.env`.

## Windows 11 – run locally

1. Install Python 3.12 or 3.13.
2. Install Tesseract OCR (Windows installer) and add its install folder to PATH. For Tamil OCR, also install the Tamil language data.
3. Open PowerShell in this project folder:

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
Copy-Item .env.example .env
```

4. Edit `.env` and set a unique admin email/password (at least 12 characters), a random `SECRET_KEY`, and your model settings. For local Ollama:

```dotenv
LLM_PROVIDER=ollama
LLM_MODEL=qwen2.5-coder:7b
LLM_BASE_URL=http://localhost:11434/v1
```

Use a general instruction-following model for student-facing answers rather than a code-specialist model if available. The model must still answer only from retrieved CENTAC evidence.

5. Start the student interface:

```powershell
.\run_student.bat
```

Open `http://127.0.0.1:8000`.

6. In a second PowerShell window, start the admin interface:

```powershell
.\run_admin.bat
```

Open `http://127.0.0.1:8001`. Sign in using the admin credentials from `.env`.

7. Run the initial website synchronization from the admin dashboard. Review documents marked **Needs review**, especially OCR and version conflicts.

## Website discovery coverage

Default crawler seeds include the official home page, year/course archive, UG NEET page, and UG Non-NEET page. It follows approved internal CENTAC links and supported Google Drive document links discovered on those pages. The default crawl page limit is 500 and `CRAWL_MAX_DOCS=0` means process all discovered documents rather than selecting a small sample.

You can change `CRAWL_START_URLS`, `CRAWL_MAX_PAGES`, and `CRAWL_MAX_DOCS` in `.env`. The crawler is intentionally restricted to the official CENTAC hosts for HTML pages; Drive files are downloaded only through its explicit safe allowlist. Respect site access rules and do not crawl private dashboards or login-only records.

A successful sync is not proof that every item on the website has been captured. Check the admin sync log, compare discovered resources with each course section/archive, and inspect failed downloads and documents needing review. Dynamic pages, search-only archive records, CAPTCHA/login pages, and resources not linked from the configured seeds may need a dedicated connector or manual admin upload.


## Full CENTAC website ingestion (important)

The supplied database snapshot is only a starting point (189 document records); it is not a claim that the live site has been fully ingested. To build the live knowledge base:

1. Install all requirements, including `xlrd` for legacy Excel `.xls` files.
2. Install Tesseract OCR and the required language packs.
3. Set `CRAWL_MAX_PAGES=5000` and `CRAWL_MAX_DOCS=0` in `.env`. Keep the approved CENTAC start URLs.
4. Start the student/admin apps only after configuring the `.env` secrets.
5. Run `RUN_FULL_CENTAC_SYNC.bat` for a full discovery/download/extraction/indexing pass. Keep the computer and internet connection on until it finishes.
6. Read the generated console report and the Admin > Sync history log. Do not treat a document as fully read unless it has extracted chunks and a successful processing status.
7. Review every failed, empty, OCR-low-quality, password-protected, and version-conflict document. Upload any approved document the crawler could not fetch.
8. Repeat synchronization after the first run to catch links discovered on newly visited pages; configure the scheduled daily sync for future changes.

A crawl cannot truthfully promise exactly 1,000 files before it runs. The official archive and course pages expose many resources, including Google Drive links, but some items may be dynamically loaded, inaccessible, duplicated, unlinked, or require login. The audit report is the evidence of actual coverage.

## Accuracy and admission-data safeguards

- Answers are based on retrieved indexed passages, not model memory.
- The assistant should abstain when supporting evidence is missing.
- Source title, page number and official source URL are shown with answers where available.
- Changed documents are proposed as related versions; staff must approve relationships before older records are marked superseded.
- A title/listing date is preferred over dates buried in PDF body text, which may refer to old government orders or footer dates.
- Low-quality OCR and unreadable documents require staff review.
- Tables are extracted heuristically. Verify seat matrices, merit lists, fee tables and allotment tables before public launch.
- The current default retrieval includes keyword/BM25 and domain synonyms. For stronger multilingual semantic search, configure and test an embedding model; do not assume embeddings are enabled merely because a vector database is mentioned in the architecture.

## Run tests

```powershell
pytest -q
```

The supplied test suite exercises upload validation, question answering, citations, follow-up context, version conflicts, prompt-injection handling, admin separation, and health/security headers. Tests must be run on the target machine after installing requirements. If a dependency is missing, install it from `requirements.txt` before treating the test result as meaningful.

## Production deployment

Use PostgreSQL, HTTPS, a strong random `SECRET_KEY`, restricted admin access, secure backups, and exactly one scheduled sync worker. Review `docker-compose.yml` and `.env.example` before deployment. Do not expose the admin app publicly without network restrictions and CENTAC authorization.

## Official website integration – only after approval

The widget can be embedded on approved CENTAC pages:

```html
<script src="https://YOUR-APP-HOST/widget/centac-widget.js"
        data-api="https://YOUR-APP-HOST" defer></script>
```

Replace `YOUR-APP-HOST` with the approved production host. Configure `ALLOWED_ORIGINS` for the official CENTAC domain(s), use HTTPS, and obtain written approval before adding the script to the official website.

## Known limitations before public launch

- OCR depends on the Tesseract executable and installed language packs. Every PDF page with little/no extractable text is now attempted; there is no 12-page OCR cap. If OCR is unavailable or low-confidence, the document is marked for administrator review rather than being treated as fully read.
- Table extraction is heuristic and needs document-by-document validation.
- Website crawling cannot guarantee access to every dynamic, hidden, login-protected, or unlinked resource.
- Current local database snapshot is not proof of complete website coverage; run a full sync and audit missing links.
- Embedding-based semantic search must be explicitly configured and tested; otherwise keyword retrieval is used.
- Email alerts and production monitoring require external configuration.
- The chatbot must not access private student dashboards or expose personal candidate records without a separately authorized and privacy-reviewed integration.


## Clean-start full CENTAC ingestion (recommended for the first complete rebuild)

Use `RESET_AND_FULL_INGEST_CENTAC.bat` when you want to rebuild the knowledge base from an empty state. Before running it, close the student app, admin app, and synchronization worker. The script requires you to type `RESET CENTAC KNOWLEDGE BASE` as an explicit confirmation.

What it does:
1. Creates a timestamped backup under `data/backups/` containing the current SQLite database and downloaded source files.
2. Clears document records, extracted chunks, previous sync history, student chat logs, and the active knowledge-base version. Administrator accounts are preserved.
3. Starts a new full crawl using the configured `CRAWL_START_URLS`, `CRAWL_MAX_PAGES`, and `CRAWL_MAX_DOCS` settings. `CRAWL_MAX_DOCS=0` means no configured document-count cap.
4. Prints a coverage report including discovered links, downloaded documents, extracted chunks, processing failures, and items needing review.
5. Restores the previous database and source files if the website cannot be reached or the crawl discovers/downloads no documents.

**Important:** The backup is retained and is not automatically deleted. The automatic clean-start backup/restore script currently supports file-based SQLite databases. If you change `DATABASE_URL` to PostgreSQL, take a `pg_dump` backup and use a separately reviewed PostgreSQL reset procedure; this script will stop rather than risk an unbacked reset. A successful crawl report does not prove every public resource was discovered: review inaccessible links, failed downloads, OCR quality, and pages outside the configured crawler scope before launch.

After the first clean ingestion, use `RUN_FULL_CENTAC_SYNC.bat` for ordinary incremental updates. Keep exactly one `run_sync_worker.bat` process running for scheduled daily synchronization.
