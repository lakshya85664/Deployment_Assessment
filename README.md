# Topic 17 — Implement Deployment in Code

This lab ships a LangChain service with validated invoke and SSE streaming APIs,
separate probes, request bounds, a non-root image, and a controlled bad-release
rollback. It includes a real MCP stdio server and browser dashboard. Local
deterministic inference is for reproducible integration checks; live OpenAI
is an explicit opt-in.

## Windows CMD setup

```cmd
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
```

Set the OpenAI key privately in .env only for live integration. Do not commit
.env or copy secrets into an image. The requirements file pins direct
dependencies; do not replace it with an unqualified Windows pip freeze.
The Docker verification saves the resolved Linux package versions separately.

## Task verification

From the project root:

```cmd
python -m pytest tests -v > evidence\pytest_output.txt 2>&1
type evidence\pytest_output.txt
python -m tasks.verify_local > evidence\local_verification.txt 2>&1
python -m tasks.mcp_smoke > evidence\mcp_smoke_output.txt 2>&1
python -m tasks.verify_deployment > evidence\docker_rollout_output.txt 2>&1
```

The Docker command builds two isolated releases, runs their HTTP checks,
verifies UID 10001, records the registry digest and image IDs, rejects the
bad candidate and restores the original immutable image. It stops/removes only
containers it created. Port 18117 must be free; use --port 18118 if needed.
The first build pulls Python and packages and may take several minutes.
No global prune or pre-existing container changes are performed.

Optional real OpenAI integration (requires a valid private key in .env):

```cmd
python -m tasks.verify_local --live > evidence\live_integration.txt 2>&1
```

| Task | Evidence generated on success |
|---|---|
| HTTP invoke/stream | reports/task1_http.json |
| Containerisation | reports/task2_container.json, build logs and Linux dependency inventory |
| Health/readiness | reports/task3_health.json |
| Limits | reports/task4_limits.json |
| Rollout | reports/task5_rollout.json, container logs |
| Guardrails | reports/guardrails.json |
| MCP | reports/mcp_smoke.json |
| Live OpenAI | reports/live_integration.json |
| Tests | evidence/pytest_output.txt |

## Interactive deployment lab

```cmd
python -m uvicorn src.api:app --host 127.0.0.1 --port 8017 --no-access-log --no-proxy-headers --timeout-graceful-shutdown 35
```

Open http://127.0.0.1:8017/ for the dashboard or /docs for the interactive
OpenAPI interface. No Streamlit dependency is required. In another terminal:

```cmd
curl http://127.0.0.1:8017/healthz
curl http://127.0.0.1:8017/readyz
curl -X POST http://127.0.0.1:8017/v1/ask -H "Content-Type: application/json" -d "{\"question\":\"Explain deployment\"}"
curl -N -X POST http://127.0.0.1:8017/v1/stream -H "Content-Type: application/json" -d "{\"question\":\"Explain deployment\"}"
```

The API and MCP server default to deterministic local inference. To use the
live API set MODEL_MODE=live in the environment and supply OPENAI_API_KEY
privately. The live readiness probe checks the provider model endpoint with
a short timeout rather than relying solely on the presence of a key.

### Docker manual run
```cmd
docker build -t deployment-assessment:1.0.0 .
docker run --rm -p 127.0.0.1:8017:8000 deployment-assessment:1.0.0
```
For stronger build identity, use the automated verifier, which resolves the
pinned Python tag to a registry digest and passes that digest into both builds.
The direct dependencies are version-pinned. For a fully locked future build,
review and promote the captured Linux dependency inventory to a tested
platform-specific lock file; a tag alone or a direct dependency pin does not
guarantee byte-identical rebuilds. Rollback uses the actual stable image ID,
not a rebuild of the stable tag.

### Deployment and rollback
1. Build a candidate image; never overwrite the known-good release reference.
2. Start the candidate, check liveness, readiness and a functional invoke.
3. A failed readiness or invoke blocks promotion. Stop the bad candidate with
   its graceful-stop deadline and restore the previous image ID.
4. Verify version, readiness and invoke again. Keep the build and service logs.
The demonstration intentionally sets FORCE_NOT_READY=1 in a candidate release.
This is an isolated stop/start lab, not a zero-downtime load-balanced rollout.

## Limits and security
- 30 requests/minute per direct client IP, fixed-capacity sliding window.
- 8 KiB body limit, streamed body counting, schema rejects unknown fields.
- Body read and chain execution each have a 30 s deadline. Individual call
  attempts have a 10 s timeout, at most three retry attempts; six total hops.
- 1,000 input tokens and 200 output tokens by default; exact text tokenizer
  counts plus conservative prompt framing allowance, not provider billing.
- SSE validates each cumulative prefix before its delta is emitted. An error
  event terminates a failed stream; earlier valid deltas cannot be recalled.
  Streaming model retries are prohibited after the first emitted delta.
- Liveness checks process response, readiness checks storage/tokenizer/model
  or provider access. Model credentials are environment-only.
- Per-process rate limit uses the direct peer IP, ignores spoofed forwarding
  headers and does not claim to enforce distributed limits.
- Local lab has no public authentication or TLS; bind to loopback. Use a
  trusted gateway, authentication, TLS, shared rate limiting and persistent
  observability before internet deployment.

## Reflection (review and personalize after actual execution)

Deployment requires more than a successful chain invocation. A service must
expose a stable contract, behave predictably under invalid or excessive
requests, and make failures understandable to another operator. I separated
the application configuration, orchestration, HTTP surface, MCP interface,
container packaging, and rollout verification so each concern can be tested
independently.

The invoke endpoint validates its request before executing a prompt, tool and
chat model. Streaming exposes incremental text using server-sent events. Since
streaming has already committed a response when a late fault occurs, the
protocol uses an explicit error event instead of misleading the caller into
thinking the stream completed successfully. A bounded output budget and
validation protect both execution modes.

Liveness and readiness answer different questions. Liveness indicates that the
server is responding, whereas readiness exercises dependencies necessary to
perform work. The deliberately faulty release remains alive but reports that it
is not ready. This is useful because an alive process should not automatically
be considered eligible for traffic. The rollback runner records the previous
image identity and restores that exact image after the bad release fails its
checks. It confirms that the recovered service answers requests again.

Container identity, explicit dependency versions, a non-root runtime, and
environment-based secrets make deployment more predictable. I retained the
resolved Linux dependency inventory because the versions selected on Windows
cannot simply be assumed to work identically in a Linux container. The
automated runner verifies real Docker behavior rather than merely checking the
Dockerfile text.

The current implementation is a single-process lab with isolated local
containers. It does not provide zero-downtime traffic switching, distributed
rate limiting, identity-based authentication, TLS, or centralized durable
telemetry. A production service should add those features, use a fully tested
transitive dependency lock, configure monitoring and persistent retention,
and establish release approval and rollback procedures. Actual test outputs
and runtime artifacts should be used to verify each claim before submission.

## Actual tests
Append the generated pytest output here after execution. No results are
pre-filled. Review the reports and traces and confirm that all required
commands completed before publishing.

## Submission
Include source, requirements, README, docs, traces, reports and evidence. Do not
publish .env, tokens, credentials or real personal data. Submit public GitHub
repository and Loom/YouTube links, plus optional final report.
