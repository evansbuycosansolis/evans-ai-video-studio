# GPU / ComfyUI setup and real acceptance

**The user reports a successful real generation on their existing 4090 pod. Application-to-RunPod acceptance remains pending.** Codex has not submitted a GPU job. The laptop continues to edit/render without a worker. Model hashes remain unchanged.

## Existing working ComfyUI 0.44.0 pod — use this path

Keep the working installation at `/workspace/runpod-slim/ComfyUI`, PyTorch `2.13.0+cu132`, and checksum-verified weights. **Do not run the legacy reinstall/downgrade commands in section 2 on this working pod.** The original constraints file describes the older reference environment only; it is not a dependency lock for this container.

The app now supports two explicit profiles. Default `comfy-0.3.59` preserves the original graph. Set `EVANS_COMFY_PROFILE=comfy-0.44.0` for the source-checked dynamic SaveVideo graph. Its API output inputs are `format="mp4"` and `format.codec="h264"`; all other model/conditioning/sampler settings remain the same. Readiness checks the version, required nodes/inputs, model names, MP4 and H.264 dynamic branches before any upload.

The user previously verified pod ComfyUI 0.44.0 at commit `95111fcf1c63ebc27ae96cb6577fe4a1a1847b5b`. The official upstream v0.44.0 source reference used for API compatibility is `2c75dc1b379a59e0880619d029607af5169a62ef`; these identifiers are recorded separately. The pod is currently stopped. Development proceeds against the official 0.44.0 contract without requiring `git remote -v`. Remote-origin confirmation is deferred to the next authorized GPU testing session and is not a development blocker. During that session, these optional source checks and required readiness checks are read-only:

```bash
cd /workspace/runpod-slim/ComfyUI
git rev-parse HEAD
git remote -v
cat comfyui_version.py
curl --fail --silent --show-error http://127.0.0.1:8188/system_stats
curl --fail --silent --show-error http://127.0.0.1:8188/object_info/SaveVideo
```

Keep the worker secured with the SSH tunnel in section 3. In the Windows shell that launches Studio, add:

```powershell
$env:EVANS_VIDEO_PROVIDER='comfyui'
$env:EVANS_COMFY_URL='http://127.0.0.1:8188'
$env:EVANS_COMFY_PROFILE='comfy-0.44.0'
```

Configure the current hourly rate, conservative time assumption and caps as described in section 3. Launch Studio, then run this **read-only readiness test** from the Windows project directory:

```powershell
.\.venv\Scripts\python scripts\real_generation_acceptance.py --preflight-only
```

It reads local settings and invokes worker readiness (GET system stats/object info; optional RunPod GET metadata). It does not upload a photo or call `/prompt`. Returned `reference_commit` identifies the source contract used by the app; `worker_commit_verified=false` explicitly means the API did not verify the pod's Git checkout. Existing idle pod/storage billing continues independently.

Prepare the minimal **unsubmitted** proposal for a project containing a photo and explicit music:

```powershell
.\.venv\Scripts\python scripts\real_generation_acceptance.py --project-id PROJECT_ID --source-id PHOTO_ASSET_ID --resolution 640x352 --frames 49
```

This stores a proposal locally only. Defaults match the reported successful trial: 640×352, 49 frames, 24 fps, 20 steps, CFG 5, uni_pc/simple; seed defaults to zero. Review its returned settings, quote, timeout exposure, cap and remaining session budget. Paid approval must reference the reviewed `--job-id`; the helper refuses creating and approving a new job in one invocation. Use section 4's separate consent command only after explicit spending/upload authorization. Recreate expired proposals instead of bypassing the ten-minute quote expiry.

For full app acceptance, complete section 4 on that single approved job: download/preview genuine object motion, accept or reject, insert and explicitly replace, undo/redo, save/reopen, then export and play MP4 with original audible music. Reuse the existing accepted output for editing checks; do not submit another generation to test them. The CLI export checks music metadata, clip presence, decoded H.264/AAC and A/V timing, but does not attest browser playback or undo. Those remain manual signoff items.

Current evidence: user-reported standalone GPU run passed; local automated compatibility tests use source-derived schemas and synthetic footage. Neither proves that this application's new graph has run on the pod. No new paid acceptance job was initiated.

## 1. Existing RunPod worker

Use an already manually provisioned pod with an appropriate CUDA-capable 24 GB (offloaded) or preferably 48 GB GPU. Check the current pod-specific hourly rate and persistent-volume prices in RunPod before starting paid work. The app neither creates nor starts/stops/terminates pods. Its optional RunPod adapter only performs a read-only pod inspection.

