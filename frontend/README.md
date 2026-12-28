# ai-lab Chatbot Frontend

React + Vite single-page chat interface for the `ai-lab` agentic RAG backend (`POST /ask` with inline citations).

## Local Development

1. Start the backend (`app/`):
   ```bash
   cd app
   uvicorn main:app --reload --port 8000
   ```
2. Start the frontend:
   ```bash
   cd frontend
   npm install
   npm run dev
   ```
3. Open http://localhost:5173, click **Settings**, and enter your `X-Webhook-Secret`.
   The secret is stored only in `sessionStorage` (cleared when the tab closes) — never hardcoded or committed.

## Production Build

```bash
cd frontend
npm run build
```

Or build the container image:

```bash
docker build -t ai-lab-frontend:latest frontend/
```

`nginx.conf` serves the built SPA and proxies `/ask` and `/healthz` to the in-cluster FastAPI service (`http://app.ai-lab.svc.cluster.local:80`). For cross-origin deployments, set `VITE_API_BASE_URL` at build time and configure `CORS_ORIGINS` on the backend.
