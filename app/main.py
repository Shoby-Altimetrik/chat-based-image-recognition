from __future__ import annotations

from pathlib import Path
from typing import Optional

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .description_jobs import job_store
from .extraction_agent import extract_images_with_agent
from .schemas import DescribeRequest, DescribeStartResponse, DescribeStatusResponse, UploadResponse
from .session_store import SessionStore, store

app = FastAPI(title="PDF Image Chat", version="0.1.0")

app.add_middleware(GZipMiddleware, minimum_size=1024)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def get_store() -> SessionStore:
    return store


@app.post("/chat/upload", response_model=UploadResponse)
async def upload_pdf(
    pdf: UploadFile = File(...),
    session_id: Optional[str] = Form(None),
    session_store: SessionStore = Depends(get_store),
):
    if pdf.content_type not in {"application/pdf", "application/octet-stream"}:
        raise HTTPException(status_code=400, detail="Only PDF uploads are supported")
    data = await pdf.read()

    session = session_store.get_or_create(session_id)

    try:
        extraction = await extract_images_with_agent(data)
    except Exception as exc:  # pragma: no cover - FastAPI surfaces message
        raise HTTPException(status_code=422, detail=f"Failed to parse PDF: {exc}") from exc

    added = session_store.add_images(session.id, extraction.images)

    snapshot = session_store.snapshot(session.id)
    return UploadResponse(
        session_id=session.id,
        images_extracted=len(added),
        images=snapshot["images"],
        extraction_log=extraction.logs,
        pdf_size_bytes=extraction.pdf_size_bytes,
        fallback_dpi=extraction.fallback_dpi,
        image_dpi=extraction.image_dpi,
        dpi_profile=extraction.dpi_profile,
    )


@app.post("/chat/describe", response_model=DescribeStartResponse)
async def describe_images(
    payload: DescribeRequest,
    session_store: SessionStore = Depends(get_store),
):
    session = session_store.get(payload.session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="Session not found")

    job = await job_store.start(session.id, session_store)
    snapshot = job_store.snapshot(job.id, session_store)
    if snapshot is None:
        raise HTTPException(status_code=500, detail="Failed to start description job")
    return DescribeStartResponse(**snapshot)


@app.get("/chat/describe/{job_id}", response_model=DescribeStatusResponse)
async def describe_images_status(
    job_id: str,
    session_store: SessionStore = Depends(get_store),
):
    snapshot = job_store.snapshot(job_id, session_store)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Description job not found")
    return DescribeStatusResponse(**snapshot)


@app.post("/chat/describe/{job_id}/cancel", response_model=DescribeStatusResponse)
async def describe_images_cancel(
    job_id: str,
    session_store: SessionStore = Depends(get_store),
):
    cancelled = job_store.cancel(job_id)
    if cancelled is None:
        raise HTTPException(status_code=404, detail="Description job not found")

    snapshot = job_store.snapshot(job_id, session_store)
    if snapshot is None:
        raise HTTPException(status_code=404, detail="Description job not found")
    return DescribeStatusResponse(**snapshot)


@app.get("/")
async def root() -> FileResponse:
    if not STATIC_DIR.exists():
        raise HTTPException(status_code=404, detail="Static assets not found")
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
