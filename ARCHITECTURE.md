# Evans AI Video Studio

## Historical Phase 2 implementation plan and inspected gaps

The baseline editor has inline React mutations, a Pydantic timeline, SQLite revisions, and a saved-snapshot FFmpeg renderer. It has no backend operation allowlist, conversation records, approval plans, provider interface, or AI transaction descriptions. Add a common timeline validation/write service, then strict operation schemas and plan simulation over the existing Timeline. The Director must commit through that common revision boundary; it must not add a second renderer or timeline format.

Persist conversations and immutable proposed before/after snapshots in Alembic migration 0002. Require revision checks and explicit approval, with an additional destructive confirmation. Reuse the Zustand past/future stacks: an approved server plan becomes one history step and manual edits remain in place. Add server-side Ollama and compatible-API adapters using the existing Python httpx dependency, bounded structured responses, metadata-only context, and remote-request opt-in. Do not introduce a TypeScript LLM runtime into the Python API.

The Phase 2 baseline verification covered deterministic provider/operation/API/undo regressions, real local Ollama interaction, and browser approval → undo/redo → reopen → actual MP4 acceptance. Phase 3 extends those boundaries below; unconfigured providers remain disabled.

## Initial implementation plan

Phase 1 builds the complete local path: project → validated uploads → canonical timeline → browser preview → saved render snapshot → H.264/AAC MP4. Next.js/React/TypeScript is the editor, Zustand holds editing state, and Tailwind with local shadcn-style Radix primitives supplies UI. FastAPI owns validation and filesystem access; SQLAlchemy and Alembic own SQLite persistence. FFprobe inspects uploads and FFmpeg creates thumbnails, audio waveforms, normalized scenes, and exports. CPU libx264 is the reliable default on this machine.

The API binds to loopback. The web server proxies `/api` to the API so the browser uses one origin. Media is served only by database ID, never caller-supplied paths. Original uploads are immutable. A persisted job queue resumes interrupted rendering after restart. Each export captures a timeline snapshot, so subsequent edits cannot change an in-progress export. A single local worker limits resource pressure.

The canonical Pydantic schema is published as JSON Schema in `packages/timeline-schema`; TypeScript mirrors its fields. Sequential visual scenes and independent audio tracks use seconds; text is a later capability. Start positions of visual scenes are derived from order and duration. Transition fades occur inside scene duration, preserving deterministic cut and music timing. The initial compositor treats source clip audio as muted; the music track is explicit.

## Work sequence

1. Scaffold and lock dependencies; implement schema, migrations, project/media APIs.
2. Build editing operations and renderer with persistent background jobs.
3. Build the media library, preview, inspector, music track, and timeline.
4. Verify operations and upload validation with API tests; run the five-photo/music real export acceptance path; test browser interactions and production build.
5. Record precise limitations and stop before Phase 2.

## Future boundaries

AI Director returns allowlisted operations, validated through the shared timeline service and confirmed before application. AIConversation and EditingPlan are now persisted in Phase 2; operations live inside immutable plan documents. Phase 3 adds separate generation providers, persistent GenerationJob and GenerationBudget entities, and optional read-only GPU infrastructure inspection. Scene/Track/Transition live in the versioned timeline document; Project, MediaAsset, Timeline revision history and RenderJob are relational entities.

## Implemented Phase 1 boundaries

- apps/web/lib/types.ts mirrors the canonical schema; lib/store.ts implements non-destructive edits, history and serialized saves. The browser reads ID-based asset URLs. components/preview.tsx synchronizes source playback and explicit audio clips. Local Radix UI primitives provide buttons and dialog focus behavior.
- apps/api/studio/schema.py is authoritative. Generated packages/timeline-schema/timeline.schema.json and /api/timeline-schema expose the contract. Extra fields, invalid numbers, incorrect tracks, foreign-project sources and out-of-bounds trims are rejected.
- studio/main.py owns body limits, Host/Origin controls, project/media APIs, revision-checked saves and export submission. studio/media.py owns argument-list subprocesses, demuxer/protocol restrictions, FFprobe validation, thumbnails and waveforms.
- studio/renderer.py processes one persisted job at a time. Scenes normalize geometry/frame rate; cumulative frame rounding prevents timing drift. Generated concat manifests contain internal relative filenames only. The final mux trims/mixes explicit audio and creates fast-start H.264/AAC MP4. CPU libx264 avoids the target machine's NVENC driver issue.
- Jobs survive restart; interruption requeues, cancellation remains terminal, and worker claiming cannot resurrect cancelled jobs. Up to three active/pending jobs limit resource pressure. Progress advances at completed scene boundaries, rather than individual frames.
- Saved timelines produce Revision records. The initial schema uses an explicit migration. Originals are never modified; application-owned files are removed through project deletion.

The API uses port 8765 because port 8000 belongs to another application on this machine. Next.js proxies /api from loopback port 3000. External services are optional: a configured LLM receives metadata after request approval; a configured ComfyUI worker receives the source photo only after generation approval. Manual editing/export remain local.

## Implemented Phase 2 data flow

The Director extends the Phase 1 timeline; it has no separate compositor or rendering format:

