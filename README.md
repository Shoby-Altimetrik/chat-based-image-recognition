# PDF Image Extractor + Agent Describer

FastAPI service that accepts PDF uploads, extracts embedded images, displays them immediately, and then uses the OpenAI Agents SDK to describe each image.

## Features
- `POST /chat/upload`: accepts `multipart/form-data` with a PDF file and optional `session_id`, extracts images via PyMuPDF, and immediately returns image data for rendering.
- `POST /chat/describe`: starts an asynchronous OpenAI Agents SDK description job for extracted images in a session.
- `GET /chat/describe/{job_id}`: returns live status and incremental description updates for that job.
- The web flow is two-step by design: extract and display images first, then request agent descriptions and refresh captions.
- `GET /health`: readiness probe.

Images are returned as base64 data URLs along with metadata (page numbers, ids), so a front-end can render them without additional calls. Sessions live in memory to keep the prototype simple.

## Running Locally
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export OPENAI_API_KEY=\"<your_api_key>\"  # required for agent descriptions
export OPENAI_VISION_MODEL=\"gpt-4o-mini\"  # optional caption model override
# export OPENAI_DESCRIBE_MAX_IMAGES=\"20\"  # optional cap; unset means no cap
uvicorn app.main:app --reload
```

Visit http://localhost:8000/ for a minimal UI that uploads PDFs, displays extracted images first, then fills in descriptions after the agent step.

Upload PDFs via cURL:
```bash
curl -F "pdf=@example.pdf" http://localhost:8000/chat/upload
```
Then trigger agent descriptions for that session:
```bash
curl -X POST http://localhost:8000/chat/describe \
  -H "Content-Type: application/json" \
  -d '{"session_id": "<id>"}'
```
Poll job status (replace `<job_id>` from the previous response):
```bash
curl http://localhost:8000/chat/describe/<job_id>
```

## Quick Cloud Deploy (Render, single service)
This repo now includes `render.yaml` for a one-service deploy.

1. Push this project to GitHub.
2. In Render, choose **New +** -> **Blueprint** and select the repo.
3. Render reads `render.yaml` and creates one web service.
4. Set `OPENAI_API_KEY` in Render environment variables.
5. Deploy.

After deploy:
- Web UI: `https://<your-render-service>.onrender.com/`
- Health: `https://<your-render-service>.onrender.com/health`
- API endpoints are the same paths as local (`/chat/upload`, `/chat/describe`, `/chat/describe/{job_id}`).

Important for this quick path:
- Session data and running jobs are in-memory only; restarts clear state.
- Long jobs can be interrupted by service restarts or free-tier sleep behavior.

## Notes
- Without `OPENAI_API_KEY`, extraction still works and images render, but agent descriptions are skipped.
- Sessions and extracted images are currently in-memory only.
