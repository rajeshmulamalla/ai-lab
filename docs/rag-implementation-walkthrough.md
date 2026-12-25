# Agentic RAG — Implementation Walkthrough

A code-level walkthrough of the RAG implementation on branch `task/agentic-rag-s3`.
Read this after the [design plan](plans/agentic-rag-s3-plan.md) — here we follow
the actual files, methods, and data flows, and explain where every byte lives.

---

## 1. The two pipelines at a glance

**Ingestion (write path)** — how documents become searchable vectors:

```
Client ──POST /files/upload──► FastAPI app ──PUT──► S3 raw/<doc_id>/<file>
                                     │                    │
                                     │            S3 ObjectCreated event
                                     │                    ▼
                                     │              SQS queue (+DLQ)
                                     │                    │ long-poll 20s
                                     ▼                    ▼
                             registry row            SQS worker (in app pod)
                             status=queued                │
                                                          ▼
                                              Ingestion agent (LLM tool-calls):
                                              extract_text → plan_chunks → embed_and_store
                                                          │
                                              Chroma (embeddings+text) + SQLite (status)
```

**Query (read path)** — how questions get answered:

```
Chatbot/Teams/POST /ask ──► Query agent (LLM tool-calls)
                                 │
                                 ▼ tool: search_documents(query)
                            embed query → Chroma similarity search
                                 │
                                 ▼
                        answer + citations [{filename, s3_key, chunk_index}]
```

---

## 2. File-by-file walkthrough

### `app/rag/config.py` — one settings object, everything env-driven

| Member | Purpose |
|---|---|
| `documents_bucket`, `sqs_queue_url`, `raw_prefix` | AWS wiring (bucket name, queue URL, the `raw/` prefix that triggers events) |
| `openai_api_key`, `openai_base_url`, `rag_model`, `embed_model` | Provider config — defaults to OpenAI `gpt-4o-mini` + `text-embedding-3-small`; any OpenAI-compatible endpoint works via `OPENAI_BASE_URL` |
| `data_dir` | Where Chroma + SQLite live (`/data` in k8s, set by the `rag-config` ConfigMap) |
| `ingest_mode` | `"agent"` (LLM-driven) or `"deterministic"` (pure pipeline) |
| `chunk_target_words` / `chunk_overlap_words` | 500 / 75 defaults |
| `max_iterations`, `top_k`, `temperature` | Agent guard rails (4 iterations, 5 chunks, 0.2) |
| `llm_enabled` (property) | True only if an API key is set — the app still boots without one; RAG endpoints return 503 |

`settings = Settings()` is a singleton read at import time, which is why
`tests/conftest.py` sets env vars **before** importing the app.

### `app/rag/providers.py` — the LLM/embedding client

- **`ChatResult`** — normalized response: `content` (final text) plus
  `tool_calls` as `[{id, name, arguments}]` (arguments already JSON-parsed).
- **`OpenAIProvider.chat(messages, tools)`** — calls `chat.completions.create`,
  converts OpenAI's native tool-call objects into the simple dict shape the agent
  loop expects. Tools are passed as `{"type": "function", "function": schema}`.
- **`OpenAIProvider.embed(texts)`** — calls `embeddings.create` in **batches of
  64** (`embed_batch_size`), because the API caps inputs per request.
- **`get_provider()` / `set_provider()`** — module-level singleton; tests use
  `set_provider` to install `FakeProvider`.

### `app/rag/agents.py` — the agent runtime (the "agentic" heart)

A ~100-line hand-rolled replacement for a framework (LangGraph et al.) — it
must fit comfortably on a 1 GiB node.

- **`Tool`** dataclass: `name`, `description`, `parameters` (JSON schema) and
  `fn` (a plain Python callable). Its `.schema` property produces exactly what
  the OpenAI tool-calling API expects.
- **`AgentResult`**: `content`, `tool_trace` (every call with arguments and
  result — cost/debug visibility), `finished` (False if the iteration cap was hit).
- **`run_agent_loop(provider, system_prompt, user_message, tools)`**:

```
messages = [system, user]
loop up to max_iterations:
    result = provider.chat(messages, tools)
    if result has no tool_calls → return AgentResult(finished=True)  # model stopped
    append assistant message with the tool_calls
    for each tool_call:
        payload = tool.fn(**arguments)     # or {"error": ...} on exception
        payload goes back to the model as a "tool" role message
if cap reached → AgentResult(finished=False)
```

