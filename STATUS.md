# Status — Phase 3 implemented, pending real GPU validation

Phase 3 implementation and deterministic verification are delivered. **The user reports successful standalone real Wan2.2 generation on their 4090 pod; full application-to-worker acceptance remains unverified.** Codex has not provisioned cloud resources or submitted paid GPU jobs. Phase 1 and Phase 2 remain available. Smart Motion remains camera animation. Stopped before Phase 4.

## Phase 2 implementation

- AI Director inspector tab: persisted conversation, selected-scene context, suggestions, plans, highlighted scenes, apply/reject, progress/errors and undo.
- LLMProvider abstraction with local CPU Ollama and compatible-API adapters; dependency-injected MockProvider is test-only. Missing configuration is explicit. Remote requests require backend opt-in plus individual user approval; credentials and media bytes stay out of browser model calls.
- Strict typed operation allowlist: duration, camera motion, fade-through-black, reorder, delete, duplicate, replace, properties, video trim, audio settings, duration matching, add media and guarded AI undo.
- Shared timeline validation/revision writes, transactional plan approval, stale-plan rejection, source ownership/bounds and destructive confirmation. The existing renderer is unchanged.
- Migration 0002 persists conversation/plans and edit descriptions. AI batches are one undo step; manual history is preserved. Undo/redo provenance is validated and persisted.
- Start Studio with Local AI.cmd configures the already installed llama3.2:3b model on loopback without modifying system environment or downloading models.

Phase 2 checks: **37 backend tests pass**; TypeScript and the **production build pass**. The full Playwright suite passes **all 7 tests**, including genuine Ollama requests, single/batch approval, undo/redo, save/reopen and two MP4 exports. The final local model was llama3.2:3b; both exact acceptance commands produced plans without clarification in the successful run. No browser page errors were recorded. A separate production-frontend run passed all **6 default tests**, skipping the explicitly opt-in real-model test already verified above. HTTP 200, model settings, persisted approved plans and undo/redo provenance were also checked after restarting both services.

The actual single edit contains **18.000 seconds of H.264/AAC**; the batch contains **25.000 seconds of H.264/AAC**, five five-second scenes with animated zoom_in. Tests decode both outputs; the single-scene test compares decoded pixels across the extended scene interval and the following scene. Batch frames at 0.5 and 4.5 seconds differ (mean pixel difference 3.941), confirming actual rendered camera motion. The final batch test waits for its exact new render job, avoiding an older completed download. The original ten-second fixture audio is preserved; the renderer pads the remaining duration with silence rather than looping or inventing music.

Phase 2 review artifacts: data/phase2-single.mp4, data/phase2-batch.mp4, data/phase2-director.png and data/phase2-report.json. The report identifies the preserved **Director acceptance sample - verified** project and real provider/model. Inputs are the same clearly synthetic images and test tone used for controlled Phase 1 verification. Disposable test projects were removed; the original Phase 1 sample is retained.

Phase 2 modules: studio/llm.py (provider adapters), director_schema.py (operation contracts), director.py (bounded context/prompt), director_operations.py (canonical-timeline plan simulation), director_routes.py (conversation/approval APIs), timeline_service.py (shared validation/revision persistence), migration 0002, DirectorPanel and director types, Zustand history/provenance, next.config proxy timeout, shared Director JSON Schema, local-AI launcher, backend/frontend tests and configuration documentation.

Important limits: the installed 3B model runs on CPU and may need a clarification or rephrasing. Its output is never trusted or applied automatically. Real compatible-provider verification was not authorized; that adapter is covered by deterministic HTTP mocks only. Large-project context is bounded, and most individual operation variants are covered by deterministic tests rather than a full live-model benchmark. Conversation inference is request-based, not a persistent background generation job. GPU generation and beat detection remain unavailable.

## Retained Phase 1 functionality