1. DirectorPanel flushes pending manual autosave and sends instruction, revision, selected stable scene ID and optional single-request remote consent.
2. director.py builds bounded metadata-only context and recent conversation. Provider settings/credentials remain in the backend. LLMProvider has LocalOllamaProvider, OpenAICompatibleProvider and dependency-injected MockProvider implementations. Runtime configuration cannot select MockProvider.
3. The model returns structured data, never executable tools. director_schema.py validates an explicit discriminated operation union. Every operation discriminator is the first schema property, matching Ollama's constrained JSON emission order.
4. director_operations.py simulates operations against a deep copy of the existing Timeline. timeline_service.py reuses canonical bounds, project/media ownership and source-trim validation. Failed or unsupported plans produce no timeline mutation.
5. EditingPlan stores revision, immutable before/after snapshots, operation data, generated human-readable changes, affected IDs, destructive flag and provider/model names. AIConversation stores user/assistant/error/event entries. Neither table stores credentials.
6. Apply checks project ownership, pending state, exact saved revision/snapshot and destructive confirmation. The canonical timeline, Revision description, plan status and conversation event commit in one SQL transaction. Failure rolls everything back. A rejected plan remains non-executable.
7. The frontend adds the returned saved timeline to the existing Zustand past/future history as one step, preserving earlier manual steps. Undo/redo uses the original autosave path. Pending plans become stale after any saved timeline edit; edits during model generation are rejected on the backend as well.
8. The unchanged FFmpeg renderer exports the resulting saved snapshot. Phase 3 generation uses a separate proposal path; Phase 4 beats remain explicitly unavailable.

AIConversation and EditingPlan are introduced by migration 0002; Revision gains description and optional plan ID. Existing projects/media and revision snapshots are preserved. Project deletion cleans the new rows together with Phase 1 data.

### Resource and request boundaries

One model request may run at a time. Full HTTP inference is bounded by the configured deadline (5–300 seconds); replies are capped at 128 KB on the wire and 100,000 decoded characters. Plans allow up to 100 operations and the existing one-hour/500-scene/16-audio limits. Context is capped at 24,000 characters; recent complete conversation turns have an additional whole-prompt budget. The initial Ollama configuration uses four CPU threads, no GPU, an 8192-token context and a short keep-alive.

Next.js proxyTimeout is 330 seconds, exceeding the backend's maximum deadline; otherwise the standard 30-second rewrite proxy would terminate valid local CPU inference. There are no automatic model retries, no HTTP redirects, no startup model calls and no paid verification requests. Ollama is loopback-only. Remote compatible endpoints require HTTPS, backend opt-in and a fresh request approval in the browser; no media bytes or filesystem paths are sent. Context filenames and conversation are untrusted data, while operation validation and revision checks remain authoritative.

## Phase 3 generation boundaries

### Additional OpenAI Director provider

`llm_openai.py` implements the existing LLMProvider interface using the official OpenAI Python SDK / Responses API. Per-request provider selection retains the environment default and original Ollama/compatible providers. The SDK is configured for the fixed official endpoint, no retries/redirects, metadata-only input, `store=false`, a maximum output budget, standard tier and no tools. Strict-output schema adaptation is separate from canonical operation validation. Responses still create plans or unsubmitted GPU proposals through the existing routes; model calls never apply edits.

Migration 0004 adds a separate DirectorBudget / DirectorUsage ledger without changing GPU job tables or workflows. Approval-bound request caps reserve atomically before cloud inference; reported token usage settles conservative cost estimates, while missing usage retains the reservation. Usage survives project deletion and restart. The UI selects providers, resets remote consent, tests metadata-only connectivity and shows budgets/tokens. Details and limitations are in OPENAI_DIRECTOR.md. This does not introduce media transmission, a second conversation engine or a second editor.

`studio/generation/schema.py` defines strict application requests. `workflow.py` maps semantic roles into one built-in graph; arbitrary graphs and custom code imports are not accepted. The frozen graph hash and model/workflow versions bind each quote. Published contracts live in packages/timeline-schema and resources/generation.

Two explicit backend profiles now select the legacy 0.3.59 graph or the 0.44.0 dynamic SaveVideo graph. The latter sends dotted `format.codec` API inputs. Each profile has a separate workflow version/hash, and profile changes invalidate pending approval fingerprints. Readiness expands declared dynamic branches, checks required inputs/enums/model names and rejects unsupported versions. It does not attest source commit identity. A 640×352 trial resolution is allowed alongside the existing resolutions. Confirmed remote execution errors become failed; ambiguous submissions remain interrupted without resubmission. Cancellation during output download cannot be overwritten by the next lifecycle transition.

`providers.py` implements VideoGenerationProvider and ComfyUIProvider independently of infrastructure.py's GPUInfrastructureProvider/RunPodInfrastructureProvider. Test mocks require dependency injection and cannot be selected via environment configuration. RunPod calls are read-only; generation uses ComfyUI directly.

`service.py` persists unsubmitted proposals and quotes. Approval binds upload/spending consent, destination, rate, timeout and graph. The durable budget ledger reserves the approved cap with a single-active-job compare-and-swap. A started remote job retains its reservation because provider billing is unknown. No internal budget guarantees a provider billing stop; actual cost is nullable.

`worker.py` records the stable job UUID and submission intent before the remote POST. Lost acknowledgments reconcile through history/queue; they never trigger another submit. Clean shutdown and uncertain state require explicit resume. HTTP polling and optional WebSocket progress are bounded; targeted cancellation avoids interrupting unrelated workers. A removed worker can be acknowledged through abandon-monitoring, which releases only the local slot and retains cost reservation.

`validation.py` retains original output, decodes/probes it, creates a separate CPU H.264/yuv420p proxy and thumbnail, and stores settings/provenance. Unreviewed or rejected output is excluded from the normal library and rejected by canonical timeline validation. Acceptance does not insert; explicit insertion/replacement uses the existing revision transaction, undo history and renderer. The original source photo and music are preserved. Generation history/output survives timeline undo.

Migration 0003 preserves existing projects and adds jobs, budget reservations/active slot and asset metadata. Project deletion refuses unresolved generation jobs and retains the budget ledger. One API process and one generation worker are supported. This remains a loopback single-user editor; worker authentication does not provide multi-user application authentication.
