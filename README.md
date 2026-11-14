# Evans AI Video Studio

**Describe it. Generate it. Edit it. Export it.**

A working local-first video editor for Windows with a conversational AI Director. Upload, edit, save, reopen and export H.264/AAC MP4 locally. Phase 2 adds model-independent planning, validation, approval and atomic AI edits. A configured local Ollama model can run the Director without API charges. Phase 3 adds a real ComfyUI image-to-video adapter and approval-controlled generation pipeline. It is **implemented, pending real GPU validation**; no worker or paid generation is enabled by default.

## Start on this computer

Dependencies have been installed in `.venv` and `apps/web/node_modules`. Double-click **Start Studio.cmd**, keep its terminal open, then visit **http://127.0.0.1:3000**. Press Ctrl+C in that terminal to stop both servers. Ports 3000 and 8765 must be free; port 8000 was already occupied on the development machine.

PowerShell alternative, from this directory:

```powershell
.\.venv\Scripts\python scripts\dev.py
```

## Fresh installation

Requires Python 3.11+, Node.js 22+, npm, and FFmpeg/FFprobe on PATH. FFmpeg needs libx264 and AAC support. These commands install only local development dependencies:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r apps\api\requirements.txt
npm --prefix apps/web ci
.\.venv\Scripts\python scripts\dev.py
```

For a production-mode local frontend, run `npm --prefix apps/web run build`, then start these commands in separate terminals:

```powershell
.\.venv\Scripts\python -m uvicorn studio.main:app --app-dir apps/api --host 127.0.0.1 --port 8765
npm --prefix apps/web run start
```

Do not use multiple API workers: the initial persisted render queue is designed for one local process. The local app has no user accounts and is not designed for network hosting. Both servers bind only to loopback. The API rejects untrusted Host/Origin headers and cross-site browser mutations.

## Edit a video

1. Create a project. Import multiple photos, video clips, or music files using the library button or drop area. Each file is validated and copied into the project; originals outside the application remain unchanged.
2. Click an asset, or drag it onto the timeline. Photos default to four seconds; videos default to at most six seconds. Audio uses its original duration at full volume with no fades.
3. Select a visual clip. Edit duration, video trim-in, framing, Smart Motion for photographs, and fade-through-black transitions in Scene Settings. Numeric fields commit on Enter or blur. Drag clips onto other clips to reorder, or use the arrow buttons. Duplicate, split at the playhead (or halfway when the playhead is outside the selected scene), and remove clips.
   Drag the green handles at either edge of a photo, video or music clip to trim/extend it directly. Each drag is one undo step; Escape cancels it. Video/music extension stops at the available source length. Photo edges change the hold duration. Visual trims shift subsequent scenes in the gapless lane; a music left trim changes its timeline start and source trim together, keeping its right edge fixed. Focus a handle and use Left/Right arrows for 0.1-second changes, or Shift+Left/Right for one second. Zoom out or scroll horizontally to reach the ends of long tracks.
4. Select a music clip to trim, set timeline start, adjust volume, and add fades. **Match scenes to music** distributes scene durations evenly across the soundtrack. It refuses to stretch video beyond its source duration. This is duration matching, not beat detection.
5. Play/pause, seek below the preview or click the timeline ruler, and use full-screen preview. Source video audio is muted; audio comes from the explicit soundtrack track. Smart Motion creates camera movement, not AI-generated scene motion.
6. Changes autosave after 0.8 seconds; Save also commits immediately. Undo/redo works during editing; saved revision history enables undo after reopening. Ctrl+S saves, Ctrl+Z undoes, Ctrl+Shift+Z redoes, and Space toggles playback when focus is outside a control.
7. Click **Publish** to save current edits and immediately compile all timeline scenes and explicit music into one MP4. Follow progress, preview the finished video and download it in the Publish dialog. It defaults to 720p/30 fps, or uses the resolution/frame rate last selected in **Export video**. Export video retains the advanced 720p/1080p and 24/25/30/60 fps choices. Both paths use the same saved-snapshot, persistent local render queue. Queued/running jobs can be cancelled; failures show errors and can be retried. Publish compiles locally and does not upload to a hosting or social-media service.

Open, rename, or delete projects from the project button in the header. Permanent project deletion asks for confirmation and removes imported copies, thumbnails, revisions, and exports. Active renders must finish or be cancelled first.

## Formats and limits

- Images: JPEG, PNG, static WebP; maximum 40 megapixels.
- Video: MP4, MOV, WebM; audio: MP3, WAV, M4A. Actual streams are checked with FFprobe. Maximum 8192 pixels per video dimension, one hour per source, 500 MB per upload by default.
- One-hour timeline, 500 sequential visual scenes, up to 16 audio clips. Up to three pending/running renders. Render steps time out after 15 minutes.
- Aspect ratio is 16:9. Visual scene starts derive from scene order and duration. Fades happen within scene boundaries; they do not shorten the soundtrack. Scene boundaries round cumulatively to export frames, limiting timing drift to one frame.
- The music track shows a peak waveform overview. Multiple audio clips may overlap and mix. The first UI displays overlapping clips on alternating rows; this is not a full audio workstation.
- Browser playback depends on supported source codecs. A MOV, WebM, or unusual audio codec can import and render successfully while browser source preview is unsupported. Use the exported MP4 preview in that case. Camera/seek preview is an approximation; the saved-timeline FFmpeg export is authoritative. Generated outputs receive browser-compatible H.264 proxies; ordinary imported video retains its source codec.

## Storage, recovery, and configuration

SQLite lives at `data/studio.db`; originals, thumbnails, and exports live under `data/projects/<project-id>`. Back up the **whole data directory** while the app is stopped. Do not move individual media files. Missing sources are marked in the library and block export; re-import a source and replace the affected scene. Historical revisions and completed exports are retained until project deletion.

Alembic applies versioned migrations at API startup. SQLAlchemy's database URL can later target PostgreSQL, but no PostgreSQL deployment/driver is shipped or tested. See `.env.example` for supported shell environment variables. Optional LLM credentials are read by the Python backend and must never be added to browser code.

Queued jobs survive restarts. Clean API shutdown interrupts FFmpeg and requeues an unfinished render. A job marked running after an unexpected stop is requeued on startup. Temporary rendering files are cleaned on completion/failure/cancellation; an interrupted render restarts from the saved snapshot. Encoding always uses CPU libx264, avoiding the known NVENC driver problem on the target GPU.

Concurrent project saves use revision checks. A stale browser receives a conflict instead of overwriting newer edits; reload that browser to load the current saved version. Unsaved edits trigger a browser close warning.

## Tests and builds

Backend tests use a temporary SQLite database and generated media, never personal files:

```powershell
.\.venv\Scripts\python -m pytest apps/api/tests -q
npm --prefix apps/web run typecheck
npm --prefix apps/web run build
```

Browser tests require both local servers running. They create a clearly named acceptance project and preserve its small export for inspection. Fixtures are synthetic images and a generated test tone, not stock photographs or commercial music:

```powershell
.\.venv\Scripts\python scripts/make_fixtures.py
cd apps/web
npx playwright install chromium
npm run test:e2e
```

The acceptance suite covers upload → timeline editing → motion → undo/redo → reordering → synchronized playback → autosave → reload → real MP4 export → browser decoding/playback. Backend render tests decode actual output frames and audio, verify scene order, check H.264/AAC codecs and A/V duration alignment, and exercise both output resolutions.

## Selected versions

Installed stable package versions are pinned by `apps/web/package-lock.json` and `apps/api/requirements.txt`. Core selections: Node 22.15.1, Python 3.11.9, Next.js 16.4.6, React 19.3.1, Zustand 5.1.0, Tailwind 4.3.5, FastAPI 0.162.7, SQLAlchemy 2.0.57, Pydantic 2.14.3, Alembic 1.20.1. The existing FFmpeg build is `2025-06-17-git-ee1f79b0fa-full_build`. The frontend uses shadcn-style local Button/Dialog primitives over Radix, with Tailwind and custom editor styles. No Remotion dependency or license is needed.

Version references consulted: [Next.js stable support](https://nextjs.org/support-policy), [FastAPI releases](https://fastapi.tiangolo.com/release-notes/), [SQLAlchemy releases](https://www.sqlalchemy.org/download.html). The actual installed versions come from package registries and the lockfiles.

See [ARCHITECTURE.md](ARCHITECTURE.md), [ROADMAP.md](ROADMAP.md), and [STATUS.md](STATUS.md) for boundaries and verification results. ComfyUI integration and optional read-only RunPod inspection are implemented. The user reports standalone GPU generation; the complete application-to-worker flow remains unverified. Automatic GPU provisioning, beat/lyric alignment, text overlays, subtitles, parallax, cross-dissolves and character consistency remain outside this build.

## Configure the AI Director

The Director now includes an **AI Provider** selector for **OpenAI GPT (Cloud)** and **Ollama (Local)**. OpenAI uses the official Python SDK and Responses API, with `gpt-6-luna` as the configurable initial default. Set `OPENAI_API_KEY` only on the backend and configure current token rates/caps before sending cloud requests. Every cloud request needs fresh metadata/cost consent; every editing plan still needs Apply. **Test connection** reads model metadata without text generation. See [OPENAI_DIRECTOR.md](OPENAI_DIRECTOR.md) for setup, spending/usage behavior and offline tests. No billable OpenAI verification has been run. Existing Ollama and Phase 3 workflows remain available.

Open **AI Director** in the right inspector. Every model instruction creates either a clarification, an unsupported-capability explanation, or a proposed editing plan. Review its changes and highlighted scene IDs; click Apply plan or Reject. Deletion, replacement and history restoration require an additional confirmation checkbox. Planning never changes the timeline. Apply creates one undoable history step and saves it atomically. Undo AI change is available when the latest editor action is an AI plan; toolbar Undo/Redo preserves manual history. A stale plan must be requested again.

### Local Ollama (no API charges)

On this computer Ollama already contains `llama3.2:3b`. Double-click **Start Studio with Local AI.cmd** to use it, or run:

```powershell
$env:EVANS_LLM_PROVIDER='ollama'
$env:EVANS_LLM_MODEL='llama3.2:3b'
$env:EVANS_LLM_BASE_URL='http://127.0.0.1:11434'
.\.venv\Scripts\python scripts\dev.py
```

Ollama must already be running and the model must be installed. To select a different installed model, set EVANS_LLM_MODEL to a name from `ollama list`. The app never downloads a model automatically. Local inference uses four CPU threads and no GPU; complex requests may be slow on the target laptop. The default request timeout is 180 seconds, bounded to 300. The default output limit is 1600 tokens, bounded to 4096. A configured provider indicator means settings are loaded, not that a request has succeeded.

Standard Start Studio.cmd uses backend settings from the project-root `.env` or launching shell. FastAPI loads `.env` at startup; shell variables take precedence. `.env.example` is a template only. Unconfigured AI shows an explicit unavailable message while manual editing works normally. After changing `.env`, restart Studio. Keep backend keys out of `apps/web` and frontend code.

### Compatible API

The backend supports the common `/chat/completions` JSON protocol. Configure a local compatible server using an HTTP loopback URL, or a remote service using HTTPS. The adapter follows [the compatible Chat Completions format](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create); the local adapter follows [Ollama's chat API](https://docs.ollama.com/api/chat):

```powershell
$env:EVANS_LLM_PROVIDER='compatible'
$env:EVANS_LLM_MODEL='your-configured-model'
$env:EVANS_LLM_BASE_URL='https://your-provider.example/v1'
$env:EVANS_LLM_API_KEY='your-key'
$env:EVANS_LLM_ALLOW_REMOTE='true'
.\.venv\Scripts\python scripts\dev.py
```

Keep the key on the backend and out of source control. Compatible servers must support JSON-object response mode and the common max_tokens parameter; provider-specific protocols may require another adapter. No remote provider was authorized for billable verification. Remote requests require both EVANS_LLM_ALLOW_REMOTE=true **and** approval of that individual request in the Director panel. The checkbox discloses metadata transmission and possible API charges and resets after each request. No calls occur at startup. No automatic retries or redirects occur. Billing is controlled by the selected provider; the app does not claim a price estimate or a billing cap.

### Supported editing instructions

- “Make scene 3 last 10 seconds.”
- “Add a slow zoom to every photograph.”
- “Make the opening scene more cinematic.” (proposes existing camera motion only.)
- “Make the camera pan from left to right.” (pan_right.)
- “Make scene 2 longer.” → clarification → “12 seconds.”
- “Apply that effect to all photographs.” (uses conversation and recent plans; asks when ambiguous.)
- “Distribute the photographs evenly across the song.” / “Make the video end when the music ends.” (duration matching only.)
- “Make all scenes five seconds long and apply gentle zoom effects.”
- “Remove scene 5 and extend scene 4 to 10 seconds.” (requires destructive confirmation.)
- Reorder, duplicate, replace sources, fit/fill/zoom, trim video sources and adjust soundtrack trim/start/volume/fades.
- “Undo the last AI edit.” (proposes restoration only if subsequent manual edits would not be overwritten.)

Model interpretation is not guaranteed: review the actual plan, not just the model's explanation. The server never infers scene IDs from vague numbers in the response. It accepts current stable IDs only, validates ownership, bounds, source durations and allowed effects, and rejects invalid plans without editing. Crossfades are not supported: existing fades pass through black. Real movement of objects in photographs creates a Phase 3 generation proposal requiring separate upload and spending approval; beats and lyrics remain Phase 4. No successful generation is simulated.

### Director security and persistence

The provider receives compact project metadata (project/asset names, scene IDs/order/timing, effects, selected scene, soundtrack metadata, recent conversation/plans and allowed capabilities). It does not receive media bytes, private filesystem paths, API credentials or render files. Treat filenames and model output as untrusted. Model responses are parsed into strict allowlisted Pydantic operations and can never execute code, shell commands or database writes directly. Requests, context, response size, operation count and numeric parameters are bounded. Large projects exceeding the initial 24,000-character context budget receive an explicit error.

Migration 0002 adds conversations, immutable proposed snapshots and plan metadata; existing projects are preserved. Applying a plan uses the same canonical timeline validation, revision-checked persistence and renderer as manual edits. Conversation history and plans survive restart and are removed with project deletion. Requests that fail show an error and can be manually retried. Newer timeline revisions invalidate pending plans. Local editor operations remain available when AI is offline.

Director tests use dependency-injected MockProvider responses; MockProvider cannot be selected through environment configuration. Optional real local acceptance is explicitly enabled while the app is running with Ollama:

```powershell
cd apps/web
$env:EVANS_TEST_REAL_LLM='1'
npm run test:e2e
```

The optional test makes genuine local model requests and verifies approval, undo/redo, save/reopen, and rendered single/batch edits. If “gentle zoom” triggers a clarification, it supplies an explicit slow zoom-in choice as a new conversation turn. It refuses a remote provider. Default tests skip this real-model test and use deterministic fixtures for backend behavior. Phase 3 implements the external worker adapter, pinned workflow, explicit job spending approval and budget controls. A separately configured real worker and moving-frame acceptance test are still required; no GPU is provisioned here.

Phase 2 verification on this machine: **37 backend tests, all 7 frontend tests including real local Ollama, TypeScript and production build passed**. A separate production frontend run passed its 6 default tests, with the real-model test intentionally skipped rather than repeated. Review `data/phase2-report.json`, `data/phase2-single.mp4` (18 seconds), and `data/phase2-batch.mp4` (25 seconds). The preserved **Director acceptance sample - verified** project contains both approved plans and their history. The ten-second test soundtrack is preserved and padded with silence when the visual edit runs longer. Complete evidence and limitations are in STATUS.md.

## AI Motion: configure and validate Phase 3

Select a photograph or photo scene, then open **AI Motion**. Review or create an immutable proposal, inspect the cost estimate and timeout exposure, approve both photo upload and spending, then submit. The Director can create the same proposal but cannot approve or submit paid work. Completed output stays outside the library/timeline until reviewed and accepted. Insert/replace uses ordinary undo, autosave, reopen and export; the photograph and explicit music remain preserved.

The initial model is **Wan2.2 TI2V-5B**, pinned with a built-in ComfyUI graph. The laptop's 4 GB GPU is unsuitable. Use an existing manually managed 24 GB worker with offload or a 48 GB worker, subject to benchmark. Start with [GPU_SETUP.md](GPU_SETUP.md), [MODEL_SELECTION.md](MODEL_SELECTION.md), and [GENERATION_API.md](GENERATION_API.md). These include exact model hashes, secure SSH access, environment settings, recovery and the real acceptance command. No provider request occurs at startup.

The default USD 1/job and USD 2/session values are application reservation ceilings, not provider prices or provider billing stops. Set the current hourly rate and a measured time estimate; unknown cost blocks approval. Pod idle time, downloads and storage may keep billing. The application never starts/stops/provisions a pod. Cleanup is the operator's responsibility.

Mock browser verification requires an isolated test API: stop the normal API, run `.\.venv\Scripts\python scripts/test_generation_server.py`, start the frontend, then set `$env:EVANS_TEST_GENERATION_MOCK='1'` before `npm --prefix apps/web run test:e2e`. This harness uses a temporary database and visibly test-only footage; runtime settings cannot enable the mock provider. Stop that API and clear the test flag before returning to normal use. Real GPU verification is separate and explicitly approved as described in GPU_SETUP.md. Phase 4 has not begun.

For an existing ComfyUI 0.44.0 installation, set `EVANS_COMFY_PROFILE=comfy-0.44.0`; the legacy profile remains the default. See the first section of GPU_SETUP.md before changing a working pod. The helper supports `--preflight-only` (read-only) and defaults unsubmitted acceptance proposals to 640×352 / 49 frames. New paid approval must reference an already reviewed job ID.