The critical property: **the model decides** which tools to call, in what order,
and when to stop. Tool errors are returned *to the model* as JSON, so it can
react (e.g., call `plan_chunks` after `extract_text` failed).

### `app/rag/parsers.py` — extraction and chunking

- **`extract_pdf`** (pypdf), **`extract_docx`** (python-docx), **`extract_plain`**
  (txt/md/csv, UTF-8 with `errors="replace"`). All operate on bytes in memory —
  no temp files, keeping the memory profile flat on the 1 GiB node.
- **`parser_for(filename)`** — extension lookup in the `PARSERS` dict; `None`
  for unsupported types.
- **`chunk_text(text, target_words, overlap_words)`** — overlapping **word
  windows**: take 500 words, step forward by `target − overlap` (425), repeat.
  ~500 words ≈ 700 tokens, which works well with `text-embedding-3-small` and
  leaves headroom for passages + citations in the answer context.

### `app/rag/s3.py` — all AWS S3 I/O in one place

- **`upload_bytes(doc_id, filename, data)`** — `put_object` to
  `raw/<doc_id>/<filename>`. This PUT is what fires the S3 event (§4).
- **`download_bytes(s3_key)`** — `get_object` + `unquote_plus` on the key
  (S3 event keys arrive URL-encoded).
- **`list_raw_objects()`** — paginated `list_objects_v2` over the `raw/`
  prefix, used by the rescan recovery endpoint.

All calls use `boto3` with the **node's instance profile** (k3s has no
IRSA/pod identity — accepted lab trade-off; the IAM policy is scoped to this
one bucket's `raw/` prefix and the one queue).

### `app/rag/store.py` — Chroma + SQLite behind one `Store` class

**Registry (SQLite, `registry.db`)** — the operational state:
- `create_document(doc_id, s3_key, filename, status)` — INSERT OR REPLACE
- `get_document`, `get_document_by_key` (worker matches events to known docs),
  `list_documents`
- `set_status(...)` — drives the `queued → processing → ready/failed` lifecycle

**Vector store (Chroma)**:
- `upsert_chunks(...)` — IDs are **`{doc_id}::chunk_{i}`**, which makes
  re-ingestion idempotent: same doc overwrites the same IDs instead of duplicating.
- `delete_document_chunks(doc_id)` — runs before every upsert, so a re-ingest
  fully replaces a document's old chunks.
- `search(query_embedding, top_k)` — `col.query(...)` including
  `documents`, `metadatas`, `distances`.
- `document_chunk_ids(doc_id)` — used by tests and reingest logic.

Threading: SQLite is opened with `check_same_thread=False` and writes take a
`threading.Lock`, because the SQS worker runs ingestion in a thread pool while
FastAPI serves requests.

### `app/rag/ingest_agent.py` — the ingestion agent

**`_IngestContext`** holds per-document state: `data` (raw bytes), `text`,
`chunks`, `stored_count`. Key design point:

> **The document text never flows through the LLM.** Tools mutate the context
> object and return only stats and previews (character counts, a 300-char
> preview). The LLM orchestrates; boto3/pypdf do the heavy lifting. This keeps
> tokens (and cost) tiny, avoids leaking document content to the chat log, and
> sidesteps context-window limits on large files.

Three tools, each closing over the context:

1. **`extract_text`** — downloads bytes from S3 (lazily, once), picks the parser
   by extension, stores `ctx.text`, returns `{chars, filename, preview}`.
2. **`plan_chunks(target_words?, overlap_words?)`** — the LLM can *choose* the
   chunking strategy per document; defaults come from settings.
3. **`embed_and_store`** — embeds the chunks, deletes any old chunks for the doc,
   upserts, records `stored_count`.

**`_deterministic_ingest(ctx, provider)`** — the non-LLM path: download → parse
→ chunk(500/75) → embed → upsert.

**`ingest_document(doc_id, s3_key, filename, mode)`** — the orchestrator:
`processing` status → agent loop (if `mode == "agent"` and an API key is set)
→ **fallback to `_deterministic_ingest` if the agent stalls or stores nothing**
→ `ready`/`failed` with the error always visible via `/documents/{id}`.

