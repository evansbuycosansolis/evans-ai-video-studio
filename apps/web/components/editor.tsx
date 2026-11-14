"use client";
import { useEffect, useRef, useState } from "react";
import {
  ArrowDownToLine,
  ArrowLeft,
  ArrowRight,
  Check,
  ChevronDown,
  Copy,
  Film,
  FolderOpen,
  Image as ImageIcon,
  LoaderCircle,
  Music2,
  Plus,
  Redo2,
  Save,
  Scissors,
  Settings2,
  Sparkles,
  Trash2,
  Undo2,
  Upload,
  WandSparkles,
  X,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { Button } from "./ui/button";
import { Modal } from "./ui/modal";
import { Preview } from "./preview";
import { DirectorPanel } from "./director-panel";
import { GenerationPanel } from "./generation-panel";
import { TrimHandle } from "./trim-handle";
import { api } from "@/lib/api";
import {
  flushSave,
  matchMusic,
  openProject,
  splitScene,
  useEditor,
} from "@/lib/store";
import {
  Asset,
  AudioClip,
  Job,
  Project,
  Scene,
  Timeline,
  clock,
  duration,
} from "@/lib/types";

export function Editor() {
  const state = useEditor();
  const { project, assets, jobs, selected, dirty, saving, error } = state;
  const [projects, setProjects] = useState<Project[]>([]);
  const [filter, setFilter] = useState("all");
  const [uploading, setUploading] = useState("");
  const [showProjects, setShowProjects] = useState(false);
  const [showExport, setShowExport] = useState(false);
  const [exportMode, setExportMode] = useState<"export" | "publish">("export");
  const [publishJobId, setPublishJobId] = useState<string | null>(null);
  const [submittingRender, setSubmittingRender] = useState(false);
  const [renderError, setRenderError] = useState("");
  const renderSubmitting = useRef(false);
  const publishJob = jobs.find((j) => j.id === publishJobId);
  const publishActive =
    submittingRender ||
    (!!publishJob && ["queued", "running"].includes(publishJob.status));
  const [directorOpen, setDirectorOpen] = useState(false);
  const [generationOpen, setGenerationOpen] = useState(false);
  useEffect(() => {
    if (state.generationFocusId) {
      setGenerationOpen(true);
      setDirectorOpen(false);
    }
  }, [state.generationFocusId]);
  const [projectName, setProjectName] = useState("Untitled story");
  const [resolution, setResolution] = useState("720p");
  const [fps, setFps] = useState(30);
  const [zoom, setZoom] = useState(32);
  const [trimPreview, setTrimPreview] = useState<Timeline | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const timeline = trimPreview || project?.timeline;
  const total = timeline ? duration(timeline) : 0;
  const selectedScene = timeline?.scenes.find((c) => c.id === selected);
  const selectedAudio = timeline?.audio.find((c) => c.id === selected);
  const selectedAsset = assets.find(
    (a) => a.id === (selectedScene ?? selectedAudio)?.media_id,
  );
  const failure = (e: unknown) =>
    useEditor.setState({ error: (e as Error).message });
  useEffect(() => {
    api<Project[]>("/projects")
      .then(async (list) => {
        setProjects(list);
        const last = localStorage.getItem("evans:last-project");
        if (list.length)
          await openProject(
            list.some((p) => p.id === last) ? last! : list[0].id,
          );
        else setShowProjects(true);
      })
      .catch(failure);
  }, []);
  useEffect(() => {
    if (!dirty) return;
    const timeout = setTimeout(() => {
      flushSave().catch(() => {});
    }, 800);
    return () => clearTimeout(timeout);
  }, [project?.timeline, dirty]);
  useEffect(() => {
    const before = (e: BeforeUnloadEvent) => {
      if (useEditor.getState().dirty) {
        e.preventDefault();
        e.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", before);
    return () => window.removeEventListener("beforeunload", before);
  }, []);
  useEffect(() => {
    if (!project) return;
    const id = project.id;
    const timer = setInterval(() => {
      api<Job[]>(`/projects/${id}/jobs`)
        .then((j) => {
          if (useEditor.getState().project?.id === id)
            useEditor.setState({ jobs: j });
        })
        .catch(() => {});
    }, 1500);
    return () => clearInterval(timer);
  }, [project?.id]);
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      if (
        (e.target as HTMLElement).closest(
          "input,textarea,select,button,[contenteditable]",
        )
      )
        return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) useEditor.getState().redo();
        else useEditor.getState().undo();
      }
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "s") {
        e.preventDefault();
        flushSave().catch(() => {});
      }
      if (e.code === "Space") {
        e.preventDefault();
        const s = useEditor.getState();
        if (s.project && duration(s.project.timeline))
          useEditor.setState({
            playing: !s.playing,
            playhead:
              s.playhead >= duration(s.project.timeline) ? 0 : s.playhead,
          });
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, []);
  const importFiles = async (files: FileList | null) => {
    if (!files || !project) return;
    const id = project.id;
    for (const [i, file] of Array.from(files).entries()) {
      setUploading(`${i + 1}/${files.length} · ${file.name}`);
      try {
        const form = new FormData();
        form.append("file", file);
        const asset = await api<Asset>(`/projects/${id}/assets`, {
          method: "POST",
          body: form,
        });
        if (useEditor.getState().project?.id === id)
          useEditor.setState((s) => ({ assets: [...s.assets, asset] }));
      } catch (e) {
        failure(e);
      }
    }
    setUploading("");
    if (input.current) input.current.value = "";
  };
  const create = async () => {
    try {
      const p = await api<Project>("/projects", {
        method: "POST",
        body: JSON.stringify({ name: projectName }),
      });
      await openProject(p.id);
      setProjects(await api<Project[]>("/projects"));
      setShowProjects(false);
    } catch (e) {
      failure(e);
    }
  };
  const removeSelected = () =>
    state.edit((t) => {
      t.scenes = t.scenes.filter((c) => c.id !== selected);
      t.audio = t.audio.filter((c) => c.id !== selected);
    });
  const move = (delta: number) =>
    state.edit((t) => {
      const i = t.scenes.findIndex((c) => c.id === selected);
      const to = i + delta;
      if (i >= 0 && to >= 0 && to < t.scenes.length)
        [t.scenes[i], t.scenes[to]] = [t.scenes[to], t.scenes[i]];
    });
  const duplicate = () =>
    state.edit((t) => {
      const i = t.scenes.findIndex((c) => c.id === selected);
      if (i >= 0)
        t.scenes.splice(i + 1, 0, {
          ...structuredClone(t.scenes[i]),
          id: crypto.randomUUID(),
        });
      const a = t.audio.find((c) => c.id === selected);
      if (a)
        t.audio.push({
          ...structuredClone(a),
          id: crypto.randomUUID(),
          start: a.start + a.duration,
        });
    });
  const updateScene = (patch: Partial<Scene>) =>
    state.edit((t) => {
      const s = t.scenes.find((c) => c.id === selected);
      if (s) Object.assign(s, patch);
    });
  const updateAudio = (patch: Partial<AudioClip>) =>
    state.edit((t) => {
      const a = t.audio.find((c) => c.id === selected);
      if (a) Object.assign(a, patch);
    });
  const exportVideo = async (publish = false) => {
    if (!project || renderSubmitting.current) return;
    renderSubmitting.current = true;
    setSubmittingRender(true);
    setRenderError("");
    const id = project.id;
    try {
      await flushSave();
      if (useEditor.getState().project?.id !== id)
        throw new Error("Project changed. Publish the current project again.");
      const j = await api<Job>(`/projects/${id}/exports`, {
        method: "POST",
        body: JSON.stringify({ resolution, fps }),
      });
      if (useEditor.getState().project?.id === id) {
        useEditor.setState((s) => ({ jobs: [j, ...s.jobs] }));
        if (publish) setPublishJobId(j.id);
      }
    } catch (e) {
      setRenderError((e as Error).message);
      failure(e);
    } finally {
      renderSubmitting.current = false;
      setSubmittingRender(false);
    }
  };
  const drop = (e: React.DragEvent, target?: string) => {
    e.preventDefault();
    const media = e.dataTransfer.getData("evans-media");
    const clip = e.dataTransfer.getData("evans-scene");
    if (media) {
      const a = assets.find((a) => a.id === media);
      if (a) state.add(a);
    } else if (clip && target && clip !== target)
      state.edit((t) => {
        const from = t.scenes.findIndex((s) => s.id === clip);
        const to = t.scenes.findIndex((s) => s.id === target);
        if (from >= 0 && to >= 0) {
          const [s] = t.scenes.splice(from, 1);
          t.scenes.splice(to, 0, s);
        }
      });
  };
  return (
    <main className="studio">
      <header className="topbar">
        <a className="brand" href="/" aria-label="Evans AI Video Studio home">
          <span className="brand-icon">
            <Film size={21} />
          </span>
          <span>
            EVANS<span className="brand-sub">AI VIDEO STUDIO</span>
          </span>
        </a>
        <div className="project-title">
          <Button
            variant="ghost"
            disabled={!!uploading || state.directorApplying}
            onClick={async () => {
              try {
                setProjects(await api<Project[]>("/projects"));
                setShowProjects(true);
              } catch (e) {
                failure(e);
              }
            }}
          >
            <FolderOpen size={15} />
            <span>{project?.name ?? "Choose a project"}</span>
            <ChevronDown size={13} />
          </Button>
          <span className="save-state">
            {saving ? (
              <>
                <LoaderCircle size={12} className="spin" /> Saving
              </>
            ) : dirty ? (
              <>
                <span className="status-dot warning" /> Unsaved
              </>
            ) : (
              <>
                <Check size={12} /> Saved locally
              </>
            )}
          </span>
        </div>
        <div className="header-actions">
          <span className="local-badge">
            <span className="status-dot" />
            LOCAL WORKSPACE
          </span>
          <Button
            size="icon"
            variant="ghost"
            aria-label="Save project"
            disabled={!project}
            onClick={() => flushSave().catch(() => {})}
          >
            <Save size={17} />
          </Button>
          <Button
            variant="ghost"
            disabled={!timeline?.scenes.length}
            onClick={() => {
              setExportMode("export");
              setShowExport(true);
            }}
          >
            <ArrowDownToLine size={16} />
            Export video
          </Button>
          <Button
            variant="primary"
            aria-label="Publish"
            title="Compile the timeline and music into one MP4"
            disabled={!timeline?.scenes.length || publishActive}
            onClick={() => {
              setExportMode("publish");
              setPublishJobId(null);
              setShowExport(true);
              void exportVideo(true);
            }}
          >
            {publishActive ? (
              <LoaderCircle size={16} className="spin" />
            ) : (
              <Film size={16} />
            )}
            {publishActive ? "Publishing…" : "Publish"}
          </Button>
        </div>
      </header>
      {error && (
        <div className="error-banner" role="alert">
          <span>{error}</span>
          {dirty && (
            <Button size="sm" onClick={() => flushSave().catch(() => {})}>
              Retry save
            </Button>
          )}
          <Button
            size="icon"
            variant="ghost"
            aria-label="Dismiss error"
            onClick={() => useEditor.setState({ error: null })}
          >
            <X size={16} />
          </Button>
        </div>
      )}
      <div className="workspace">
        <aside className="library">
          <div className="panel-heading">
            <span>MEDIA LIBRARY</span>
            <span className="count">{assets.length}</span>
          </div>
          <div className="library-body">
            <input
              type="file"
              ref={input}
              hidden
              multiple
              accept=".jpg,.jpeg,.png,.webp,.mp4,.mov,.webm,.mp3,.wav,.m4a"
              onChange={(e) => importFiles(e.target.files)}
            />
            <button
              className="import-zone"
              disabled={!project || !!uploading}
              onClick={() => input.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                if (!uploading) importFiles(e.dataTransfer.files);
              }}
            >
              {uploading ? (
                <LoaderCircle size={23} className="spin" />
              ) : (
                <Upload size={23} />
              )}
              <strong>
                {uploading ? "Importing media…" : "Import your media"}
              </strong>
              <span>{uploading || "Drop files here or browse"}</span>
              <small>Photos · Video · Music</small>
            </button>
            <div className="filter-tabs">
              {["all", "image", "video", "audio"].map((f) => (
                <button
                  key={f}
                  className={filter === f ? "active" : ""}
                  onClick={() => setFilter(f)}
                >
                  {f === "all"
                    ? "All media"
                    : f === "image"
                      ? "Photos"
                      : f === "video"
                        ? "Video"
                        : "Audio"}
                </button>
              ))}
            </div>
            <div className="asset-grid">
              {assets
                .filter((a) => filter === "all" || a.kind === filter)
                .map((a) => (
                  <button
                    className={`asset-card ${a.missing ? "missing" : ""}`}
                    key={a.id}
                    title={`Add ${a.name} to timeline`}
                    aria-label={`Add ${a.name} to timeline`}
                    draggable={!a.missing}
                    onDragStart={(e) =>
                      e.dataTransfer.setData("evans-media", a.id)
                    }
                    onClick={() => state.add(a)}
                  >
                    <div className="asset-thumb">
                      {a.thumbnail_url ? (
                        <img src={a.thumbnail_url} alt="" />
                      ) : (
                        <Music2 size={28} />
                      )}
                      <span className="asset-kind">
                        {a.kind === "image" ? (
                          <ImageIcon size={11} />
                        ) : a.kind === "video" ? (
                          <Film size={11} />
                        ) : (
                          <Music2 size={11} />
                        )}
                      </span>
                      <span className="asset-add">
                        <Plus size={15} />
                      </span>
                      {a.kind !== "image" && (
                        <span className="asset-duration">
                          {clock(a.duration)}
                        </span>
                      )}
                    </div>
                    <span className="asset-name">
                      {a.missing ? "Missing · " : ""}
                      {a.name}
                    </span>
                  </button>
                ))}
            </div>
            {!assets.length && (
              <p className="empty-hint">
                Your originals stay untouched.
                <br />
                Click or drag imported media to add it to your story.
              </p>
            )}
          </div>
          <div className="library-footer">
            <span className="status-dot" />
            On your device{" "}
            <span>
              {assets.length
                ? `${(assets.reduce((n, a) => n + a.size, 0) / 1024 / 1024).toFixed(1)} MB`
                : "No media yet"}
            </span>
          </div>
        </aside>
        <Preview />
        <aside className="inspector">
          <div
            className="inspector-tabs"
            role="tablist"
            aria-label="Editor inspector"
          >
            <button
              role="tab"
              aria-selected={!directorOpen && !generationOpen}
              onClick={() => {
                setDirectorOpen(false);
                setGenerationOpen(false);
              }}
            >
              Scene settings
            </button>
            <button
              role="tab"
              aria-selected={directorOpen}
              onClick={() => {
                setDirectorOpen(true);
                setGenerationOpen(false);
              }}
            >
              <Sparkles size={13} />
              AI Director
            </button>
            <button
              role="tab"
              aria-selected={generationOpen}
              onClick={() => {
                setGenerationOpen(true);
                setDirectorOpen(false);
              }}
            >
              AI Motion
            </button>
          </div>
          {generationOpen ? (
            <GenerationPanel key={project?.id} />
          ) : directorOpen ? (
            <DirectorPanel />
          ) : (
            <>
              <div className="panel-heading">
                <span>
                  <Settings2 size={14} /> SCENE SETTINGS
                </span>
                <span className="count">
                  {selectedScene ? "VISUAL" : selectedAudio ? "AUDIO" : "—"}
                </span>
              </div>
              <div className="inspector-body">
                {selectedScene && selectedAsset ? (
                  <>
                    <div className="selection-label">
                      SCENE {(timeline?.scenes.indexOf(selectedScene) ?? 0) + 1}
                    </div>
                    <h3>{selectedAsset.name}</h3>
                    <div className="field-row">
                      <NumberField
                        label="Duration (s)"
                        value={selectedScene.duration}
                        min={0.1}
                        max={
                          selectedAsset.kind === "video"
                            ? selectedAsset.duration - selectedScene.trim_in
                            : 3600
                        }
                        onChange={(n) => updateScene({ duration: n })}
                      />
                      <NumberField
                        label="Trim in (s)"
                        value={selectedScene.trim_in}
                        min={0}
                        max={
                          selectedAsset.kind === "video"
                            ? Math.max(
                                0,
                                selectedAsset.duration - selectedScene.duration,
                              )
                            : 0
                        }
                        disabled={selectedAsset.kind === "image"}
                        onChange={(n) => updateScene({ trim_in: n })}
                      />
                    </div>
                    <label className="field">
                      Framing
                      <select
                        value={selectedScene.transform.fit}
                        onChange={(e) =>
                          updateScene({
                            transform: {
                              ...selectedScene.transform,
                              fit: e.target.value as "contain" | "cover",
                            },
                          })
                        }
                      >
                        <option value="contain">Fit · keep entire image</option>
                        <option value="cover">Fill · crop to frame</option>
                      </select>
                    </label>
                    <label className="field">
                      Smart Motion
                      <span className="field-description">
                        Local camera animation
                      </span>
                      <select
                        value={selectedScene.animation}
                        disabled={selectedAsset.kind !== "image"}
                        onChange={(e) =>
                          updateScene({
                            animation: e.target.value as Scene["animation"],
                          })
                        }
                      >
                        <option value="none">Still / original clip</option>
                        <option value="zoom_in">Slow zoom in</option>
                        <option value="zoom_out">Slow zoom out</option>
                        <option value="pan_left">Pan left</option>
                        <option value="pan_right">Pan right</option>
                      </select>
                    </label>
                    <NumberField
                      label="Base zoom"
                      value={selectedScene.transform.zoom}
                      min={1}
                      max={2}
                      onChange={(n) =>
                        updateScene({
                          transform: { ...selectedScene.transform, zoom: n },
                        })
                      }
                    />
                    <label className="field">
                      Transition
                      <select
                        value={selectedScene.transition.type}
                        onChange={(e) =>
                          updateScene({
                            transition: {
                              ...selectedScene.transition,
                              type: e.target.value as "none" | "fade",
                            },
                          })
                        }
                      >
                        <option value="none">Straight cut</option>
                        <option value="fade">Fade through black</option>
                      </select>
                    </label>
                    {selectedScene.transition.type === "fade" && (
                      <NumberField
                        label="Fade length (s)"
                        value={selectedScene.transition.duration}
                        min={0}
                        max={Math.min(3, selectedScene.duration / 2)}
                        onChange={(n) =>
                          updateScene({
                            transition: {
                              ...selectedScene.transition,
                              duration: n,
                            },
                          })
                        }
                      />
                    )}
                    <label className="field">
                      Replace source
                      <select
                        value={selectedScene.media_id}
                        onChange={(e) => {
                          const a = assets.find(
                            (a) => a.id === e.target.value,
                          )!;
                          updateScene({
                            media_id: a.id,
                            trim_in: 0,
                            duration:
                              a.kind === "video"
                                ? Math.min(selectedScene.duration, a.duration)
                                : selectedScene.duration,
                            animation:
                              a.kind === "video"
                                ? "none"
                                : selectedScene.animation,
                          });
                        }}
                      >
                        {assets
                          .filter((a) => a.kind !== "audio" && !a.missing)
                          .map((a) => (
                            <option key={a.id} value={a.id}>
                              {a.name}
                            </option>
                          ))}
                      </select>
                    </label>
                  </>
                ) : selectedAudio && selectedAsset ? (
                  <>
                    <div className="selection-label">SOUNDTRACK</div>
                    <h3>{selectedAsset.name}</h3>
                    <div className="field-row">
                      <NumberField
                        label="Start (s)"
                        value={selectedAudio.start}
                        min={0}
                        max={3600 - selectedAudio.duration}
                        onChange={(n) => updateAudio({ start: n })}
                      />
                      <NumberField
                        label="Trim in (s)"
                        value={selectedAudio.trim_in}
                        min={0}
                        max={selectedAsset.duration - selectedAudio.duration}
                        onChange={(n) => updateAudio({ trim_in: n })}
                      />
                    </div>
                    <NumberField
                      label="Duration (s)"
                      value={selectedAudio.duration}
                      min={0.1}
                      max={selectedAsset.duration - selectedAudio.trim_in}
                      onChange={(n) => updateAudio({ duration: n })}
                    />
                    <label className="field">
                      Volume · {Math.round(selectedAudio.volume * 100)}%
                      <input
                        type="range"
                        min={0}
                        max={1}
                        step={0.01}
                        value={selectedAudio.volume}
                        onChange={(e) =>
                          updateAudio({ volume: +e.target.value })
                        }
                      />
                    </label>
                    <div className="field-row">
                      <NumberField
                        label="Fade in (s)"
                        value={selectedAudio.fade_in}
                        min={0}
                        max={Math.min(10, selectedAudio.duration)}
                        onChange={(n) => updateAudio({ fade_in: n })}
                      />
                      <NumberField
                        label="Fade out (s)"
                        value={selectedAudio.fade_out}
                        min={0}
                        max={Math.min(10, selectedAudio.duration)}
                        onChange={(n) => updateAudio({ fade_out: n })}
                      />
                    </div>
                    <Button
                      disabled={!timeline?.scenes.length}
                      onClick={matchMusic}
                    >
                      <WandSparkles size={14} />
                      Match scenes to music
                    </Button>
                    <p className="field-description">
                      Distributes scene durations evenly across the soundtrack.
                      Beat alignment comes in Phase 4.
                    </p>
                  </>
                ) : (
                  <div className="inspector-empty">
                    <Settings2 size={24} />
                    <h3>Make it your own.</h3>
                    <p>
                      Select a timeline clip to trim it, add camera motion, or
                      shape your soundtrack.
                    </p>
                  </div>
                )}
                {(selectedScene || selectedAudio) && (
                  <div className="clip-actions">
                    <Button size="sm" onClick={duplicate}>
                      <Copy size={13} />
                      Duplicate
                    </Button>
                    <Button size="sm" variant="danger" onClick={removeSelected}>
                      <Trash2 size={13} />
                      Remove
                    </Button>
                  </div>
                )}
                <div className="director-card">
                  <div>
                    <Sparkles size={17} />
                    <strong>AI Director</strong>
                    <span className="phase-badge">PHASE 2</span>
                  </div>
                  <p>
                    Describe it. Generate it.
                    <br />
                    Edit it. Export it.
                  </p>
                  <small>
                    Plan edits in conversation, review the changes, then
                    approve. Smart Motion runs locally; AI Motion requires a
                    configured GPU worker and separate cost approval.
                  </small>
                  <button onClick={() => setDirectorOpen(true)}>
                    Open AI Director
                  </button>
                </div>
              </div>
            </>
          )}
        </aside>
      </div>
      <section className="timeline-panel">
        <div className="timeline-toolbar">
          <div className="timeline-tools">
            <span className="timeline-label">YOUR STORY</span>
            <span className="divider" />
            <Button
              variant="ghost"
              size="icon"
              aria-label="Undo"
              title="Undo (Ctrl+Z)"
              disabled={!state.past.length}
              onClick={state.undo}
            >
              <Undo2 size={17} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Redo"
              title="Redo (Ctrl+Shift+Z)"
              disabled={!state.future.length}
              onClick={state.redo}
            >
              <Redo2 size={17} />
            </Button>
            <span className="divider" />
            <Button
              variant="ghost"
              size="sm"
              disabled={!selectedScene}
              onClick={splitScene}
            >
              <Scissors size={15} />
              Split
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Move scene earlier"
              disabled={!selectedScene || timeline?.scenes[0].id === selected}
              onClick={() => move(-1)}
            >
              <ArrowLeft size={16} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Move scene later"
              disabled={
                !selectedScene || timeline?.scenes.at(-1)?.id === selected
              }
              onClick={() => move(1)}
            >
              <ArrowRight size={16} />
            </Button>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Delete selected clip"
              disabled={!selectedScene && !selectedAudio}
              onClick={removeSelected}
            >
              <Trash2 size={16} />
            </Button>
          </div>
          <div className="timeline-meta">
            <span>
              {timeline?.scenes.length ?? 0} scenes{" "}
              <span className="separator">·</span> {clock(total)}
            </span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Zoom out timeline"
              onClick={() => setZoom(Math.max(4, zoom / 1.5))}
            >
              <ZoomOut size={15} />
            </Button>
            <span className="zoom-value">{Math.round((zoom / 32) * 100)}%</span>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Zoom in timeline"
              onClick={() => setZoom(Math.min(160, zoom * 1.5))}
            >
              <ZoomIn size={15} />
            </Button>
          </div>
        </div>
        <div className="timeline-layout">
          <div className="track-labels">
            <div className="ruler-label">TRACKS</div>
            <div>
              <Film size={15} />
              <span>
                Video / photos<small>Main story</small>
              </span>
            </div>
            <div>
              <Music2 size={15} />
              <span>
                Music<small>Soundtrack</small>
              </span>
            </div>
            <div className="disabled-track">
              T
              <span>
                Text<small>Later phase</small>
              </span>
            </div>
          </div>
          <div className="timeline-scroll">
            <div
              className="timeline-content"
              style={{
                width: Math.max(
                  720,
                  Math.max(
                    total,
                    ...(timeline?.audio.map((a) => a.start + a.duration) ?? [
                      0,
                    ]),
                  ) *
                    zoom +
                    120,
                ),
              }}
            >
              <div
                className="ruler"
                onClick={(e) => {
                  const x =
                    e.clientX - e.currentTarget.getBoundingClientRect().left;
                  useEditor.setState({
                    playhead: Math.min(total, Math.max(0, x / zoom)),
                    playing: false,
                  });
                }}
              >
                {Array.from(
                  {
                    length:
                      Math.ceil(
                        Math.max(24, total) /
                          Math.max(1, Math.round(80 / zoom)),
                      ) + 1,
                  },
                  (_, i) => i * Math.max(1, Math.round(80 / zoom)),
                ).map((t) => (
                  <span key={t} style={{ left: t * zoom }}>
                    {clock(t)}
                  </span>
                ))}
              </div>
              <div
                className="visual-track"
                data-testid="visual-track"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => drop(e)}
              >
                {timeline?.scenes.map((s, i) => {
                  const a = assets.find((a) => a.id === s.media_id);
                  return (
                    <div
                      key={s.id}
                      data-testid="scene-clip"
                      draggable={!trimPreview}
                      className={`scene-clip ${selected === s.id ? "selected" : ""} ${state.directorHighlights.includes(s.id) ? "director-affected" : ""}`}
                      style={{
                        left: s.start * zoom,
                        width: Math.max(5, s.duration * zoom - 3),
                      }}
                      title={`${i + 1}. ${a?.name} · ${s.duration.toFixed(2)}s`}
                      onClick={() =>
                        useEditor.setState({
                          selected: s.id,
                          playhead: s.start,
                          playing: false,
                        })
                      }
                      onDragStart={(e) =>
                        e.dataTransfer.setData("evans-scene", s.id)
                      }
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        e.stopPropagation();
                        drop(e, s.id);
                      }}
                    >
                      <button
                        type="button"
                        className="clip-select"
                        aria-label={`Select scene ${i + 1}: ${a?.name || "Missing media"}`}
                      >
                        <span
                          className="clip-thumbnail"
                          style={{
                            backgroundImage: a?.thumbnail_url
                              ? `url("${a.thumbnail_url}")`
                              : undefined,
                          }}
                        />
                        <span className="clip-caption">
                          <b>{String(i + 1).padStart(2, "0")}</b>
                          <span>{a?.name ?? "Missing media"}</span>
                        </span>
                        <span className="clip-info">
                          {s.animation !== "none" && <WandSparkles size={10} />}{" "}
                          {s.duration.toFixed(1)}s{" "}
                          {s.transition.type === "fade" ? " · fade" : ""}
                        </span>
                      </button>
                      {a &&
                        !a.missing &&
                        (["start", "end"] as const).map((edge) => (
                          <TrimHandle
                            key={edge}
                            id={s.id}
                            edge={edge}
                            name={a.name}
                            timeline={project!.timeline}
                            assets={assets}
                            zoom={zoom}
                            onPreview={setTrimPreview}
                          />
                        ))}
                    </div>
                  );
                })}
                {!timeline?.scenes.length && (
                  <div className="track-placeholder">
                    <Plus size={16} />
                    Drop photos or video here to begin your story
                  </div>
                )}
              </div>
              <div
                className="audio-track"
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => drop(e)}
              >
                {timeline?.audio.map((c, i) => {
                  const a = assets.find((a) => a.id === c.media_id);
                  return (
                    <div
                      key={c.id}
                      data-testid="audio-clip"
                      className={`audio-clip ${selected === c.id ? "selected" : ""}`}
                      style={{
                        left: c.start * zoom,
                        width: Math.max(10, c.duration * zoom - 3),
                        top: 7 + (i % 2) * 18,
                      }}
                      onClick={() =>
                        useEditor.setState({ selected: c.id, playing: false })
                      }
                    >
                      <button
                        type="button"
                        className="clip-select"
                        aria-label={`Select music: ${a?.name || "Missing media"}`}
                      >
                        <span>
                          <Music2 size={11} />
                          {a?.name} · {clock(c.duration)}
                        </span>
                        <div className="waveform">
                          {(a?.waveform ?? [])
                            .slice(
                              Math.floor(
                                (c.trim_in / (a?.duration || 1)) *
                                  (a?.waveform.length || 0),
                              ),
                              Math.ceil(
                                ((c.trim_in + c.duration) /
                                  (a?.duration || 1)) *
                                  (a?.waveform.length || 0),
                              ),
                            )
                            .map((v, n) => (
                              <i
                                key={n}
                                style={{ height: `${Math.max(8, v * 100)}%` }}
                              />
                            ))}
                        </div>
                      </button>
                      {a &&
                        !a.missing &&
                        (["start", "end"] as const).map((edge) => (
                          <TrimHandle
                            key={edge}
                            id={c.id}
                            edge={edge}
                            name={a.name}
                            timeline={project!.timeline}
                            assets={assets}
                            zoom={zoom}
                            onPreview={setTrimPreview}
                          />
                        ))}
                    </div>
                  );
                })}
                {!timeline?.audio.length && (
                  <div className="track-placeholder">
                    <Music2 size={15} />
                    Add music to bring your story to life
                  </div>
                )}
              </div>
              <div className="text-track">
                <span>
                  Text and subtitles will be available in a later phase
                </span>
              </div>
              <div className="playhead" style={{ left: state.playhead * zoom }}>
                <span />
              </div>
            </div>
          </div>
        </div>
        <footer className="statusbar">
          <span>
            <span className="status-dot" />
            Phase 1 · Local editor
          </span>
          <span>Smart Motion · CPU rendering · Originals preserved</span>
          <span>
            Space to play <span className="separator">/</span> Ctrl + Z to undo
          </span>
        </footer>
      </section>
      {showProjects && (
        <Modal
          title="Projects"
          onClose={() => {
            if (project) setShowProjects(false);
          }}
        >
          <div className="modal-heading">
            <div>
              <span className="eyebrow">YOUR WORKSPACE</span>
              <h2 id="project-dialog">Every story has a beginning.</h2>
            </div>
            {project && (
              <Button
                variant="ghost"
                size="icon"
                aria-label="Close projects"
                onClick={() => setShowProjects(false)}
              >
                <X size={18} />
              </Button>
            )}
          </div>
          <p className="subtle">
            Create a project or pick up where you left off. Everything is stored
            on this computer.
          </p>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              create();
            }}
            className="create-project"
          >
            <input
              aria-label="New project name"
              value={projectName}
              maxLength={120}
              onChange={(e) => setProjectName(e.target.value)}
              placeholder="Name your story"
            />
            <Button
              variant="primary"
              type="submit"
              disabled={!projectName.trim() || saving}
            >
              <Plus size={15} />
              Create project
            </Button>
          </form>
          <div className="project-list">
            {projects.map((p) => (
              <div key={p.id}>
                <button
                  onClick={async () => {
                    try {
                      await openProject(p.id);
                      setShowProjects(false);
                    } catch (e) {
                      failure(e);
                    }
                  }}
                >
                  <span className="project-icon">
                    <Film size={21} />
                  </span>
                  <span>
                    <strong>{p.name}</strong>
                    <small>
                      {p.timeline.scenes.length} scenes ·{" "}
                      {clock(duration(p.timeline))} ·{" "}
                      {new Date(p.updated_at).toLocaleDateString()}
                    </small>
                  </span>
                  <ArrowRight size={16} />
                </button>
                <Button
                  size="icon"
                  variant="ghost"
                  aria-label={`Delete ${p.name}`}
                  onClick={async () => {
                    if (
                      !window.confirm(
                        `Delete “${p.name}” and all its imported media, history, and exports? This cannot be undone.`,
                      )
                    )
                      return;
                    try {
                      if (project?.id === p.id) await flushSave();
                      await api(`/projects/${p.id}`, { method: "DELETE" });
                      if (project?.id === p.id) {
                        useEditor.setState({
                          project: null,
                          assets: [],
                          jobs: [],
                          past: [],
                          future: [],
                          dirty: false,
                          selected: null,
                          playing: false,
                        });
                        localStorage.removeItem("evans:last-project");
                      }
                      setProjects(await api<Project[]>("/projects"));
                    } catch (e) {
                      failure(e);
                    }
                  }}
                >
                  <Trash2 size={16} />
                </Button>
              </div>
            ))}
          </div>
          {project && (
            <div className="rename-project">
              <Button
                size="sm"
                onClick={async () => {
                  const name = window.prompt("Project name", project.name);
                  if (!name?.trim()) return;
                  try {
                    const p = await api<Project>(`/projects/${project.id}`, {
                      method: "PATCH",
                      body: JSON.stringify({ name }),
                    });
                    useEditor.setState((s) => ({
                      project: s.project
                        ? { ...s.project, name: p.name }
                        : null,
                    }));
                    setProjects(await api<Project[]>("/projects"));
                  } catch (e) {
                    failure(e);
                  }
                }}
              >
                Rename current project
              </Button>
            </div>
          )}
        </Modal>
      )}
      {showExport && (
        <Modal
          title={exportMode === "publish" ? "Publish video" : "Export video"}
          className="export-modal"
          onClose={() => setShowExport(false)}
        >
          <div className="modal-heading">
            <div>
              <span className="eyebrow">THE FINAL CUT</span>
              <h2 id="export-dialog">
                {exportMode === "publish"
                  ? publishJob?.status === "completed"
                    ? "Your video is ready."
                    : "Publishing your video."
                  : "Ready for the big screen."}
              </h2>
            </div>
            <Button
              variant="ghost"
              size="icon"
              aria-label="Close export"
              onClick={() => setShowExport(false)}
            >
              <X size={18} />
            </Button>
          </div>
          <p className="subtle">
            {exportMode === "publish" && (
              <>
                Your timeline scenes, edits and music are compiled into one
                video.
                <br />
              </>
            )}
            H.264 video · AAC audio · MP4 · 16:9
            <br />
            Rendered locally with the CPU. No GPU charges.
          </p>
          {exportMode === "export" && (
            <>
              <div className="field-row">
                <label className="field">
                  Resolution
                  <select
                    value={resolution}
                    onChange={(e) => setResolution(e.target.value)}
                  >
                    <option value="720p">1280 × 720</option>
                    <option value="1080p">1920 × 1080</option>
                  </select>
                </label>
                <label className="field">
                  Frame rate
                  <select value={fps} onChange={(e) => setFps(+e.target.value)}>
                    {[24, 25, 30, 60].map((n) => (
                      <option key={n} value={n}>
                        {n} fps
                      </option>
                    ))}
                  </select>
                </label>
              </div>
              <Button
                variant="primary"
                disabled={saving || submittingRender || !total}
                onClick={() => exportVideo()}
              >
                <ArrowDownToLine size={16} />
                Render saved timeline · {clock(total)}
              </Button>
            </>
          )}
          {exportMode === "publish" && submittingRender && (
            <p role="status">Saving your edits and starting the video…</p>
          )}
          {renderError && <p role="alert">{renderError}</p>}
          <div className="render-list">
            {(exportMode === "publish"
              ? jobs.filter((j) => j.id === publishJobId)
              : jobs
            ).map((j) => (
              <div className="render-job" key={j.id}>
                <div>
                  <strong>
                    {j.settings.resolution} · {j.settings.fps} fps
                  </strong>
                  <span>
                    {j.status === "completed"
                      ? "Ready"
                      : j.status === "running"
                        ? `Rendering · ${Math.round(j.progress * 100)}%`
                        : j.status}
                  </span>
                </div>
                <progress max={1} value={j.progress} />
                {j.error && <p role="alert">{j.error}</p>}
                {j.download_url && (
                  <>
                    <video controls preload="metadata" src={j.download_url} />
                    <Button asChild size="sm">
                      <a href={j.download_url} download>
                        <ArrowDownToLine size={14} />
                        Download MP4
                      </a>
                    </Button>
                  </>
                )}
                {["queued", "running"].includes(j.status) && (
                  <Button
                    size="sm"
                    variant="ghost"
                    onClick={() =>
                      api<Job>(`/jobs/${j.id}/cancel`, { method: "POST" })
                        .then((updated) =>
                          useEditor.setState((s) => ({
                            jobs: s.jobs.map((j) =>
                              j.id === updated.id ? updated : j,
                            ),
                          })),
                        )
                        .catch(failure)
                    }
                  >
                    Cancel render
                  </Button>
                )}
              </div>
            ))}
          </div>
        </Modal>
      )}
    </main>
  );
}

function NumberField({
  label,
  value,
  min,
  max,
  disabled,
  onChange,
}: {
  label: string;
  value: number;
  min: number;
  max: number;
  disabled?: boolean;
  onChange: (n: number) => void;
}) {
  const [draft, setDraft] = useState(String(value));
  useEffect(() => setDraft(String(Math.round(value * 1000) / 1000)), [value]);
  const commit = () => {
    const n = Number(draft);
    if (draft.trim() && Number.isFinite(n) && n >= min && n <= max) {
      if (n !== value) onChange(n);
    } else setDraft(String(value));
  };
  return (
    <label className="field">
      {label}
      <input
        type="number"
        min={min}
        max={max}
        step="0.1"
        value={draft}
        disabled={disabled}
        onChange={(e) => setDraft(e.target.value)}
        onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") e.currentTarget.blur();
        }}
      />
    </label>
  );
}
