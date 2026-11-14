# OpenAI GPT in the AI Director

OpenAI is an additional `LLMProvider` implementation using the official pinned Python SDK and Responses API. Ollama and the compatible API remain available. Existing conversation, operation validation, generation proposals, plan approval/rejection, stale protection, timeline history and renderer are reused. The Phase 3 GPU adapter/workflows are unchanged.

## Configure on Windows

Install dependencies from the updated lockfile for a fresh checkout. The recommended setup is the project-root `.env` file. FastAPI loads it at startup through python-dotenv; existing shell variables take precedence. `.env.example` remains a template and is not loaded itself. The root `.env` is ignored by Git and is outside the frontend app directory.

Open `.env` in the project root and fill in `OPENAI_API_KEY=your-key`. It already includes the model, example rates and budget limits; confirm the rates below. Save it, stop Studio with Ctrl+C, and launch Studio again. Then choose OpenAI GPT (Cloud) in the Director. No startup inference occurs.

Alternatively, use a PowerShell 7 session:

```powershell
Set-Location 'C:\Users\ASUS\Documents\- Projects\Evans AI Video Studio'
$env:OPENAI_API_KEY = Read-Host 'Enter your OpenAI API key' -MaskInput
$env:EVANS_OPENAI_MODEL='gpt-6-luna'
$env:EVANS_OPENAI_INPUT_USD_PER_MILLION='0.10'
$env:EVANS_OPENAI_OUTPUT_USD_PER_MILLION='0.50'
$env:EVANS_OPENAI_REQUEST_BUDGET_USD='0.05'
$env:EVANS_OPENAI_SESSION_BUDGET_USD='1'
# Optional default; the UI can also select OpenAI explicitly:
$env:EVANS_LLM_PROVIDER='openai'
.\.venv\Scripts\python scripts\dev.py
```

