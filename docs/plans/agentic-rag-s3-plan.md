# Plan: Agentic RAG with S3 Document Ingestion (ai-lab Phase 2)

> Status: **implemented** on branch `task/agentic-rag-s3` (Decisions in §2 confirmed).
> Builds on
> [free-tier-k8s-plan.md](free-tier-k8s-plan.md) (k3s cluster + GitHub runner +
> FastAPI receiver are in place on `main`).

## 1. Goal

Enhance the existing chat app with **Retrieval-Augmented Generation** so it can:

1. **Ingest documents from S3** — files land in an S3 bucket, are parsed,
   chunked, embedded, and stored in a vector database — orchestrated by an
   **ingestion agent** (LLM tool-calling decides parser/chunking, with a
   deterministic fallback).
2. **Answer questions from the knowledge base** — chat requests from the
   chatbot client and the Teams AI assistant are routed through a **query
   agent**: it decides whether/what to search, refines queries, retrieves
   evidence, and answers with citations back to the S3 source files.
3. Stay **free-tier / low-cost** — same constraints as Phase 1: single
   t3.micro k3s node, pay-per-use LLM APIs, no managed vector DB.

"Agentic" here means: a small tool-calling loop over an OpenAI-compatible
chat API (hand-rolled, ~100 LOC — no heavy framework; LangGraph is an optional
alternative), where the **LLM decides** which tools to call and when, instead
of a fixed embed→retrieve→answer pipeline.

## 2. Decisions (confirmed 2026-12-24)

| # | Decision | Options | Confirmed choice |
|---|----------|---------|------------------|
| 1 | LLM / embedding provider | OpenAI / Gemini / Groq / local Ollama | ✅ **OpenAI API** — `gpt-4o-mini` + `text-embedding-3-small` (via an OpenAI-compatible client, so Groq/Gemini/Ollama remain env-only swaps) |
| 2 | Vector store | Chroma embedded / sqlite-vec / Qdrant sidecar | ✅ **Chroma embedded** (runs in the app pod, persists to PVC; lightest ops on a 1 GiB node) |
| 3 | K8s node size | keep t3.micro / bump to t3.small | ✅ **t3.micro + 2 GB swap file** (added in user_data); bump to t3.small only if OOM appears |
| 4 | Ingestion trigger | SQS event-driven / in-process task | **SQS** (S3 `ObjectCreated` → queue; free tier, durable, survives pod restarts) |
| 5 | Upload path | multipart via app / S3 presigned URL | **multipart via app** (`POST /files/upload`, ≤10 MB); presigned for large files later |
| 6 | File types (phase 2 scope) | pdf/docx/txt/md/csv | xlsx/pptx/html in a later phase |

## 3. Architecture

```
Chatbot client / Teams AI assistant
   │  POST /files/upload   (multipart + X-Webhook-Secret)
   │  POST /ask {"question"}  — or webhooks whose message is a question
   ▼
FastAPI app (k3s pod, ai-lab namespace, t3.micro node)
   │
   ├─ Upload: validate type/size → PUT s3://ai-lab-documents/raw/<doc_id>/<filename>
   │            S3 Event (ObjectCreated) ──► SQS ai-lab-doc-events (+ DLQ)
   │                                                 │
   ├─ Ingestion worker (asyncio task, same pod) ◄────┘  long-poll 20s
   │     Ingestion agent (LLM tool-calls decide parser + chunking strategy)
   │     → extract (pypdf / python-docx / plain) → chunk (~768 tok, ~15% overlap)
   │     → embed (API) → upsert Chroma → update SQLite registry
   │
   └─ Query agent (agentic RAG):
         question → intent (small talk vs KB question)
         → tool: search_documents(query, top_k)  [Chroma similarity]
         → evaluate evidence → (optional) refine query + re-search
         → answer + citations [{doc, s3_key, chunk_id}]   (max 4 iterations)

   Persistence: PVC "rag-data" (k3s local-path, 4Gi) at /data
                → Chroma store + SQLite registry (documents, status, chunks)
   Secrets:     k8s secret "rag-secrets" (API keys), ConfigMap "rag-config"
```