Use Linux, Python 3.11, Git, FFmpeg and enough free worker storage (roughly 18.15 GB weights plus CUDA/Python dependencies, caches and outputs). A 64 GB system-RAM / 100 GB disk allocation is a cautious first-test starting point, not a measured acceptance result. Select a GPU driver compatible with the PyTorch CUDA wheel below; do not use the laptop's old NVENC driver as a worker compatibility assumption.

## 2. Legacy 0.3.59 reference installation — new worker only

Copy this checkout's `resources/generation/` and `scripts/gpu/` to `/workspace/evans-worker/`, preserving their hierarchy. Keep them on an appropriate persistent volume if you want to retain weights. Do not copy API keys into the repository.

```bash
git clone https://github.com/Comfy-Org/ComfyUI.git /workspace/ComfyUI
cd /workspace/ComfyUI
git checkout 72212fef660bcd7d9702fa52011d089c027a64d8
python3.11 -m venv /workspace/evans-comfy-venv
source /workspace/evans-comfy-venv/bin/activate
python -m pip install torch==2.8.0 torchvision==0.23.0 torchaudio==2.8.0 --index-url https://download.pytorch.org/whl/cu128
python -m pip install -r requirements.txt -c /workspace/evans-worker/resources/generation/worker-constraints.txt
python /workspace/evans-worker/scripts/gpu/download_models.py --comfy-dir /workspace/ComfyUI --allow-large-downloads
python -m pip freeze > /workspace/evans-worker/worker-resolved-requirements.txt
python main.py --listen 127.0.0.1 --port 8188 --disable-all-custom-nodes --lowvram
```

The download command is explicit and downloads large public files on the worker, verifying SHA-256 and size. Existing mismatched weights are not overwritten. Review the model license before commercial use. No third-party custom nodes are required. Reference constraints and this exact environment still need real GPU validation; preserve the resolved freeze/image digest when that succeeds. If dependency resolution fails, stop and record the conflict rather than silently upgrading the graph contract.

The workflow is sent by the backend from an allowlisted template; you do not import arbitrary workflow code. Required nodes/model filenames are checked through `/object_info`; filenames alone do not establish weight integrity, so run the checksum-verifying download script as well.

## 3. Authenticated access

**Recommended: SSH tunnel.** Keep ComfyUI bound to worker loopback. Use the actual pod SSH host/port/key shown for your existing instance:

```powershell
ssh -N -L 8188:127.0.0.1:8188 root@POD_IP -p SSH_PORT -i C:\path\to\your_private_key
```

Keep that terminal open. In a separate local PowerShell terminal, from the Studio directory:

```powershell
$env:EVANS_VIDEO_PROVIDER='comfyui'
$env:EVANS_COMFY_URL='http://127.0.0.1:8188'
# Copy the REAL current hourly rate from your worker's billing page:
$env:EVANS_GPU_HOURLY_USD='REPLACE_WITH_CURRENT_RATE'
# After benchmarking this exact profile, enter its conservative generation time:
$env:EVANS_GENERATION_ESTIMATE_SECONDS='REPLACE_WITH_MEASURED_SECONDS'
$env:EVANS_GENERATION_JOB_BUDGET_USD='1'
$env:EVANS_GENERATION_SESSION_BUDGET_USD='2'
$env:EVANS_GENERATION_TIMEOUT_SECONDS='1800'
.\.venv\Scripts\python scripts\dev.py
```

Replace placeholder strings before launching; they are deliberately not fabricated prices/timings. For a first unbenchmarked trial, establish a conservative operator time assumption and clearly treat it as uncertain; the app will display that warning. Approval is blocked if rate/time is unknown or estimated/timeout exposure exceeds the user cap.

