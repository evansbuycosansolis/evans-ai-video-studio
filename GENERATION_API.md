# Generation API contract

All routes are local FastAPI endpoints under `/api`, proxied by Next.js. Existing Host/Origin protections apply. Credentials come from backend environment variables, never request bodies or browser JavaScript. No route accepts arbitrary workflow JSON, code, filesystem paths, or a provider URL from the model/user prompt.

| Endpoint | Purpose / mutation |
| --- | --- |
| `GET /generation/status` | Configuration, model catalog/capabilities, operator rate/time, persistent reservations. Does not contact a GPU. |
| `POST /generation/test-worker` | Explicit authenticated connectivity/version/node/model-name check and optional read-only RunPod metadata. No generation/provisioning. |
| `GET /projects/{id}/generations` | Most recent 100 job records, preserved versions/settings and review states. |
| `POST /projects/{id}/generations` | Create an **unsubmitted** proposal; `Idempotency-Key` (up to 100 characters) deduplicates identical proposal requests. Reusing a key for different parameters is rejected. |
| `GET /projects/{id}/generations/{job}` | Persisted lifecycle, remote ID, available sampler progress, quote, errors and output IDs. |
| `POST .../{job}/approve` | Explicit cost/upload approval; transactional quote/config/budget/concurrency validation; queues one submission. Idempotent re-approval does not submit another job. |
| `POST .../{job}/cancel` | Cancel local unsubmitted job, or target the known remote prompt. Never clears another worker queue or terminates infrastructure. |
| `POST .../{job}/resume` | Reconcile an interrupted job with a known prompt ID; never resubmit. |
| `POST .../{job}/abandon-monitoring` | Explicit operator cleanup acknowledgement for permanently unavailable workers. Stops local monitoring only; unknown-cost reservation stays. |
| `POST .../{job}/review` | Accept/reject a completed output. Acceptance requires explicit human object-motion review. |
| `POST .../{job}/use` | Insert/replace an accepted clip through the existing canonical timeline service, with revision checks and explicit replacement confirmation. |
| `GET .../{job}/original` | Download the preserved original worker output. Normalized H.264 editing proxies are ordinary ID-addressed assets. |

## Proposal example

```json
{
  "source_asset_id": "project-photo-id",
  "source_scene_id": "optional-existing-scene-id",
  "model_id": "wan2.2-ti2v-5b",
  "motion_prompt": "Ocean waves roll and palm leaves sway naturally.",
  "negative_prompt": "static, blurry, distorted",
  "resolution": "1280x704",
  "frames": 121,
  "fps": 24,
  "seed": 123,
  "steps": 20,
  "guidance": 5,
  "parent_job_id": null
}
```

Allowed dimensions: 640×352 (small acceptance test), 1280×704 and 704×1280. Frames remain 49/81/121 at 24 fps. Duration is frame count / fps. Seeds are JavaScript-safe integers; steps 10–40 and guidance 1–8. Regeneration creates a new proposal; outputs are never overwritten across job IDs.

The operator selects `EVANS_COMFY_PROFILE=comfy-0.44.0` for the dynamic SaveVideo contract, or default `comfy-0.3.59` for the original graph. Profiles are backend allowlists. Jobs store the selected workflow version; quote fingerprints bind its version/hash. Changing profile invalidates pending approvals. `/generation/test-worker` validates exact version, required inputs, selected dynamic branches/enums and model filenames. It returns `worker_commit_verified=false`: this API does not attest the checkout commit. The new graph sends `format="mp4"` and `format.codec="h264"`, not a top-level string codec or nested JSON object.

Approval body:

```json
{"quote_token":"returned-token","approve_cost":true,"approve_source_upload":true,"max_cost_usd":0.50}
```

Quotes expire after ten minutes. Model/workflow checksum, endpoint, provider, rate/time and deadline are approval-bound. Missing cost, stale config/quote, insufficient budget or active-job conflict rejects the transaction without submission. The persistent ledger reserves the approved cap. Actual cost remains null unless a provider can establish it; no estimate is fabricated as billing.

Review body: `{"decision":"accepted","confirm_generated_motion":true}` (or rejected). Mock results remain `test_only` and never become real motion verification evidence. The asset library and shared timeline validator block unaccepted generated assets; preview endpoints remain available for review.

Use body: `{"revision":7,"mode":"insert","scene_id":null,"confirm_replace":false}`. Replacement requires an existing scene ID and confirmation; trim-in resets to zero, camera effects reset to none, and duration is capped to the generated source. Music is untouched. The UI inserts the saved timeline as one existing Zustand undo step; undo does not delete the generated asset.

## Lifecycle and idempotency

`awaiting_approval → queued → running → downloading → validating → completed`, with failed, cancelled, interrupted and expired terminal/recovery states. Immutable settings, model/workflow versions, timestamps, source references, remote IDs, quote/caps, actual cost when known, event history, output metadata and review decision are persisted.

Before the only submission POST, the job's submission-started flag and chosen prompt ID are committed together. That ID is passed to the pinned ComfyUI API. ComfyUI's supplied prompt ID is **not** itself a deduplication guarantee: the app must not repeat POST after ambiguous failure. Queue/history reconciliation is safe to retry; unknown remote state becomes interrupted. Output download/poll retries are bounded, as are request sizes and deadlines. An active ledger slot serializes approvals within the configured persistent budget bucket; a single local worker serializes execution.

Native HTTP paths are `/system_stats`, `/object_info`, `/upload/image`, `/prompt`, `/queue`, `/history/{prompt_id}`, `/view` and targeted `/interrupt`. Optional `/ws?clientId=...` provides real available sampler events; HTTP status remains authoritative if the socket is unavailable. Sampler percentage is not claimed as overall wall-time progress. [ComfyUI route reference](https://docs.comfy.org/development/comfyui-server/comms_routes).

## Director integration

`kind="generation"` permits exactly one `propose_video_generation` operation (stable scene ID, supported model/settings, motion prompt). It creates a proposal only; no worker upload/submission occurs. The UI opens AI Motion for cost review. Generated scenes can be regenerated using their preserved source photograph. `use_generated_clip` can propose replacement of a completed, accepted generation and still needs the ordinary plan approval/destructive confirmation. Beat/lyric synchronization remains unavailable.

## Testing boundary

Unit/integration tests dependency-inject MockGenerationProvider and HTTP transport mocks, including actual synthetic video decoding/normalization/export. `scripts/test_generation_server.py` is a separate explicit temporary-data browser harness; runtime environment configuration cannot enable a mock provider. Its results are visibly test-only.

Real acceptance is opt-in through the application controls or `scripts/real_generation_acceptance.py` and the instructions in GPU_SETUP.md. It requires an authenticated worker, explicit spending/upload approval and human review of actual generated object motion. No mock-based result establishes genuine generation or Phase 3 completion.
