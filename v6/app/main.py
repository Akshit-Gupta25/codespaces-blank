from __future__ import annotations
from app.tls import active as truststore_active, _enabled as truststore_configured  # initialize truststore before model/research HTTP clients
import logging, time, uuid
from pathlib import Path
from fastapi import FastAPI, HTTPException, Request, UploadFile, File
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from app.logging_config import configure_logging
configure_logging()
logger = logging.getLogger("aura.api")
from app.config import settings
from app.agents.common import model_limiter
from app.model_capacity import ModelCapacityExceeded
from app.security.guards import inspect_input, redact_secrets
from app.graph.workflow import run_workflow
from app.rag.store import ingest_file, list_documents, retrieve
from app.research import web_research
from app.evidence import requires_live_research, build_evidence_context

BASE_DIR = Path(__file__).resolve().parent.parent
app = FastAPI(title="AURA | Intelligent Multi-Agent Workspace", version="5.1.0", docs_url="/docs")
# Same-origin UI is served by FastAPI. Keep the service bound to 127.0.0.1 for this unauthenticated local prototype.
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:8000", "http://localhost:8000"], allow_credentials=False, allow_methods=["GET", "POST"], allow_headers=["Content-Type", "X-Request-ID"])
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")

class HistoryMessage(BaseModel):
    role: str = Field(pattern="^(user|assistant)$")
    content: str = Field(max_length=12000)

class ChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=12000)
    conversation_id: str = Field(default="", max_length=100)
    history: list[HistoryMessage] = Field(default_factory=list, max_length=30)
    document_ids: list[str] = Field(default_factory=list, max_length=30)
    web_research: bool = False

@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
    request.state.request_id = request_id
    started = time.perf_counter()
    try:
        response = await call_next(request)
        logger.info("HTTP completed", extra={"request_id": request_id, "method": request.method, "path": request.url.path, "status_code": response.status_code, "duration_ms": round((time.perf_counter()-started)*1000, 2)})
        response.headers["X-Request-ID"] = request_id
        return response
    except Exception:
        logger.exception("Unhandled request exception", extra={"request_id": request_id, "method": request.method, "path": request.url.path})
        return JSONResponse(status_code=500, content={"detail": "Unexpected server error", "request_id": request_id})

@app.on_event("startup")
async def startup_log():
    logger.info("AURA 5.1 started | groq_configured=%s | tavily_configured=%s | postgres_configured=%s", bool(settings.groq_api_key), bool(settings.tavily_api_key), bool(settings.database_url))

@app.get("/")
def home(): return FileResponse(BASE_DIR / "static" / "index.html")

@app.get("/api/health")
def health():
    return {"status": "ok", "service": "aura", "version": "5.1.0", "model": settings.groq_model, "reasoning_effort": settings.groq_reasoning_effort, "agent_max_completion_tokens": settings.groq_agent_max_completion_tokens, "groq_configured": bool(settings.groq_api_key), "web_research_configured": bool(settings.tavily_api_key), "database_configured": bool(settings.database_url), "model_capacity": model_limiter.snapshot(), "truststore_enabled": bool(truststore_active), "truststore_configured": bool(truststore_configured)}

@app.get("/api/documents")
def documents(): return {"documents": list_documents()}

@app.post("/api/upload")
async def upload(files: list[UploadFile] = File(...)):
    results, errors = [], []
    for item in files:
        try:
            content = await item.read(settings.max_upload_mb * 1024 * 1024 + 1)
            results.append(ingest_file(item.filename or "upload", content))
        except Exception as exc:
            logger.warning("Document ingestion failed", extra={"filename": Path(item.filename or "upload").name, "error_type": type(exc).__name__})
            errors.append({"filename": Path(item.filename or "upload").name[:120], "error": "The file could not be indexed. Check its format, size, and readability."})
        finally:
            await item.close()
    if not results and errors: raise HTTPException(status_code=400, detail={"message": "No files could be indexed", "errors": errors})
    return {"uploaded": results, "errors": errors}

@app.post("/api/chat")
def chat(payload: ChatRequest, request: Request):
    request_id = getattr(request.state, "request_id", "unknown")
    message = payload.message.strip()
    if len(message) > settings.max_input_chars: raise HTTPException(status_code=413, detail="Request is too long.")
    inspect_input(message)
    docs = retrieve(message, payload.document_ids, limit=7) if payload.document_ids else []
    live_requested = requires_live_research(message, payload.web_research)
    research = {"enabled": False, "results": [], "note": "Web research was not requested."}
    if live_requested:
        research = web_research(message)
    evidence_context = build_evidence_context(docs, research)[:24000]
    # Conversation history is bounded and passed as context only. The current message always controls routing.
    history_lines = []
    for item in payload.history[-12:]:
        safe_content = redact_secrets(item.content[:2500])
        history_lines.append(f"{item.role.upper()}: {safe_content}")
    conversation_context = "\n".join(history_lines)
    try:
        result = run_workflow(message, conversation_context, evidence_context)
        def redact_nested(value):
            if isinstance(value, str):
                return redact_secrets(value)
            if isinstance(value, list):
                return [redact_nested(item) for item in value]
            if isinstance(value, dict):
                return {key: redact_nested(item) for key, item in value.items()}
            return value
        result["response"] = redact_nested(result.get("response", {}))
        if research.get("results"):
            result["response"].setdefault("sources", [])
            result["response"]["sources"].extend([{ "title": r.get("title"), "url": r.get("url"), "published_date": r.get("published_date") } for r in research["results"]])
        result["request_id"] = request_id
        result["conversation_id"] = payload.conversation_id
        result["retrieved_documents"] = [{"filename": d["filename"], "document_id": d["document_id"]} for d in docs]
        result["web_research"] = {"enabled": research.get("enabled", False), "sources": [{"title": r["title"], "url": r["url"], "published_date": r.get("published_date")} for r in research.get("results", [])], "note": research.get("note")}
        return result
    except ModelCapacityExceeded as exc:
        logger.warning("Model capacity limit reached", extra={"request_id": request_id, "retry_after": exc.retry_after})
        raise HTTPException(status_code=429, detail={"message": str(exc), "request_id": request_id, "retry_after_seconds": exc.retry_after}, headers={"Retry-After": str(exc.retry_after)}) from exc
    except Exception as exc:
        logger.exception("Chat workflow failed", extra={"request_id": request_id, "method": "POST", "path": "/api/chat"})
        raise HTTPException(status_code=502, detail={"message": "The orchestration workflow failed. Check logs/aura.log.", "request_id": request_id}) from exc
