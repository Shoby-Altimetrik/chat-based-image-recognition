# Chat-Based PDF Image Extraction and Agentic Description

This project is a FastAPI web app that:
1. Accepts a PDF upload.
2. Extracts images and shows them immediately.
3. Runs an agent pipeline that generates a description and judge score for each image.
4. Streams progress to the UI through polling and live row updates.

The README below focuses on how the system works internally.

## System Architecture

```mermaid
flowchart LR
    UI["Web UI (static/index.html + static/app.js)"] -->|"POST /chat/upload"| API["FastAPI API (app/main.py)"]
    API --> EXA["Extraction Agent (app/extraction_agent.py)"]
    EXA --> EXT["PDF Extractor Tool (app/pdf_extractor.py)"]
    EXT --> STORE["Session Store (in-memory, app/session_store.py)"]
    UI -->|"POST /chat/describe"| API
    API --> JOBS["Description Job Store (app/description_jobs.py)"]
    JOBS --> CAP["Caption Agent (app/image_describer.py)"]
    CAP --> JUDGE["Judge Agent (app/judge_agent.py)"]
    CAP --> STORE
    JUDGE --> STORE
    UI -->|"GET /chat/describe/{job_id}"| API
    API --> STORE
    API --> JOBS
    API -->|"JSON updates + logs"| UI
```

## End-to-End Flow

```mermaid
sequenceDiagram
    participant B as "Browser UI"
    participant A as "FastAPI"
    participant X as "Extraction Agent"
    participant P as "PDF Extractor"
    participant S as "Session Store"
    participant J as "Job Store"
    participant C as "Caption Agent"
    participant G as "Judge Agent"

    B->>A: POST /chat/upload (PDF)
    A->>X: extract_images_with_agent(pdf_bytes)
    X->>P: run_pdf_extraction() tool call
    P-->>X: images + extraction logs + DPI metadata
    X-->>A: status + summary
    A->>S: persist extracted ImageRecords
    A-->>B: session_id + images + extraction_log + pdf_size_bytes + dpi_profile

    B->>A: POST /chat/describe (session_id)
    A->>J: start async job
    loop "Each image (sequential)"
        J->>C: generate draft caption
        C->>G: judge draft and score 0..10
        G-->>J: final_description + judge_score
        J->>S: update image by id
    end
    B->>A: GET /chat/describe/{job_id} (poll)
    A-->>B: image_descriptions[] + description_log + status
```

## Agent Topology

The solution currently uses 3 agents:
- `PDFImageExtractorAgent`: orchestrates extraction and calls one tool (`run_pdf_extraction`) exactly once.
- `PDFImageCaptioner`: generates a concise draft description for each image.
- `PDFImageCaptionJudge`: evaluates the draft, may revise it, and returns `judge_score` (`0..10`).

Execution order for each image is strict and sequential:
`caption -> judge -> publish result to session`.

## PDF Extraction Strategy

The extractor uses PyMuPDF and selects quality settings from PDF size.

### Adaptive DPI profiles

| PDF size | Profile | Fallback DPI (`PDF_RENDER_DPI`) | Image DPI (`PDF_IMAGE_DPI`) | Pixel budget (`PDF_MAX_RENDER_PIXELS`) |
|---|---|---:|---:|---:|
| `<= 8 MB` | `high` | 340 | 420 | 16,000,000 |
| `<= 30 MB` | `balanced` | 300 | 350 | 12,000,000 |
| `<= 80 MB` | `large` | 250 | 300 | 10,000,000 |
| `<= 160 MB` | `xlarge` | 220 | 260 | 9,000,000 |
| `> 160 MB` | `xxlarge` | 180 | 220 | 8,000,000 |

If manual env vars are set, profile becomes `manual_override`.

### Extraction decision tree

```mermaid
flowchart TD
    START["Read page"] --> IMGQ{"Embedded images found?"}
    IMGQ -- "No" --> FULL["Render full page at fallback DPI"]
    IMGQ -- "Yes" --> RECTQ{"Image rects available?"}
    RECTQ -- "Yes" --> CLIP["Render clip regions at image DPI (with pixel budget)"]
    RECTQ -- "No" --> RASTER["Rasterize image stream (xref) to PNG"]
    CLIP --> CHECK{"Any outputs produced?"}
    RASTER --> CHECK
    CHECK -- "No" --> FULL
    CHECK -- "Yes" --> DONE["Emit ImageRecord(s)"]
    FULL --> DONE
```

Notes:
- Clip rendering is used to avoid low-quality or inverted raw stream output.
- Duplicate clip regions are deduplicated per `(xref + rect)` key.
- Every run logs extraction decisions for visibility in the UI.

## UI Model and Live Updates

The table shows one row per image with:
- `Image ID`
- `Image`
- `Image Description`
- `judge_score`

Update behavior:
- Upload response immediately renders images.
- Description polling patches rows by image `id` (not row index).
- `judge_score` is `null` until judge finishes that image.
- Process state is visible via spinner, status text, and extraction/description logs.
- A red **Stop Process** button cancels active upload/poll/description work.

## API Contract

### `POST /chat/upload`
- Input: `multipart/form-data` with `pdf` and optional `session_id`.
- Returns:
  - `session_id`
  - `images_extracted`
  - `images[]` (`id`, `page`, `data_url`, `description`, `judge_score`, `rendered`)
  - `extraction_log[]`
  - `pdf_size_bytes`
  - `dpi_profile`
  - `image_dpi`
  - `fallback_dpi`

### `POST /chat/describe`
- Input: `{ "session_id": "..." }`
- Starts async job and returns `job_id`, `status`, counts, and initial `description_log`.

### `GET /chat/describe/{job_id}`
- Poll endpoint for live updates.
- Returns:
  - `status`: `queued | running | completed | failed | cancelled`
  - `image_descriptions[]` (`id`, `description`, `judge_score`)
  - `images_described`, `total_images`, `description_log`, `error`

### `POST /chat/describe/{job_id}/cancel`
- Cancels a running job.

### `GET /health`
- Returns `{ "status": "ok" }`.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `OPENAI_API_KEY` | unset | Required for all agent calls |
| `OPENAI_EXTRACTION_MODEL` | `gpt-4o-mini` | Model for extraction orchestrator |
| `OPENAI_VISION_MODEL` | `gpt-4o-mini` | Model for image caption agent |
| `OPENAI_JUDGE_MODEL` | `gpt-4o-mini` | Model for judge agent |
| `OPENAI_JUDGE_ENABLED` | `true` | Enable/disable judge step |
| `OPENAI_DESCRIBE_MAX_IMAGES` | unset | Optional cap on described images |
| `PDF_RENDER_DPI` | adaptive | Manual fallback render DPI override |
| `PDF_IMAGE_DPI` | adaptive | Manual embedded-image DPI override |
| `PDF_MAX_RENDER_PIXELS` | adaptive | Manual pixel cap override |

## Run Locally

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY="<your_key>"
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Open `http://127.0.0.1:8000`.

## Current Limitations

- Session state, extracted images, and job state are in-memory only.
- Very large PDFs can still produce many images and long-running description jobs.
- Polling is HTTP-based (no websocket streaming yet).
- Judge confidence is model-based scoring, not calibrated probability.
