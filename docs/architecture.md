# Deployment Lab architecture

```mermaid
flowchart LR
  Client[Browser / API client] --> Gate[Body cap and per-IP rate limiter]
  Gate --> API[FastAPI invoke and SSE]
  MCP[MCP stdio client] --> S[Shared LangChain service]
  API --> S
  S --> V[Validate and budget]
  V --> T[Read-only LangChain tool]
  T --> P[Prompt template]
  P --> M[Local or OpenAI chat model]
  M --> O[Validate output]
  O --> Client
  O --> Traces[Structured JSON traces]
  Probes[Health and readiness] --> S
```

- HTTP validation protects the request schema. The ASGI limiter bounds body
  accumulation before parsing, using peer IP rather than arbitrary headers.
- The orchestration runs actual LangChain tool, prompt, model and parser
  components. A request ID connects the tool and model attempts. Tokenizer
  estimates are distinct from provider billing. Raw text and exception
  details are not persisted in request telemetry.
- The container runs as UID/GID 10001 with a preloaded tokenizer cache.
  Uvicorn handles SIGTERM, drains accepted work up to the configured
  graceful shutdown timeout, and executes the lifespan shutdown hook.
- Deployment verification uses a unique run ID for names and labels.
  Stable and intentionally unready candidate images use the same resolved
  base digest. Liveness/readiness/invoke checks gate release acceptance.
  On failure the runner removes its candidate and starts the stored stable
  image ID; it records the recovery checks and shutdown logs.
- SSE uses POST with JSON and UTF-8 event framing. Successful streams end
  in a done event. Invalid chunks, timeouts and late upstream faults emit
  a terminal error event. A client can cancel; cancellation propagates.
- HTTP middleware limits do not apply to MCP stdio transport, but chain
  validation, token budgets, step limits, retry and deadlines apply there.
- The user interface has no embedded credentials, uses same-origin API calls
  and treats response text as text rather than HTML.

See README for operational limits, commands, security boundary and known
production limitations.