Key properties:

- **S3 is the source of truth.** If the node/PVC is ever replaced, documents
  are re-ingested from S3 (upserts by `doc_id::chunk_idx` are idempotent).
- The ingestion and query agents share one small agent runtime
  (`app/rag/agents.py`): tools registered as JSON-schema functions, an
  execute loop, iteration cap, and per-step logging for cost/debugging.
- No IRSA on k3s — app pods use the node's instance profile (least-privilege
  policy scoped to this one bucket and queue). Accepted lab trade-off.

## 4. API changes

| Endpoint | Method | Auth | Purpose |
|---|---|---|---|
| `/healthz` | GET | none | liveness (unchanged) |
| `/webhook/chatbot` | POST | `X-Webhook-Secret` | now: question-shaped messages get an agent answer + citations |
| `/webhook/teams` | POST | `X-Webhook-Secret` | same for Teams |
| `/files/upload` | POST | `X-Webhook-Secret` | multipart upload → S3 → returns `{document_id, status: "queued"}` |
| `/documents` | GET | `X-Webhook-Secret` | list registry (status, chunk counts) |
| `/documents/{id}` | GET | `X-Webhook-Secret` | detail + ingestion errors |
| `/ask` | POST | `X-Webhook-Secret` | `{"question"}` → `{answer, citations[]}` — main RAG entry point |

## 5. Terraform changes (`infra/`)

New module `modules/s3_documents/`:

| Resource | Type | Notes |
|---|---|---|
| Documents bucket | `aws_s3_bucket` | `ai-lab-documents-<account>`; SSE-S3, versioning, public-access block, `force_destroy` (lab) |
| S3 event → SQS | `aws_s3_bucket_notification` | `s3:ObjectCreated:*` on `raw/` prefix → queue |
| SQS + DLQ | `aws_sqs_queue` | main queue (long-poll 20s) + dead-letter after 3 receives |
| IAM policy on node role | `aws_iam_role_policy` | `s3:Get/Put/List` on the bucket; `sqs:Receive/Delete/GetAttributes`; attached to the existing `ai-lab-k8s-node-role` (new output from `k8s_node` module) |
| Swap on k8s node | user_data change | 2 GB swapfile on the node to absorb parse/embedding spikes |