### `app/rag/query_agent.py` — the RAG answer loop

**`answer_question(question)`**:
- Defines **`search_documents(query, top_k)`** as a closure over the provider
  and store: embeds the query, calls `store.search`, extends the `retrieved`
  list (the citation pool), returns formatted passages (`passage` truncated to
  1200 chars + `filename`/`chunk_index`/`distance`).
- Runs the agent loop with `QUERY_SYSTEM_PROMPT`: answer *only* from retrieved
  passages, cite inline as `[manual.txt#2]`, **re-search with a refined query if
  results are poor**, admit when the KB has no answer.
- Duplicates `retrieved` by chunk ID → structured `citations` (`filename`,
  `s3_key`, `chunk_index`, `score`) returned alongside the answer.

### `app/rag/worker.py` — SQS consumer

- **`run_worker_loop()`** — asyncio task started by FastAPI's `lifespan` when
  `sqs_queue_url` is set; each 20-second long-poll runs in a thread via
  `asyncio.to_thread` so the event loop isn't blocked.
- **`_poll_and_process()`** — receives **1 message at a time** (flat memory).
  Malformed messages are deleted with a warning. Processed OK → delete;
  failed → *not* deleted, so SQS redelivers and the redrive policy dead-letters
  after 3 receives.
- **`_process_s3_record(record)`** — `unquote_plus` the key, ignore foreign
  buckets, look up the registry row by `s3_key`. **No row means the file was
  dropped directly into S3** — it is registered on the fly and ingested anyway.

### `app/main.py` — the API surface

- **`lifespan`** — starts the SQS worker if configured; otherwise uploads are
  processed in-process (local dev mode).
- **`_handle_chat`** — the webhook brains: question-shaped messages
  (`text`/`question` field) go to the query agent; anything else is echoed.
- **`/files/upload`** — validates the type against `ALLOWED_EXTENSIONS`, caps
  at 10 MB (`file.read(limit+1)` avoids buffering oversized files), PUTs to S3,
  registers `queued`.
- **`/ask`, `/documents`, `/documents/{id}`, `/documents/{id}/reingest`,
  `/documents/rescan`** — rescan lists everything under `raw/` and re-ingests
  (idempotent upserts make it safe).
- All new endpoints accept either webhook secret via `_validate_any_secret`
  (constant-time comparison).

---

## 3. Where Chroma is deployed, and what it stores

**Deployment mode: embedded, not a server.** Chroma runs as a Python **library
inside the app container** — the same process as FastAPI
(`chromadb.PersistentClient`). No separate pod, no network port, no extra
container. That was the deliberate choice for a 1 GiB single-node cluster
(a Qdrant sidecar would have added ~200-300 MB RAM and another moving part).

| What | Process | Storage | Survives node replacement? |
|---|---|---|---|
| Chunk text + embeddings + metadata | Chroma (in app pod) | PVC `rag-data` (4Gi, `storageClassName: local-path`) mounted at `/data` → `/data/chroma` | ❌ local-path lives on the node disk |
| Document registry (status, errors, chunk counts) | SQLite (in app pod) | `/data/registry.db` on the same PVC | ❌ |
| **Original documents** | — | **S3 `ai-lab-documents-<account>/raw/...`** | ✅ S3 is the source of truth |

**What Chroma stores, per chunk** — collection `documents`, cosine similarity:
- **id**: `doc_id::chunk_3` (deterministic → idempotent re-ingest)
- **embedding**: the vector from `text-embedding-3-small`
- **document**: the chunk text itself (returned verbatim for citations)
- **metadata**: `{doc_id, s3_key, filename, chunk_index}` — what citations are built from

The PVC fragility is why `/documents/rescan` exists: if the node is ever
replaced, S3 still has every file and rescan rebuilds the whole index.

---

## 4. How documents get from S3 (not via MCP)

**No MCP involved.** Two plain mechanisms:

### a) Document transport: AWS-native, event-driven, no LLM involved

Provisioned in `infra/modules/s3_documents/main.tf`:

1. `upload_bytes` (or a manual drop) PUTs an object under `raw/...`
2. **`aws_s3_bucket_notification`** — S3 fires `s3:ObjectCreated:*` (filtered
   to the `raw/` prefix) to the queue