- Responsive Next.js editor: media library, preview, scene settings, sequential visual timeline and independent music track.
- SQLite/SQLAlchemy project persistence, Alembic migration, creation/open/rename/delete, revision conflict checks and autosave.
- Multiple uploads; content/type/size validation; restricted FFmpeg demuxers/protocols; immutable uploaded copies; thumbnails, metadata, waveform overview and missing-file detection.
- Scene selection, drag reorder, trim, split, duplicate, remove, replace, duration, fit/fill, base zoom, Smart Motion (zoom/pan), and fades through black.
- Music source trim, timeline start, volume, fades, synchronized playback and duration-based scene matching. Originals stay unchanged.
- Play/pause, seek, timestamp, full-screen source preview, and authoritative completed MP4 preview.
- Session undo/redo, saved revision history, reopen, keyboard shortcuts, and a warning before closing unsaved work.
- Real CPU FFmpeg H.264/AAC MP4 export: 720p/1080p, 24/25/30/60 fps, saved snapshots, progress, download, cancellation, timeouts and errors.
- Persistent single-process render queue, interrupted-job recovery, bounded queue and temporary-file cleanup. NVENC is not required.
- Start Studio.cmd / scripts/dev.py launcher; installed dependencies and lockfiles; setup instructions in README.md.

## Phase 1 verification record

Story: create project → import five synthetic images and one audio fixture → edit/reorder/motion → autosave → reopen → export → decode/play the actual MP4.

| Boundary | Result | Evidence |
| --- | --- | --- |
| UI and interactions | Pass | Playwright operates upload, motion, fade, duration matching, duplicate, split, undo/redo, drag reorder, play/pause and export controls. |
| Browser → API | Pass | Real multipart uploads and revisioned timeline PUT. A polling assertion checks autosaved scene order in the API before manual Save. |
| API → persistent data | Pass | Migrations, conflict rejection, revision history, missing sources, cleanup and reopen. API restarted; saved acceptance project remained available. |
| Renderer → output | Pass | Actual decoded frames/audio: codecs, pixel-based scene ordering, camera-frame changes, non-silent audio and synchronized duration. Both 720p photo/music and 1080p trimmed-video exports verified. |
| Output → browser | Pass | MP4 metadata loaded, 1280×720 confirmed, playback time advanced in Chromium. |
| Responsive layout | Pass | No document overflow at 390×844; desktop screenshot inspected at 1440×950. |

Final checks:

- Backend: **12 passed**, including queue restart recovery, cancellation, active-job deletion guard, upload limits and hostile Origin/Host rejection.
- Frontend: **4 passed**: two browser scenarios plus split/history and serialized-autosave regressions. Final run used the production Next.js build.
- TypeScript check and production build: passed. npm install audit: zero reported vulnerabilities.
- Launcher smoke test: both servers started, frontend returned HTTP 200, API was healthy, and the five-scene/music project survived a full restart. Ctrl+C stopped the servers.
- One non-failing dependency warning: Starlette TestClient advises migrating its httpx test transport to httpx2 in a future update.

Review artifacts (ignored local data):

- data/acceptance.mp4: **10.000 s H.264 1280×720 at 30 fps; 10.000 s AAC audio**.
- data/acceptance-report.json: saved project and FFprobe stream report.
- data/acceptance-editor.png and data/acceptance-export.png: browser screenshots.
- Latest Browser acceptance project retained with five scenes, soundtrack and export. Fixtures are synthetic landscapes and a generated tone; no user photographs or commercial music were supplied.

The in-app browser access host was unavailable. Requested automated interaction tests used locally installed Playwright Chromium and passed. Verification servers were stopped; launch the application using Start Studio.cmd.

## Scope and remaining work

- Phase 2 Director is implemented and verified; its provider/semantic limitations are listed above.
- Phase 3 ComfyUI orchestration and spending safeguards are implemented. Real worker installation, measured pricing/runtime, GPU compatibility and generated-motion quality remain pending; no paid run has been authorized.
- Beat/tempo analysis and music-aware planning remain Phase 4. Match Music currently uses duration only.
- Text/subtitles, parallax, cross-dissolves, layered video compositing, alternate aspect ratios, 4K, HEVC, character consistency and extension remain later work.
- Photos/videos share one sequential visual lane. Explicit soundtrack audio is mixed; embedded source-video audio is muted. Multiple music clips may overlap, but the first UI is not a full mixing workstation.
- Browser source preview depends on codec support and is approximate at frame boundaries. MOV/unusual codecs may require the completed MP4 preview. Generated assets receive normalized H.264 proxies; ordinary imported video is not automatically transcoded.
- Tested exports are short acceptance cases. Five-minute/one-hour performance, 500-MB uploads and the full codec/frame-rate matrix have not been benchmarked. Individual render steps stop after 15 minutes and report failure.
- Persisted history contains saved snapshots. Changes within one autosave interval remain separate session undo steps but become one persisted revision. History/exports are retained until project deletion.
- One local user and one API process. No authentication, remote hosting, PostgreSQL deployment, installer packaging or automatic cleanup quota is claimed.