Outputs: bucket name, SQS queue URL (consumed by the app's ConfigMap).

## 6. App changes (`app/`)

```
app/
├── main.py                 # + /ask, /files/upload, /documents endpoints;
│                           #   webhooks route questions to the query agent
├── rag/
│   ├── config.py           # env: bucket, queue_url, models, limits, secrets
│   ├── providers.py        # OpenAI-compatible chat + embedding clients
│   ├── agents.py           # generic tool-calling loop (registry, cap, logging)
│   ├── tools.py            # search_documents, extract_text, chunk, embed_store
│   ├── ingest_agent.py     # ingestion orchestration + deterministic fallback
│   ├── query_agent.py      # intent → search → refine → cited answer
│   ├── store.py            # Chroma collection + SQLite document registry
│   ├── parsers.py          # pypdf, python-docx, plain text/markdown/csv
│   └── worker.py           # SQS long-poll loop (asyncio task in app lifespan)
└── tests/                  # mocked unit tests: agents, parsers, store, endpoints
```

Agent design:

- **Query agent** tools: `search_documents(query, top_k=5)`; system prompt
  constrains it to answer only from retrieved chunks and cite `s3_key` +
  chunk id; max 4 iterations; temperature 0.2.
- **Ingestion agent** tools: `extract_text`, `plan_chunks(strategy, size,
  overlap)`, `embed_and_store`; LLM picks the strategy per file type/size;
  a deterministic path (pdf→pypdf, docx→python-docx, txt/md/csv→plain,
  ~768-token chunks, ~15% overlap) is the fallback for known extensions.
- Both agents log every tool call + token usage (cost visibility).

## 7. Kubernetes changes (`infra/k8s/`)

- `pvc.yaml` — `rag-data` PVC, 4Gi, `storageClassName: local-path` (k3s built-in)
- `deployment.yaml` — mount PVC at `/data`; env from `rag-secrets` +
  `rag-config`; resources raised to requests 256Mi / limits 512Mi
- `secret` `rag-secrets` + ConfigMap `rag-config` created by the deploy
  workflow (bucket/queue values from Terraform outputs)

## 8. GitHub Actions changes

- `app-deploy.yml` — also creates `rag-secrets` from new repo secrets
  (`OPENAI_API_KEY`, optional `OPENAI_BASE_URL`, `RAG_MODEL`, `EMBED_MODEL`)
- `ci.yml` — unchanged; new mocked rag tests run automatically

## 9. Security

- Upload allowlist (pdf, docx, txt, md, csv) + 10 MB cap; webhooks unchanged
  (`X-Webhook-Secret`); API keys only via GitHub secrets → k8s secret;
  S3/SQS policies scoped to the single bucket/queue on the node role.

## 10. Cost estimate (us-east-1, dev scale)

| Item | First 12 months | After free tier |
|---|---|---|
| t3.micro node (existing) | $0 | ~$7.6/mo |
| S3 documents (few GB) | $0 (5 GB free) | pennies |
| SQS (~130K polls/mo) | $0 (1M req free) | pennies |
| EBS: roots 16GB + swap 2GB + PVC 4GB = 22GB (30GB free) | $0 | ~$1.8/mo |
| LLM API (gpt-4o-mini Q&A + embeddings) | usage-based (~cents at dev scale) | same |
| **Total** | **≈ $0–1/mo** | **≈ $10–16/mo** |

## 11. Implementation phases

- **Phase 0** — ✅ done: provider (OpenAI), vector store (Chroma embedded), node size (t3.micro + swap) confirmed.
- **Phase 1** — Terraform: `s3_documents` module (bucket, SQS+DLQ, IAM, swap),
  outputs; `terraform validate` + apply.
- **Phase 2** — RAG core in `app/rag/`: providers, agent runtime, parsers,
  store, worker; all unit tests green (mocked, no network).
- **Phase 3** — API wiring: new endpoints + webhook question routing; tests.
- **Phase 4** — Deploy: PVC, deployment env/resources, workflow secrets;
  redeploy via the self-hosted runner.
- **Phase 5** — E2E validation + cost check (§12).

## 12. Validation checklist

- `terraform validate` / `plan` clean; apply succeeds; S3 test upload →
  SQS message visible.
- Unit tests (mocked LLM/embeddings) pass in CI on the self-hosted runner.
- E2E: `POST /files/upload` a sample PDF → status `queued` → `processing` →
  `ready` in `/documents/{id}` with chunk_count > 0.
- `POST /ask` question about the doc → answer cites the right `s3_key`.
- Wrong/missing webhook secrets still → 401; oversized/non-allowlisted
  uploads → 4xx.
- Cost Explorer shows expected (≈ $0) infra spend.

## 13. Risks & mitigations

1. **1 GiB RAM node** — large PDFs can OOM. Mitigate: 2 GB swap, streaming
   page-batched parsing, 10 MB upload cap, limits; fallback to t3.small
   (one variable).
2. **local-path PVC** is lost if the node is replaced. Mitigate: S3 is the
   source of truth; re-ingestion is idempotent (documented re-run procedure).
3. **No IRSA on k3s** — pods use the node profile. Accepted; policy scoped to
   one bucket + one queue.
4. **Agent cost/latency runaway** — max 4 iterations, token budget per call,
   every tool call logged, `top_k` capped.
5. **Poison messages** — SQS DLQ after 3 receives; `/documents/{id}` surfaces
   errors.
6. **Provider lock-in** — all provider calls behind an OpenAI-compatible
   client; switching to Groq/Gemini-compat/Ollama is env-only.
