"""Provider-agnostic LLM client. Switch providers with env vars only (see .env.example)."""
import base64, logging
import httpx
from .config import settings

log = logging.getLogger("centac.llm")
DEFAULT_MODEL = {"anthropic": "claude-sonnet-4-6", "openai": "gpt-4o-mini", "gemini": "gemini-2.5-flash", "ollama": "llama3.1"}
DEFAULT_BASE = {"openai": "https://api.openai.com/v1", "ollama": "http://localhost:11434/v1",
                "gemini": "https://generativelanguage.googleapis.com/v1beta"}

def resolve() -> dict | None:
    """Return active LLM config or None (=> extractive mode)."""
    prov, key = settings.llm_provider, settings.llm_api_key
    if prov in ("none", "off", "false"):
        return None
    if not prov:
        if key.startswith("sk-ant-"): prov = "anthropic"
        elif key.startswith(("AIza", "AQ.")): prov = "gemini"
        elif key.startswith("sk-"): prov = "openai"
        else: return None
    if prov not in DEFAULT_MODEL:
        log.error("Unknown LLM_PROVIDER %r", prov); return None
    if prov != "ollama" and not key and not (prov == "openai" and settings.llm_base_url):
        return None
    return {"provider": prov, "key": key, "model": settings.llm_model or DEFAULT_MODEL[prov],
            "base": settings.llm_base_url or DEFAULT_BASE.get(prov, "")}

def build_request(cfg: dict, system: str, messages: list):
    p, key, model, base = cfg["provider"], cfg["key"], cfg["model"], cfg["base"]
    if p == "anthropic":
        return ("https://api.anthropic.com/v1/messages",
                {"x-api-key": key, "anthropic-version": "2023-06-01"},
                {"model": model, "max_tokens": 700, "temperature": 0, "system": system, "messages": messages})
    if p in ("openai", "ollama"):
        h = {"Authorization": f"Bearer {key}"} if key else {}
        return (f"{base}/chat/completions", h,
                {"model": model, "temperature": 0, "max_tokens": 700,
                 "messages": [{"role": "system", "content": system}] + messages})
    if p == "gemini":  # base may be the Gemini API or Vertex AI express endpoint
        return (f"{base}/models/{model}:generateContent", {"x-goog-api-key": key},
                {"systemInstruction": {"parts": [{"text": system}]},
                 "contents": [{"role": "model" if m["role"] == "assistant" else "user", "parts": [{"text": m["content"]}]} for m in messages],
                 "generationConfig": {"temperature": 0, "maxOutputTokens": 700}})
    raise ValueError(p)

def parse_response(provider: str, data: dict) -> str:
    if provider == "anthropic":
        return "".join(b.get("text", "") for b in data["content"]).strip()
    if provider in ("openai", "ollama"):
        return (data["choices"][0]["message"]["content"] or "").strip()
    if provider == "gemini":
        parts = (data.get("candidates") or [{}])[0].get("content", {}).get("parts", [])
        return "".join(part.get("text", "") for part in parts).strip()
    raise ValueError(provider)

def generate(system: str, messages: list) -> str | None:
    cfg = resolve()
    if not cfg:
        return None
    try:
        url, headers, body = build_request(cfg, system, messages)
        timeout = max(settings.llm_timeout, 120) if cfg["provider"] == "ollama" else settings.llm_timeout
        r = httpx.post(url, headers=headers, json=body, timeout=timeout)
        r.raise_for_status()
        return parse_response(cfg["provider"], r.json()) or None
    except Exception as e:  # never leak key; httpx errors do not include headers
        log.error("LLM call failed (%s): %s", cfg["provider"], type(e).__name__ + " " + str(e)[:200])
        return None

_OCR_PROMPT = (
    "Transcribe ALL text and tables from this scanned document page verbatim and completely. "
    "Format tables cleanly with | separators; if a table cell spans multiple rows, note the value for each row. "
    "Do not summarize, translate, or invent any numbers, dates, or text."
)

def ocr_image(png_bytes: bytes) -> str | None:
    """Fallback OCR via multimodal LLM when Tesseract is unavailable or fails."""
    cfg = resolve()
    if not cfg or cfg["provider"] == "ollama":
        return None
    b64 = base64.b64encode(png_bytes).decode("ascii")
    p, key, model, base = cfg["provider"], cfg["key"], cfg["model"], cfg["base"]
    if p == "gemini":
        url = f"{base}/models/{model}:generateContent"
        headers = {"x-goog-api-key": key}
        body = {
            "contents": [{"role": "user", "parts": [
                {"text": _OCR_PROMPT},
                {"inlineData": {"mimeType": "image/png", "data": b64}},
            ]}],
            "generationConfig": {"temperature": 0, "maxOutputTokens": 2500},
        }
    elif p == "anthropic":
        url = "https://api.anthropic.com/v1/messages"
        headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        body = {
            "model": model, "max_tokens": 2500, "temperature": 0,
            "messages": [{"role": "user", "content": [
                {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": b64}},
                {"type": "text", "text": _OCR_PROMPT},
            ]}],
        }
    elif p == "openai":
        url = f"{base}/chat/completions"
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        body = {
            "model": model, "temperature": 0, "max_tokens": 2500,
            "messages": [{"role": "user", "content": [
                {"type": "text", "text": _OCR_PROMPT},
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
            ]}],
        }
    else:
        return None
    try:
        r = httpx.post(url, headers=headers, json=body, timeout=settings.llm_timeout)
        r.raise_for_status()
        return parse_response(p, r.json()) or None
    except Exception as e:
        log.warning("Vision OCR failed (%s): %s", p, type(e).__name__ + " " + str(e)[:200])
        return None
