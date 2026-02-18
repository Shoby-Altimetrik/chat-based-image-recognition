# HOWTO: Call the Agents from a Separate UI or Agent

This guide shows two integration paths:

1. Call the running FastAPI service from your own UI (recommended).
2. Call the extraction/description agents directly from Python.

---

## 1) Recommended: Call the HTTP API from your own UI

### Start the backend

```bash
cd /Users/shobyabdi/Documents/New\ project
source .venv312/bin/activate
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Health check:

```bash
curl -s http://127.0.0.1:8000/health
```

---

### Endpoint flow

#### A. Upload PDF and run extraction agent

- `POST /chat/upload`
- `multipart/form-data`
  - `pdf` (required)
  - `session_id` (optional; reuse to append more PDFs)

Example:

```bash
curl -s -F pdf=@/path/to/file.pdf http://127.0.0.1:8000/chat/upload
```

Response includes:

- `session_id`
- `images` (with `id`, `data_url`, `description`, `judge_score`, ...)
- `extraction_log`

#### B. Start caption + judge job

- `POST /chat/describe`
- JSON body: `{"session_id":"..."}`

```bash
curl -s -X POST http://127.0.0.1:8000/chat/describe \
  -H "Content-Type: application/json" \
  -d '{"session_id":"YOUR_SESSION_ID"}'
```

Response includes:

- `job_id`
- `status` (`queued` / `running` / ...)
- `total_images`

#### C. Poll live updates

- `GET /chat/describe/{job_id}`

```bash
curl -s http://127.0.0.1:8000/chat/describe/YOUR_JOB_ID
```

Use `image_descriptions` to patch your UI rows by `id`:

- `description` (draft and then final)
- `judge_score` (`null` until judge finishes, then `0..10`)

Terminal statuses:

- `completed`
- `failed`
- `cancelled`

#### D. Stop a running job

- `POST /chat/describe/{job_id}/cancel`

```bash
curl -s -X POST http://127.0.0.1:8000/chat/describe/YOUR_JOB_ID/cancel
```

---

## 2) Example UI polling logic (JavaScript)

```js
const upload = async (file) => {
  const form = new FormData();
  form.append("pdf", file);
  return fetch("/chat/upload", { method: "POST", body: form }).then((r) => r.json());
};

const startDescribe = async (sessionId) => {
  return fetch("/chat/describe", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ session_id: sessionId }),
  }).then((r) => r.json());
};

const poll = async (jobId, onUpdate) => {
  while (true) {
    const s = await fetch(`/chat/describe/${jobId}`).then((r) => r.json());
    onUpdate(s.image_descriptions || [], s);
    if (!["queued", "running"].includes(s.status)) return s;
    await new Promise((r) => setTimeout(r, 500));
  }
};
```

---

## 3) Call from another agent/service (tool pattern)

If another agent orchestrates this app, expose these tool actions:

- `upload_pdf(pdf_path, session_id?) -> /chat/upload`
- `start_describe(session_id) -> /chat/describe`
- `get_describe_status(job_id) -> /chat/describe/{job_id}`
- `cancel_describe(job_id) -> /chat/describe/{job_id}/cancel`

The orchestrator should:

1. upload,
2. start,
3. poll until terminal status,
4. patch per-image updates by `id`.

---

## 4) Direct Python usage (without HTTP)

Use this if your separate process runs in the same codebase.

```python
import asyncio
from app.extraction_agent import extract_images_with_agent
from app.image_describer import describe_images_with_llm

async def run(path: str):
    pdf_bytes = open(path, "rb").read()
    extraction = await extract_images_with_agent(pdf_bytes)
    images = extraction.images
    logs = list(extraction.logs)
    await describe_images_with_llm(images, logs)
    return images, logs

images, logs = asyncio.run(run("/path/to/file.pdf"))
```

---

## 5) Important environment variables

- `OPENAI_API_KEY` (required for extraction agent + caption/judge agents)
- `OPENAI_EXTRACTION_MODEL` (default `gpt-4o-mini`)
- `OPENAI_VISION_MODEL` (default `gpt-4o-mini`)
- `OPENAI_JUDGE_MODEL` (default `gpt-4o-mini`)
- `OPENAI_JUDGE_ENABLED` (`true` by default)
- `OPENAI_DESCRIBE_CONCURRENCY` (default `2`)
- `OPENAI_DESCRIBE_MAX_IMAGES` (optional cap)
- `PDF_RENDER_DPI` (fallback page render DPI; default `300`)

---

## 6) Notes for external UIs

- Scores may be `null` first, then update later for the same image row.
- Always key updates by image `id`, not by table index.
- Embedded PDF images keep original quality; fallback rendered pages use `PDF_RENDER_DPI`.
- For large jobs, keep polling and allow cancel.