3. **`aws_sqs_queue_policy`** allows only `s3.amazonaws.com` to
   `sqs:SendMessage`, and only when `aws:SourceArn` equals the bucket (prevents
   other accounts spamming the queue)
4. The **worker** long-polls (20 s), receives the event JSON, and
   `download_bytes` pulls the object with **boto3** using the node's instance
   profile (IAM: `s3:GetObject/PutObject` on `raw/*`, prefix-scoped
   `s3:ListBucket`, `sqs:Receive/Delete/GetQueueAttributes`)
5. Failure semantics: a message that fails ingestion isn't deleted →
   redelivered → after 3 receives goes to the **DLQ**

### b) The "agentic" part: our own tool-calling, not MCP

Where an MCP client would ask an MCP server "run tool X," our
`run_agent_loop` does the equivalent **in-process**: tools are registered
Python functions with JSON-schema descriptions, advertised to the model via the
standard OpenAI `tools` parameter, and executed directly when called. Same
concept (LLM + tool registry + orchestration loop), different transport — no
extra server, no RPC.

Two important boundaries:
- The **LLM never touches S3**. It only *decides* the sequence; boto3 inside
  the tool implementations does the I/O.
- The **document content never enters the LLM context** during ingestion —
  tools exchange stats/previews, not full text.

---

## 5. Extending with MCP sources (e.g. Atlassian)

MCP would become a **second ingestion source** next to S3: the app acts as an
**MCP client**, the MCP server becomes a connector, and everything downstream
(chunking, embedding, Chroma, citations) stays unchanged.

```
Confluence Cloud (Atlassian)
        ▲ REST API (API token)
mcp-atlassian server (k3s Deployment)   ← holds the Atlassian credentials
        ▲ MCP (streamable HTTP, in-cluster)
FastAPI app  =  MCP *client*
   POST /documents/sync {"query": "space = DEV"}
        → MCP tools: confluence_search → confluence_get_page_by_id
        → plan_chunks → embed_and_store → Chroma + registry (unchanged)
```

The convergence that makes this cheap: **the agent runtime is already
MCP-shaped.** MCP tools are `{name, description, inputSchema, callable}` — the
same JSON-schema tools `run_agent_loop` registers today:

```python
# sketch: rag/mcp_tools.py — MCP tools become agent tools
def mcp_tool(client, mcp_tool):
    def call(**kwargs):
        return client.call_tool(mcp_tool.name, kwargs)   # JSON-RPC tools/call
    return Tool(name=f"mcp_{mcp_tool.name}",
                description=mcp_tool.description,
                parameters=mcp_tool.inputSchema,          # already JSON Schema
                fn=call)
```

Notes for a future Atlassian phase:
- **Self-hosted `mcp-atlassian`** (API token) beats Atlassian's official remote
  MCP for a headless backend — the official server's OAuth flow is designed for
  interactive clients.
- **Push vs. pull**: S3 ingestion is push (S3 event → SQS → worker); Confluence
  is pull (sync endpoint or scheduler) because Confluence Cloud can't push into
  your queue.
- **Idempotency**: derive a stable `doc_id` from the remote page ID so re-syncs
  upsert instead of duplicate; citations gain the page URL.
- **RAM**: the MCP server container adds ~200 Mi on a 1 GiB node — consider
  the t3.small bump.

The mirror-image option: expose the KB **as** an MCP server
(`search_documents` / `ask` as MCP tools) so MCP-capable assistants (Claude
Desktop, Cursor, Teams agents) can use your documents as a tool. That's a thin
wrapper over what already exists.

---

## 6. Operational quick reference

| Concern | What happens |
|---|---|
| Document lifecycle | `queued → processing → ready / failed` (visible in `/documents`) |
| Ingestion failure | SQS redelivers ×3 → DLQ; error text in the registry |
| Node/PVC replaced | `POST /documents/rescan` rebuilds the index from S3 |
| No `OPENAI_API_KEY` | App still boots; `/ask` returns 503; ingestion uses the deterministic path |
| Cost visibility | Every tool call is logged (`tool call name(args) -> result`) |
| Switching providers | `OPENAI_BASE_URL` (+ `RAG_MODEL`/`EMBED_MODEL`) — any OpenAI-compatible endpoint |