## Phase 3 implementation and evidence

- Interchangeable generation/infrastructure interfaces; real ComfyUI HTTP/WebSocket adapter, allowlisted versioned Wan2.2 TI2V-5B graph, required-node/model checks, authenticated remote endpoint or secure loopback SSH tunnel. RunPod integration reads existing-pod metadata only.
- Migration 0003 persists generation jobs, immutable settings/quotes, approval-bound endpoint/workflow configuration, budget reservations and a single active submission slot. Restart reconciliation never blindly resubmits an ambiguous remote request. Bounded retries, targeted cancellation, deadlines, explicit resume and cleanup acknowledgment cover interruption.
- AI Motion controls, cost/upload consent, progress, separate original/proxy output, preview, motion-review acceptance/rejection, regeneration/comparison/history and explicit insertion/replacement. The Director creates validated proposals only. Existing timeline validation, one-step undo/redo, persistence and FFmpeg/music export are reused.
- FFprobe and frame decoding validate video geometry, fps, frame count, duration and browser proxy. Human review is still required to distinguish genuine object motion from camera movement. Mock footage is labeled test-only throughout.
- **55 backend tests passed**, including provider wire contracts, budget/approval, lost acknowledgments, restart recovery, retries, cancellation, timeout, invalid outputs, generated-media undo/reopen and real local FFmpeg export with explicit music.
- Isolated browser verification: **8 passed, 1 skipped** (optional real Ollama repeat). This includes a mock generation result through consent, preview, acceptance, insert, undo/redo, reopen and decoded MP4 export. Phase 2's prior real Ollama evidence above remains historical evidence, not a new GPU test.
- Final production frontend verification: **7 default tests passed, 2 opt-in tests skipped** (real Ollama repeat and isolated mock). A separate production-mode generation run passed **both generation tests**, with explicit soundtrack settings preserved across insertion/undo/reopen and H.264/AAC export decoded with A/V duration alignment below 0.1 seconds. TypeScript and optimized production build passed. The Director/generation backend subset passed **43 tests** after the final prompt correction; the complete backend suite passed **55 tests**. The only backend warning is the existing Starlette/httpx test-transport deprecation.
- Model/dependency/workflow pins and exact manual setup are in MODEL_SELECTION.md, GPU_SETUP.md and GENERATION_API.md. Worker constraints are a reference environment: no GPU installation, transitive dependency freeze, VRAM/speed benchmark, actual cloud cost or generative quality was validated here.

Local artifacts `data/phase3-mock-editor.png` and `data/phase3-mock-export.mp4` are mock acceptance evidence only. They are not genuine AI generation. The optional real acceptance helper refuses mock output and requires separate cost/upload consent and human motion confirmation. Phase 3 cannot be marked complete until that real workflow passes. Phase 4 has not begun.

## ComfyUI 0.44.0 integration update

The user confirms previously verified ComfyUI 0.44.0 at pod commit `95111fcf1c63ebc27ae96cb6577fe4a1a1847b5b` and completed real Wan2.2 TI2V-5B generation on an RTX 4090 24 GB, PyTorch 2.13.0+cu132: 640×352, 49 frames, 24 fps, 20 steps, CFG 5, uni_pc/simple, all model hashes passed. This establishes user-confirmed standalone worker success, not application end-to-end acceptance. Development proceeds against the official 0.44.0 contract, whose upstream source reference is `2c75dc1b379a59e0880619d029607af5169a62ef`. The pod is now stopped. Remote-origin confirmation is deferred to the next authorized GPU testing session; it is not a development blocker.