The price examples are standard GPT-6 Luna rates published when checked on November 14, 2026. Confirm the current rates before use and update them whenever changing model or pricing. No pricing defaults are hardcoded. Missing rates block inference but allow connection testing. The model is configurable with `EVANS_OPENAI_MODEL`; no automatic model fallback occurs. API-project access still needs to be checked. [Model capabilities and pricing](https://developers.openai.com/api/docs/models/gpt-6-luna).

Keep keys out of frontend JavaScript, `NEXT_PUBLIC_*`, screenshots, Git and command files. The provider reads only `OPENAI_API_KEY`; compatible-API keys remain separate. `.env` variants are ignored by Git. The SDK destination is explicitly `https://api.openai.com/v1`; environment base-URL/proxy settings cannot redirect its requests. No cloud inference happens at startup, project load, provider selection, plan approval, undo or export.

If Studio is already running, close its launcher with Ctrl+C and start it from the configured shell. Starting a second copy on occupied ports will fail. Existing database migration 0004 is applied at backend startup, preserving projects and adding only Director usage/budget tables.

## Use it

1. Open a project and the **AI Director** tab. Select **OpenAI GPT (Cloud)** or **Ollama (Local)** under **AI Provider**. Provider selection affects future requests; existing conversations and plans remain.
2. Click **Test connection**. OpenAI uses SDK `models.retrieve` (GET model metadata), checking authentication/model access without generating text or sending project context. This does not prove Responses/structured-output inference capability. Ollama reads `/api/tags` and confirms the installed model; it never downloads a model. Missing credentials/model access, connection failures and quota errors are shown without provider response bodies or keys.
3. For OpenAI, review the model, per-request cap, persistent session usage/reservations and data disclosure. Check the single-request consent box, then Send. It approves the transmission of instruction, recent conversation and compact project metadata up to the displayed cap. Consent resets after every request and provider change.
4. GPT returns a structured editing proposal. Inspect the plan, Apply or Reject, then use ordinary Undo/Redo. Destructive confirmation and stale-plan protection still apply. A generation instruction creates an **unsubmitted** AI Motion proposal; GPU upload/spending approval remains separate.

The metadata context includes scene IDs/order/durations/transforms, media names/type/dimensions/duration, selected scene, soundtrack settings and recent conversation/plans. No photo/video/audio bytes, backend filesystem paths or API keys are attached. Media analysis/upload is not added by this change. If media input is added later, it must have a separate explicit need and upload approval. Responses use `store=false`; conversation state remains in the app's existing database, rather than OpenAI-hosted conversation IDs.

## Spending and usage

- The default app ceilings are USD 0.05 per request and USD 1 per persistent accounting session, configurable on the backend. These are limits, not model prices. `EVANS_LLM_MAX_TOKENS` caps output (128–4096); the same configured deadline remains 5–300 seconds.
- Before SDK inference, the app calculates a conservative input-token estimate from serialized UTF-8 bytes plus schema/protocol overhead and a 1.25× input-price allowance. It includes the maximum output tokens and rejects unknown rates or an estimate above the approved cap. This is an estimate, not a provider-attested token count.
- An atomic persistent ledger reserves the **approved cap** before dispatch. Requests have unique IDs; repeating an ID cannot trigger a second API call. One Director request runs at a time. The SDK has `max_retries=0`, redirects disabled, standard service tier and no model tools. Errors never cause paid fallback or automatic resubmission.
- Returned SDK token usage (input, output, cache and reasoning details when available) is retained even for refused/incomplete/invalid plans. With usage, the reservation is replaced by a conservative rate-based charge estimate. Cached/reasoning details are included in the totals, not billed twice. The panel shows recent tokens and total accounted/reserved dollars.
- Missing usage after errors/timeouts or a process crash retains the full reservation. That is deliberately not interpreted as a free request. Budget records survive restarts and project deletion. The accounting session defaults to `openai-initial`; change it only after reconciling provider usage, not to conceal charges.
- Configured prices, text-token estimates and reservations cannot guarantee an OpenAI invoice cap. Verify billing in the OpenAI project. Actual costs, taxes, pricing changes and requests made elsewhere are outside this ledger. No API key or prompt text is stored in usage records; the existing conversation retains the instruction locally.

## API additions

- Existing `/api/director/status` and `/api/projects/{id}/director/messages` accept `?provider=openai|ollama|compatible`; omission retains the backend default. The status response includes provider choices and optional OpenAI `spend` summary, without network access or keys.
- `POST /api/director/test-connection?provider=openai` reads model metadata only. The Ollama variant checks installed local models. The original compatible protocol remains usable; its connection-test button is disabled because no universal metadata endpoint is assumed.
- OpenAI message requests additionally require `allow_remote=true` and `max_cost_usd` within the configured request cap. The browser generates a unique `request_id`. Requests without consent, rates or budget headroom are rejected before SDK inference.
- The adapter derives a strict Responses JSON schema from `DirectorReply`: discriminated `oneOf` becomes `anyOf`, constants become enums, defaults/discriminator metadata are removed and every property becomes required. The canonical Pydantic schema and semantic validation remain authoritative after the response. No model tool executes an edit.

## Offline verification

No billable OpenAI requests were authorized or run. Backend tests use the **actual official SDK with a local mock HTTP transport**. The separate browser harness uses temporary data and synthetic media:

```powershell
# Terminal 1, project root:
$env:EVANS_TEST_API_PORT='8766'
.\.venv\Scripts\python scripts\test_openai_server.py

# Terminal 2, apps/web:
$env:EVANS_ISOLATED_TEST='1'
npm run build
$env:PORT='3001'
npm run start

# Terminal 3, apps/web:
$env:EVANS_TEST_BASE_URL='http://127.0.0.1:3001'
$env:EVANS_TEST_OPENAI_MOCK='1'
$env:EVANS_TEST_GENERATION_MOCK='1'
npm run test:e2e
```

This fixed isolated mode uses a separate `.next-verification` build and API port 8766, preserving normal instances on 3000/8765. Test fixtures cannot be enabled through production provider settings. Mock results do not verify a real GPT response or real GPU generation. Real inference testing remains pending explicit user approval; connection metadata access alone is not full inference acceptance.

Primary references: [official Python SDK](https://github.com/openai/openai-python), [Responses API](https://developers.openai.com/api/reference/resources/responses/methods/create), [Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).
