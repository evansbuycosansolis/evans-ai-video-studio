"use client";
import { useEffect, useState, useRef } from "react";
import {
  Check,
  Film,
  LoaderCircle,
  Plus,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { acceptDirectorProject, flushSave, useEditor } from "@/lib/store";
import type { Asset, Project } from "@/lib/types";
import type {
  GenerationJob,
  GenerationParams,
  GenerationStatus,
} from "@/lib/generation-types";
import { Button } from "./ui/button";

const money = (n: number | null | undefined) =>
  n == null ? "Unknown" : `USD $${n.toFixed(3)}`;
export function GenerationPanel() {
  const project = useEditor((s) => s.project);
  const assets = useEditor((s) => s.assets);
  const selected = useEditor((s) => s.selected);
  const focus = useEditor((s) => s.generationFocusId);
  const [status, setStatus] = useState<GenerationStatus | null>(null),
    [jobs, setJobs] = useState<GenerationJob[]>([]),
    [activeId, setActiveId] = useState<string | null>(focus);
  const [source, setSource] = useState(""),
    [prompt, setPrompt] = useState(""),
    [negative, setNegative] = useState(
      "static, blurry, distorted, low quality, subtitles, watermark",
    );
  const [model, setModel] = useState("wan2.2-ti2v-5b"),
    [resolution, setResolution] = useState("1280x704"),
    [frames, setFrames] = useState(121),
    [seed, setSeed] = useState(0),
    [steps, setSteps] = useState(20),
    [guidance, setGuidance] = useState(5),
    [parent, setParent] = useState<string | null>(null),
    [sourceScene, setSourceScene] = useState<string | null>(null);
  const [busy, setBusy] = useState(false),
    [error, setError] = useState(""),
    [workerInfo, setWorkerInfo] = useState(""),
    [costApproved, setCostApproved] = useState(false),
    [uploadApproved, setUploadApproved] = useState(false),
    [motionReviewed, setMotionReviewed] = useState(false),
    [cap, setCap] = useState(1),
    [compare, setCompare] = useState("");
  const projectRef = useRef(project?.id);
  projectRef.current = project?.id;
  const active = jobs.find((j) => j.id === activeId);
  const photos = assets.filter((a) => a.kind === "image" && !a.missing);
  const photo = photos.find((a) => a.id === source);
  const scene = project?.timeline.scenes.find((s) => s.id === selected);
  const refresh = async (id: string) => {
    const [next, settings] = await Promise.all([
      api<GenerationJob[]>(`/projects/${id}/generations`),
      api<GenerationStatus>("/generation/status"),
    ]);
    if (projectRef.current === id) {
      setJobs(next);
      setStatus(settings);
    }
  };
  const load = (j: GenerationJob, regenerate = false) => {
    const p = j.parameters;
    setActiveId(j.id);
    setSource(p.source_asset_id);
    setSourceScene(p.source_scene_id);
    setModel(p.model_id);
    setPrompt(p.motion_prompt);
    setNegative(p.negative_prompt);
    setResolution(p.resolution);
    setFrames(p.frames);
    setSeed(
      regenerate ? crypto.getRandomValues(new Uint32Array(1))[0] : p.seed,
    );
    setSteps(p.steps);
    setGuidance(p.guidance);
    setParent(regenerate ? j.id : p.parent_job_id);
    setCostApproved(false);
    setUploadApproved(false);
    setMotionReviewed(false);
  };
  useEffect(() => {
    if (!project?.id) return;
    const id = project.id;
    let disposed = false;
    refresh(id).catch((e) => {
      if (!disposed) setError(e.message);
    });
    const timer = setInterval(() => refresh(id).catch(() => {}), 2000);
    return () => {
      disposed = true;
      clearInterval(timer);
    };
  }, [project?.id]);
  useEffect(() => {
    if (focus) {
      const j = jobs.find((j) => j.id === focus);
      if (j) {
        load(j);
        useEditor.setState({ generationFocusId: null });
      }
    }
  }, [focus, jobs]);
  useEffect(() => {
    if (scene) {
      const a = assets.find((a) => a.id === scene.media_id);
      const id =
        a?.kind === "image" ? a.id : a?.generation_metadata?.source_asset_id;
      if (typeof id === "string") {
        setSource(id);
        setSourceScene(scene.id);
      }
    } else if (!source && photos[0]) setSource(photos[0].id);
  }, [selected, assets]);
  const params: GenerationParams = {
    source_asset_id: source,
    source_scene_id: sourceScene,
    model_id: model,
    motion_prompt: prompt,
    negative_prompt: negative,
    resolution,
    frames,
    fps: 24,
    seed,
    steps,
    guidance,
    parent_job_id: parent,
  };
  const changed =
    !!active && JSON.stringify(active.parameters) !== JSON.stringify(params);
  const fail = (e: unknown) => setError((e as Error).message);
  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError("");
    try {
      await fn();
      if (project?.id) await refresh(project.id);
    } catch (e) {
      fail(e);
    } finally {
      setBusy(false);
    }
  };
  const propose = () =>
    act(async () => {
      if (!project) return;
      await flushSave();
      const j = await api<GenerationJob>(
        `/projects/${project.id}/generations`,
        {
          method: "POST",
          headers: { "Idempotency-Key": crypto.randomUUID() },
          body: JSON.stringify(params),
        },
      );
      setJobs((old) => [j, ...old]);
      load(j);
      useEditor.setState({ generationFocusId: j.id });
    });
  const review = (decision: string) =>
    act(async () => {
      if (!project || !active) return;
      await api(`/projects/${project.id}/generations/${active.id}/review`, {
        method: "POST",
        body: JSON.stringify({
          decision,
          confirm_generated_motion: motionReviewed,
        }),
      });
      const next = await api<Asset[]>(`/projects/${project.id}/assets`);
      useEditor.setState({ assets: next });
    });
  const useClip = (mode: "insert" | "replace") =>
    act(async () => {
      if (!project || !active) return;
      if (
        mode === "replace" &&
        !window.confirm(
          "Replace the selected scene with this accepted generated clip? Duration is capped to the generated source; the original photo and music remain in the project.",
        )
      )
        return;
      useEditor.setState({ directorApplying: true, playing: false });
      try {
        await flushSave();
        const p = useEditor.getState().project!;
        const updated = await api<Project>(
          `/projects/${p.id}/generations/${active.id}/use`,
          {
            method: "POST",
            body: JSON.stringify({
              revision: p.revision,
              mode,
              scene_id: mode === "replace" ? selected : null,
              confirm_replace: mode === "replace",
            }),
          },
        );
        acceptDirectorProject(updated, null);
        useEditor.setState({
          assets: await api<Asset[]>(`/projects/${p.id}/assets`),
        });
      } finally {
        useEditor.setState({ directorApplying: false });
      }
    });
  return (
    <div className="generation-panel">
      <div className="director-heading">
        <Film size={16} />
        <strong>AI Motion</strong>
      </div>
      <div className="generation-scroll">
        <p className="generation-notice">
          Generative image-to-video needs a configured GPU worker. Smart Motion
          is the separate local camera-effects mode.
        </p>
        {!status?.configured && (
          <div className="director-notice">
            {status?.message || "Loading generation configuration…"}
            <small>
              See GPU_SETUP.md. No paid jobs or worker provisioning happen
              automatically.
            </small>
          </div>
        )}
        <div className="generation-worker">
          <span>
            {status?.worker_host || "No worker"} ·{" "}
            {status?.infrastructure || "external"}
          </span>
          <Button
            size="sm"
            disabled={busy || !status?.configured}
            onClick={() =>
              act(async () => {
                const result = await api<Record<string, unknown>>(
                  "/generation/test-worker",
                  { method: "POST" },
                );
                setWorkerInfo(JSON.stringify(result));
              })
            }
          >
            <ShieldCheck size={12} />
            Test worker
          </Button>
          {workerInfo && <pre>{workerInfo}</pre>}
        </div>
        <label className="field">
          Source photograph
          <select
            aria-label="Generation source photograph"
            value={source}
            onChange={(e) => {
              setSource(e.target.value);
              setSourceScene(null);
            }}
          >
            <option value="">Choose a photograph</option>
            {photos.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
        {photo && (
          <img
            className="generation-source"
            src={photo.thumbnail_url || photo.url}
            alt="Generation source photograph"
          />
        )}
        <label className="field">
          Motion prompt
          <textarea
            aria-label="Motion prompt"
            maxLength={2000}
            value={prompt}
            rows={4}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder="Describe real movement: waves rolling, trees swaying…"
          />
        </label>
        <label className="field">
          Video model
          <select
            aria-label="Video generation model"
            value={model}
            onChange={(e) => setModel(e.target.value)}
          >
            {(
              status?.models || [
                { id: "wan2.2-ti2v-5b", name: "Wan2.2 TI2V-5B" },
              ]
            ).map((m) => (
              <option key={m.id} value={m.id}>
                {m.name}
              </option>
            ))}
          </select>
        </label>
        <div className="field-row">
          <label className="field">
            Resolution
            <select
              aria-label="Generation resolution"
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
            >
              <option value="640x352">640 × 352 · small acceptance test</option>
              <option value="1280x704">1280 × 704</option>
              <option value="704x1280">704 × 1280</option>
              <option disabled>1080p · unavailable</option>
            </select>
          </label>
          <label className="field">
            Duration
            <select
              aria-label="Generation duration"
              value={frames}
              onChange={(e) => setFrames(+e.target.value)}
            >
              {[49, 81, 121].map((f) => (
                <option key={f} value={f}>
                  {(f / 24).toFixed(2)} s · {f} frames
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="field-row">
          <label className="field">
            Aspect ratio
            <select
              value={resolution}
              onChange={(e) => setResolution(e.target.value)}
            >
              <option value="640x352">20:11 · landscape (small test)</option>
              <option value="1280x704">20:11 · landscape</option>
              <option value="704x1280">11:20 · portrait</option>
              <option disabled>1:1 · unavailable</option>
            </select>
          </label>
          <label className="field">
            Frame rate
            <select disabled value="24">
              <option value="24">24 fps · fixed</option>
            </select>
          </label>
        </div>
        <details>
          <summary>Advanced generation settings</summary>
          <label className="field">
            Negative prompt
            <textarea
              aria-label="Negative prompt"
              value={negative}
              maxLength={1000}
              onChange={(e) => setNegative(e.target.value)}
            />
          </label>
          <label className="field">
            Seed
            <input
              aria-label="Generation seed"
              type="number"
              min={0}
              max={Number.MAX_SAFE_INTEGER}
              value={seed}
              onChange={(e) => setSeed(+e.target.value)}
            />
          </label>
          <div className="field-row">
            <label className="field">
              Steps
              <input
                type="number"
                min={10}
                max={40}
                value={steps}
                onChange={(e) => setSteps(+e.target.value)}
              />
            </label>
            <label className="field">
              Guidance
              <input
                type="number"
                min={1}
                max={8}
                step={0.1}
                value={guidance}
                onChange={(e) => setGuidance(+e.target.value)}
              />
            </label>
          </div>
        </details>
        <Button
          variant="primary"
          disabled={busy || !source || prompt.trim().length < 3}
          onClick={propose}
        >
          <Plus size={14} />
          Review generation proposal
        </Button>
        <div className="generation-budget">
          Session reservations: {money(status?.reserved_usd)} /{" "}
          {money(status?.session_budget_usd)}
          <small>
            Remaining reservation budget: {money(status?.available_usd)}.
            Reservations are not actual billing.
          </small>
        </div>
        {active && (
          <article className="generation-job" data-testid="generation-job">
            <div>
              <strong>{active.status.replaceAll("_", " ")}</strong>
              <small>{active.id.slice(0, 8)}</small>
            </div>
            <p>{active.parameters.motion_prompt}</p>
            <small>
              {active.parameters.resolution} · {active.parameters.frames} frames
              · {active.parameters.fps} fps · seed {active.parameters.seed}
            </small>
            {active.provider === "mock" && (
              <div className="director-error">
                TEST-ONLY simulated clip. This does not verify AI video
                generation.
              </div>
            )}
            <dl>
              <dt>Estimated GPU time</dt>
              <dd>
                {active.quote.estimated_seconds == null
                  ? "Unknown"
                  : `${active.quote.estimated_seconds}s (operator estimate)`}
              </dd>
              <dt>Configured GPU rate</dt>
              <dd>{money(active.quote.hourly_rate_usd)} / hour</dd>
              <dt>Estimated generation cost</dt>
              <dd>{money(active.quote.estimated_cost_usd)}</dd>
              <dt>Exposure until app timeout</dt>
              <dd>{money(active.quote.timeout_exposure_usd)}</dd>
              <dt>Actual provider billing</dt>
              <dd>{money(active.actual_cost_usd)}</dd>
            </dl>
            <small>{active.quote.warning}</small>
            {active.status === "awaiting_approval" && (
              <>
                <label className="field">
                  Approved per-job cap (USD)
                  <input
                    aria-label="Generation job budget"
                    type="number"
                    min={0.01}
                    max={status?.per_job_budget_usd || 1}
                    step={0.01}
                    value={cap}
                    onChange={(e) => setCap(+e.target.value)}
                  />
                </label>
                <label className="director-consent">
                  <input
                    type="checkbox"
                    aria-label="Approve generation cost"
                    checked={costApproved}
                    onChange={(e) => setCostApproved(e.target.checked)}
                  />
                  I approve the estimated GPU cost and reserve this job cap.
                  Provider billing can continue beyond app limits.
                </label>
                <label className="director-consent">
                  <input
                    type="checkbox"
                    aria-label="Approve photograph upload"
                    checked={uploadApproved}
                    onChange={(e) => setUploadApproved(e.target.checked)}
                  />
                  Upload this photograph and motion prompts to the configured
                  worker.
                </label>
                {changed && (
                  <p className="director-error">
                    Settings changed. Create a new proposal before submitting.
                  </p>
                )}
                <Button
                  variant="primary"
                  disabled={
                    busy ||
                    changed ||
                    !status?.configured ||
                    !costApproved ||
                    !uploadApproved ||
                    active.quote.estimated_cost_usd == null
                  }
                  onClick={() =>
                    act(async () => {
                      await api(
                        `/projects/${project!.id}/generations/${active.id}/approve`,
                        {
                          method: "POST",
                          body: JSON.stringify({
                            quote_token: active.quote_token,
                            approve_cost: costApproved,
                            approve_source_upload: uploadApproved,
                            max_cost_usd: cap,
                          }),
                        },
                      );
                    })
                  }
                >
                  Approve and generate
                </Button>
              </>
            )}
            {[
              "queued",
              "running",
              "downloading",
              "validating",
              "cancelling",
            ].includes(active.status) && (
              <>
                <div className="director-progress">
                  <LoaderCircle size={13} className="spin" />
                  {active.status}{" "}
                  {active.progress > 0
                    ? `· sampler ${(active.progress * 100).toFixed(0)}%`
                    : ""}
                </div>
                <Button
                  size="sm"
                  disabled={busy || active.status === "cancelling"}
                  onClick={() =>
                    act(async () => {
                      await api(
                        `/projects/${project!.id}/generations/${active.id}/cancel`,
                        { method: "POST" },
                      );
                    })
                  }
                >
                  Cancel generation
                </Button>
              </>
            )}
            {active.error && (
              <div className="director-error">{active.error}</div>
            )}
            {active.status === "interrupted" && (
              <div className="generation-actions">
                <Button
                  size="sm"
                  onClick={() =>
                    act(async () => {
                      await api(
                        `/projects/${project!.id}/generations/${active.id}/resume`,
                        { method: "POST" },
                      );
                    })
                  }
                >
                  Resume monitoring
                </Button>
                <Button
                  size="sm"
                  onClick={() =>
                    act(async () => {
                      await api(
                        `/projects/${project!.id}/generations/${active.id}/cancel`,
                        { method: "POST" },
                      );
                    })
                  }
                >
                  Cancel remote job
                </Button>
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    if (
                      window.confirm(
                        "Have you independently verified that the remote job and worker resources are cleaned up, and checked provider billing? This only stops local monitoring and does not stop a GPU or release the reserved budget.",
                      )
                    )
                      act(async () => {
                        await api(
                          `/projects/${project!.id}/generations/${active.id}/abandon-monitoring`,
                          {
                            method: "POST",
                            body: JSON.stringify({
                              confirm_provider_cleanup: true,
                            }),
                          },
                        );
                      });
                  }}
                >
                  Stop monitoring after cleanup
                </Button>
              </div>
            )}
            {active.status === "completed" && active.output_asset_id && (
              <>
                <video
                  data-testid="generation-preview"
                  controls
                  preload="metadata"
                  src={`/api/assets/${active.output_asset_id}/file`}
                />
                <label className="director-consent">
                  <input
                    type="checkbox"
                    aria-label="Confirm generated object motion"
                    checked={motionReviewed}
                    onChange={(e) => setMotionReviewed(e.target.checked)}
                  />
                  I reviewed actual object motion, not merely a still image or
                  camera transform.
                </label>
                <div className="generation-actions">
                  <Button
                    size="sm"
                    disabled={busy || !motionReviewed}
                    onClick={() => review("accepted")}
                  >
                    <Check size={13} />
                    Accept result
                  </Button>
                  <Button
                    size="sm"
                    variant="ghost"
                    disabled={busy}
                    onClick={() => review("rejected")}
                  >
                    <X size={13} />
                    Reject result
                  </Button>
                </div>
                <span className="selection-label">
                  Review: {active.decision}
                </span>
                <div className="generation-actions">
                  <Button
                    size="sm"
                    disabled={busy || active.decision !== "accepted"}
                    onClick={() => useClip("insert")}
                  >
                    Insert into timeline
                  </Button>
                  <Button
                    size="sm"
                    disabled={busy || active.decision !== "accepted" || !scene}
                    onClick={() => useClip("replace")}
                  >
                    Replace selected scene
                  </Button>
                </div>
                {active.original_url && (
                  <a
                    className="generation-original"
                    href={active.original_url}
                    download
                  >
                    Download preserved original output
                  </a>
                )}
              </>
            )}
            <Button
              size="sm"
              variant="ghost"
              disabled={busy}
              onClick={() => load(active, true)}
            >
              <RefreshCw size={12} />
              Regenerate as new proposal
            </Button>
          </article>
        )}
        <div className="generation-history">
          <h3>Generation history</h3>
          {jobs.map((j) => (
            <button key={j.id} onClick={() => load(j)}>
              <span>
                {j.id.slice(0, 8)} · {j.status} · {j.decision}
              </span>
              <small>{j.parameters.motion_prompt}</small>
            </button>
          ))}
        </div>
        {jobs.filter((j) => j.status === "completed").length > 1 && (
          <label className="field">
            Compare version
            <select
              value={compare}
              onChange={(e) => setCompare(e.target.value)}
            >
              <option value="">Choose another generation</option>
              {jobs
                .filter((j) => j.status === "completed" && j.id !== activeId)
                .map((j) => (
                  <option key={j.id} value={j.id}>
                    {j.id.slice(0, 8)} · seed {j.parameters.seed}
                  </option>
                ))}
            </select>
            {compare && (
              <video
                controls
                src={`/api/assets/${jobs.find((j) => j.id === compare)?.output_asset_id}/file`}
              />
            )}
          </label>
        )}
        {busy && (
          <div className="director-progress" role="status">
            <LoaderCircle size={14} className="spin" />
            Saving or validating request…
          </div>
        )}
        {error && (
          <div className="director-error" role="alert">
            {error}
          </div>
        )}
      </div>
    </div>
  );
}