- Added explicit `comfy-0.44.0` profile and separate workflow graph/hash/version. Its SaveVideo uses dynamic dotted `format.codec` API inputs. Legacy 0.3.59 behavior/fingerprint remains the default. Profile changes invalidate pending approvals; no arbitrary workflow import was introduced.
- Added 640×352 API/Director/UI support. Readiness checks selected dynamic branches, H.264/MP4 enums, required inputs and model filenames. Confirmed remote execution failures release the active slot while retaining unknown-cost reservations. Cancellation during download cannot import the result; lost WebSocket connections fall back to polling and can reconnect.
- Acceptance helper now supports read-only `--preflight-only`, defaults to the small 49-frame profile and requires an existing reviewed job ID before spending/upload approval. It verifies explicit music preservation and avoids duplicate insertion of the same accepted output. Browser preview/undo remain explicit manual signoff items for the real run.
- **Final verification: 70 backend tests passed; 8 production-mode browser tests passed, 1 optional real Ollama repeat skipped; TypeScript and optimized build passed.** New compatibility tests cover both wire formats, mismatched versions/contracts/models, profile-bound consent, progress, failures, cancellation races, low-resolution replace/reopen/music export and safe helper behavior. Browser tests use an isolated temporary API/database and synthetic test-only footage at 640×352. One existing Starlette/httpx transport deprecation warning remains.
- Updated GPU_SETUP.md, MODEL_SELECTION.md, GENERATION_API.md, .env.example, README/architecture, generated JSON schemas/graphs and source-reference/reported-environment manifests. The working pod was not modified, upgraded or downgraded. No GPU request, provisioning, paid job or paid video API was initiated. Verification servers were stopped.

Next authorized GPU session: select the 0.44.0 profile and run documented read-only readiness checks against the live SaveVideo contract. Confirm remote origin when available, without treating it as a development prerequisite. Separately authorize one reviewed proposal, then preview real object motion, accept/reject, insert/replace, undo/redo, reopen and export/play with original audible music. Until that passes, Phase 3 remains **implemented, pending full application-to-GPU acceptance**. Phase 4 has not begun. No pod restart or paid generation is authorized by the user's source-confirmation clarification.

## OpenAI Director provider extension

- Added the official OpenAI Python SDK **3.51.0** and Responses API as an interchangeable provider. The initial model is `gpt-6-luna`, configurable through `EVANS_OPENAI_MODEL`, subject to API-project access. Existing Ollama and compatible providers remain available. The UI adds OpenAI GPT (Cloud) / Ollama (Local) selection and explicit connection testing. Connection tests retrieve model metadata only, without inference or project context.
- `OPENAI_API_KEY` stays on FastAPI. Fixed official SDK endpoint, no retries/redirects, standard service tier, metadata-only messages, `store=false`, no tools. The existing editing schema is adapted to strict Responses JSON then revalidated through canonical Pydantic/operation validation. Plans still require Apply, destructive confirmation and an unchanged revision. OpenAI generation replies create only unsubmitted Phase 3 proposals; GPU files/workflows/provider behavior were not changed.
- Migration 0004 adds durable Director usage/reservation tables. Cloud requests require fresh metadata/spending consent, a cap, configured current rates and session headroom. Unique request IDs prevent duplicate dispatch. Reported tokens settle conservative estimates; unknown costs retain the approved reservation. Usage survives restart/project deletion. The UI shows caps, accounted/reserved usage and last request tokens. These estimates do not guarantee a provider invoice cap.
- **Final checks: 89 backend tests passed; 10 production-mode browser tests passed, 1 optional real Ollama repeat skipped; TypeScript, optimized production build and `pip check` passed.** SDK tests use its real serialization with a local mock HTTP transport. New coverage includes schema adaptation, missing keys, model selection/access errors, consent/rates/caps, duplicate prevention, persistent limits, timeouts/errors/refusals/incomplete output, token accounting, approval, stale protection, undo and unsubmitted GPU proposals. Browser tests verify switching/consent reset, metadata connection test, reject/apply, undo/redo/reopen and usage display, alongside original editor/generation regressions.
- A temporary SQLite backup upgraded from 0003 to 0004 with all four existing project snapshots unchanged. The running user's database was not modified by this check. The normal Studio remains running on 3000/8765; verification used separate 3001/8766, a separate production build and temporary data. Isolated verification servers were stopped.
- Documentation: OPENAI_DIRECTOR.md, README, architecture/roadmap, .env.example, backend dependency lock and generated Director schema updated. The Director inspector now scrolls to keep the added controls reachable. Screenshot `data/openai-director-mock.png` is synthetic SDK evidence only.