Alternatively, use a TLS reverse proxy on a worker you control, with bearer authentication enforced by the proxy, and configure `EVANS_COMFY_URL=https://your-worker.example` and `EVANS_COMFY_TOKEN`. The adapter sends Bearer authentication for HTTP and WebSocket. **ComfyUI itself does not become authenticated merely by setting a client token.** Remote plaintext or unauthenticated endpoints are rejected. Never expose the raw management endpoints or port 8188 publicly. [RunPod SSH guidance](https://docs.runpod.io/pods/configuration/use-ssh).

Optional metadata inspection:

```powershell
$env:EVANS_GPU_INFRASTRUCTURE='runpod'
$env:EVANS_RUNPOD_POD_ID='your-existing-pod-id'
$env:EVANS_RUNPOD_API_KEY='your-scoped-key'
```

This enables read-only inspection when **Test worker** is clicked. There are no lifecycle mutation methods. The application does not derive a generation benchmark from pod price alone.

## 4. Real acceptance — user-approved spending only

1. Open a project with a photograph and an explicit music track. Select the photo/scene, open **AI Motion**, and click **Test worker**. Confirm version, model files and required nodes are ready.
2. Enter a prompt requesting observable object motion, such as rolling waves and swaying palm leaves. Start with 640×352 and 49 frames; native-resolution quality is a separate optional trial requiring its own approval.
3. Create a proposal. Review the immutable prompt/seed/settings, current rate, estimated generation seconds, estimated cost, timeout exposure and persistent session reservations.
4. Explicitly approve both cost and photograph/prompt transmission, then click **Approve and generate**. This is the billable submission boundary. The initial test target is around USD 2, subject to actual pricing and your authorization; there is no automatic paid test.
5. Monitor the job. Network errors are retried only within limits; ambiguous submissions are reconciled by their existing prompt ID, never blindly submitted again. Resume monitoring only for the known remote ID.
6. Preview the result and compare with the original photo. Confirm **actual object motion**, rather than a static frame, pan/zoom, or mere compression differences. Automated file/frame checks alone cannot establish this.
7. Accept or reject. Accepted output can be inserted, or explicitly replace the selected scene. Original photo, generated original and normalized proxy remain separate. Try undo/redo and reopen the project.
8. Export MP4 through the existing renderer. Verify the generated segment is present, audio is synchronized and the original music settings remain intact. Do not claim full Phase 3 acceptance until all steps pass against the real worker.

Optional CLI helper (the default creates a proposal only):

```powershell
.\.venv\Scripts\python scripts\real_generation_acceptance.py --project-id PROJECT_ID --source-id PHOTO_ASSET_ID
# Only after reviewing the returned quote and authorizing this spend/upload:
.\.venv\Scripts\python scripts\real_generation_acceptance.py --project-id PROJECT_ID --job-id JOB_ID --approve-generation --approve-source-upload --max-cost-usd 0.50
# After actual manual object-motion review, explicitly accept, insert and export:
.\.venv\Scripts\python scripts\real_generation_acceptance.py --project-id PROJECT_ID --job-id JOB_ID --approve-generation --approve-source-upload --max-cost-usd 0.50 --confirm-generated-motion --insert-and-export
```

The helper rejects mock outputs as real acceptance evidence. It records `data/phase3-real-acceptance.json` and, when explicitly requested, `data/phase3-real-export.mp4`. It does not provision or terminate a pod. The job cap must fit the actual quote and configured budget; the example cap is an approval ceiling, not a generation price.

## 5. Billing, recovery and shutdown

The default persistent budget bucket is `initial-test`. The app reserves the **approved job cap**, rather than pretending that an estimate equals a bill. Unsubmitted cancellation releases its reservation; remotely submitted jobs keep their cap because actual provider billing is unknown. Deleting a project does not refund billed/unknown reservations. `EVANS_GENERATION_BUDGET_SESSION` deliberately starts a new accounting bucket only when an operator changes it after reviewing provider usage; it is not a way to stop provider billing.

Cancelling a prompt only targets that job. **It does not stop a GPU instance.** Idle GPU time, persistent disks/network volumes, setup, transfers and taxes can continue charging. Independently verify queue termination, save outputs, then explicitly stop/terminate the pod in the provider console if appropriate. Inspect and deliberately remove any unneeded volumes separately; retain valuable models/outputs first. Verify final billing and resource state. [RunPod lifecycle guidance](https://docs.runpod.io/pods/manage-pods), [billing documentation](https://github.com/runpod/docs/blob/main/accounts-billing/billing.mdx).

After a hard application stop, remote IDs survive in SQLite; restart reconciliation does not resubmit. A clean stop or exhausted network retries leaves an interrupted job for explicit Resume/Cancel. If the worker was permanently removed, verify provider cleanup/billing externally, then use **Stop monitoring after cleanup**. It releases only the local active slot, keeps the unknown-cost reservation, and performs no provider action.

## Troubleshooting

- **Unavailable:** verify settings in the project-root `.env` or launching shell, then restart the API. Shell values take precedence; `.env.example` is only a template.
- **Version/node/model mismatch:** use the pinned checkout, correct weight filenames and checksum-verified files. Newer ComfyUI releases require a new versioned profile, not arbitrary imported graphs.
- **Out of memory:** use the offloaded profile or a larger authorized GPU; measure again. Do not retry a potentially running job by creating duplicates.
- **Unknown cost / budget rejection:** configure actual rate/time assumptions; review timeout exposure and reserved caps. Do not reset accounting to hide charges.
- **Interrupted/missing remote ID:** inspect authenticated worker queue/history; Resume never repeats submission. If absent after a worker restart, create a new approved proposal only after cleanup review.
- **Invalid output:** check codec, exact approved dimensions, 24 fps, requested 4n+1 frame count and worker logs. Partial/unvalidated output is not added to the timeline.
- **No object motion or bad identity consistency:** reject and create a new proposal with revised prompt/seed. Do not label a mock or camera-only result as verified generation.