**No billable OpenAI requests, real OpenAI connection tests, paid GPU jobs or provisioning were run.** Actual GPT inference remains pending explicit authorization. Restart Studio from the configured backend shell to load the new provider and apply migration 0004 to the real database. Phase 3 real application-to-GPU acceptance and Phase 4 status remain unchanged.

## One-click Publish

Added a primary **Publish** button next to Export video. It flushes current edits, submits exactly one local render through the existing saved-snapshot export API and opens a Publish dialog showing only that job's progress, cancellation, preview and MP4 download. Export video retains resolution/frame-rate controls. Submission is guarded against duplicate clicks and project changes; save/submission errors appear in the dialog. The original renderer, timeline, AI providers and GPU integration are unchanged.

Verification: **11 production browser tests passed, 1 optional real Ollama repeat skipped; TypeScript and production build passed.** The new Publish acceptance includes an immediate unsaved duration change, two scenes and an explicit music track. One click produced one decoded 3-second H.264/AAC MP4 with aligned audio/video and preserved music settings. Synthetic artifacts: data/publish-acceptance.mp4 and data/publish-acceptance.png. Backend code was unchanged; prior 89 backend checks remain the baseline. The normal running frontend returned HTTP 200 and includes the Publish label. Verification used separate ports/temp data; no paid services were invoked.

## Timeline edge trimming

Photo, video and music clips now have visible draggable start/end handles, pointer capture/touch support, live duration and waveform previews, horizontal edge scrolling and keyboard adjustment (0.1 seconds; Shift for one second). A drag commits one ordinary undo step only on release; Escape/pointer cancellation discards the preview. Concurrent timeline changes cancel the stale trim rather than overwriting newer edits. Existing clip-body selection and visual drag-to-reorder remain available.

Pure trim bounds prevent negative source trims, sub-0.1-second clips, source overrun and one-hour timeline overflow. Video/music extend only into available source material; photos can hold longer. Visual trimming ripples following scenes in the sequential lane. Music head trimming shifts source-in and timeline start together while preserving its right edge and volume; fades clamp to the new duration. The waveform displays the trimmed source region. Originals, GPU generation, Director operations, persistence schema and renderer are unchanged.

**Final verification: 15 production browser tests passed, 1 optional real Ollama repeat skipped; TypeScript and production build passed.** New tests cover source bounds, minimum duration, photo extension/hour limit, ripple timing, music start/end behavior, multiple pointer moves as one undo step, redo, persistence/reopen, keyboard trim and Escape cancellation. Existing editor/reorder, Publish, mocked OpenAI and mocked GPU flows also passed. Synthetic screenshot: data/trim-handles-acceptance.png. Testing used isolated ports/data without paid services; the user's normal Studio remains running.

## Backend .env configuration

Created a project-root `.env` containing an empty `OPENAI_API_KEY` and model/rate/cap examples. No actual secret was written or displayed. Added pinned python-dotenv to backend dependencies and startup loading in studio/config.py, before database/provider configuration; shell values retain precedence. The root file is ignored by Git and is not placed in the frontend app. Restart Studio after edits. Documentation now explains file-based setup. Backend configuration smoke check and all **19 OpenAI Director tests passed**; no inference or connection to OpenAI was made.

## User OpenAI connection verified

After the user saved credentials, restarted the stale backend/frontend to load current code and `.env`. Live official SDK model-metadata retrieval succeeded (HTTP 200) for the user's configured `gpt-5.4-mini`; authentication and model metadata access are verified. No Responses text generation was submitted and no media was transmitted. Corrected the two local token-rate settings from the earlier Luna examples to GPT-5.4 mini's published standard rates (USD 0.75 input / 4.50 output per million), preserving the API key, selected model and existing caps. The proxied browser status confirms the model and updated rates. Studio remains running on 3000/8765. Actual structured-plan inference remains pending explicit spending approval.
