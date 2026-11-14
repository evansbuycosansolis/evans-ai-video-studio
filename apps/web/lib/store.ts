import { create } from "zustand";
import { api } from "./api";
import {
  canonical,
  Timeline,
  Project,
  Asset,
  Job,
  Scene,
  duration,
} from "./types";

type State = {
  project: Project | null;
  assets: Asset[];
  jobs: Job[];
  past: Timeline[];
  future: Timeline[];
  pastPlanIds: (string | null)[];
  futurePlanIds: (string | null)[];
  pendingDescription: string;
  pendingPlanId: string | null;
  directorApplying: boolean;
  directorHighlights: string[];
  generationFocusId: string | null;
  selected: string | null;
  playhead: number;
  playing: boolean;
  dirty: boolean;
  saving: boolean;
  error: string | null;
  edit: (fn: (t: Timeline) => void) => void;
  undo: () => void;
  redo: () => void;
  add: (asset: Asset) => void;
};
export const useEditor = create<State>((set, get) => ({
  project: null,
  assets: [],
  jobs: [],
  past: [],
  future: [],
  pastPlanIds: [],
  futurePlanIds: [],
  pendingDescription: "Manual edit",
  pendingPlanId: null,
  directorApplying: false,
  directorHighlights: [],
  generationFocusId: null,
  selected: null,
  playhead: 0,
  playing: false,
  dirty: false,
  saving: false,
  error: null,
  edit(fn) {
    const s = get();
    if (!s.project || s.directorApplying) return;
    const next = structuredClone(s.project.timeline);
    fn(next);
    if (
      next.scenes.length > 500 ||
      next.audio.length > 16 ||
      duration(next) > 3600 ||
      next.audio.some((a) => a.start + a.duration > 3600)
    ) {
      set({
        error:
          "Project limit: one hour, 500 visual scenes, and 16 audio clips.",
      });
      return;
    }
    set({
      project: { ...s.project, timeline: canonical(next) },
      past: [...s.past, s.project.timeline].slice(-100),
      pastPlanIds: [
        ...s.past.map((_, i) => s.pastPlanIds[i] ?? null),
        null,
      ].slice(-100),
      future: [],
      futurePlanIds: [],
      pendingDescription: "Manual edit",
      pendingPlanId: null,
      dirty: true,
      playing: false,
    });
  },
  undo() {
    const s = get();
    if (!s.project || !s.past.length || s.directorApplying) return;
    set({
      project: { ...s.project, timeline: s.past.at(-1)! },
      past: s.past.slice(0, -1),
      future: [s.project.timeline, ...s.future],
      pastPlanIds: s.pastPlanIds.slice(0, -1),
      futurePlanIds: [s.pastPlanIds.at(-1) ?? null, ...s.futurePlanIds],
      pendingPlanId: s.pastPlanIds.at(-1) ?? null,
      pendingDescription: s.pastPlanIds.at(-1)
        ? "Undo AI plan"
        : "Undo manual edit",
      dirty: true,
      playing: false,
    });
  },
  redo() {
    const s = get();
    if (!s.project || !s.future.length || s.directorApplying) return;
    set({
      project: { ...s.project, timeline: s.future[0] },
      past: [...s.past, s.project.timeline],
      future: s.future.slice(1),
      pastPlanIds: [
        ...s.past.map((_, i) => s.pastPlanIds[i] ?? null),
        s.futurePlanIds[0] ?? null,
      ],
      futurePlanIds: s.futurePlanIds.slice(1),
      pendingPlanId: s.futurePlanIds[0] ?? null,
      pendingDescription: s.futurePlanIds[0]
        ? "Redo AI plan"
        : "Redo manual edit",
      dirty: true,
      playing: false,
    });
  },
  add(asset) {
    if (asset.missing) {
      set({ error: "This source file is missing." });
      return;
    }
    const id = crypto.randomUUID();
    get().edit((t) => {
      if (asset.kind === "audio")
        t.audio.push({
          id,
          media_id: asset.id,
          start: 0,
          trim_in: 0,
          duration: asset.duration,
          volume: 1,
          fade_in: 0,
          fade_out: 0,
        });
      else
        t.scenes.push({
          id,
          media_id: asset.id,
          start: 0,
          duration: asset.kind === "image" ? 4 : Math.min(6, asset.duration),
          trim_in: 0,
          animation: "none",
          transform: { fit: "contain", zoom: 1 },
          transition: { type: "none", duration: 0.4 },
        });
    });
    set({ selected: id });
  },
}));

let saving: Promise<void> | null = null;
export function flushSave(): Promise<void> {
  if (saving) return saving;
  // A clean synchronous pass must not leave a resolved promise cached forever.
  if (!useEditor.getState().dirty) return Promise.resolve();
  saving = (async () => {
    try {
      while (useEditor.getState().dirty) {
        const project = useEditor.getState().project;
        if (!project) break;
        useEditor.setState({ saving: true, error: null });
        const saved = await api<Project>(`/projects/${project.id}/timeline`, {
          method: "PUT",
          body: JSON.stringify({
            revision: project.revision,
            timeline: project.timeline,
            description: useEditor.getState().pendingDescription,
            plan_id: useEditor.getState().pendingPlanId,
          }),
        });
        const current = useEditor.getState().project;
        if (current?.id !== project.id) break;
        const unchanged = current.timeline === project.timeline;
        useEditor.setState({
          project: {
            ...current,
            revision: saved.revision,
            timeline: unchanged ? saved.timeline : current.timeline,
          },
          dirty: !unchanged,
        });
      }
    } catch (e) {
      useEditor.setState({ error: (e as Error).message });
      throw e;
    } finally {
      useEditor.setState({ saving: false });
      saving = null;
    }
  })();
  return saving;
}

export async function openProject(id: string) {
  if (useEditor.getState().directorApplying)
    throw new Error("Wait for the AI plan to finish applying.");
  await flushSave();
  const [project, assets, jobs, history] = await Promise.all([
    api<Project>(`/projects/${id}`),
    api<Asset[]>(`/projects/${id}/assets`),
    api<Job[]>(`/projects/${id}/jobs`),
    api<{ number: number; timeline: Timeline; plan_id?: string | null }[]>(
      `/projects/${id}/history`,
    ),
  ]);
  useEditor.setState({
    project,
    assets,
    jobs,
    past: history
      .filter((r) => r.number < project.revision)
      .reverse()
      .map((r) => r.timeline),
    future: [],
    pastPlanIds: history
      .filter((r) => r.number <= project.revision)
      .reverse()
      .slice(1)
      .map((r) => r.plan_id ?? null),
    futurePlanIds: [],
    directorHighlights: [],
    generationFocusId: null,
    pendingDescription: "Manual edit",
    pendingPlanId: null,
    dirty: false,
    selected: null,
    playhead: 0,
    playing: false,
    error: null,
  });
  localStorage.setItem("evans:last-project", id);
}

export function acceptDirectorProject(updated: Project, planId: string | null) {
  const s = useEditor.getState();
  if (
    !s.project ||
    s.project.id !== updated.id ||
    s.dirty ||
    updated.revision !== s.project.revision + 1
  )
    throw new Error(
      "The editor changed during approval. Reopen the saved project to load the result.",
    );
  useEditor.setState({
    project: updated,
    past: [...s.past, s.project.timeline].slice(-100),
    pastPlanIds: [
      ...s.past.map((_, i) => s.pastPlanIds[i] ?? null),
      planId,
    ].slice(-100),
    future: [],
    futurePlanIds: [],
    dirty: false,
    playing: false,
    directorHighlights: [],
    pendingDescription: "Manual edit",
    pendingPlanId: null,
  });
}

export function splitScene() {
  const s = useEditor.getState();
  const scene = s.project?.timeline.scenes.find((c) => c.id === s.selected);
  if (!scene) return;
  const offset =
    s.playhead > scene.start && s.playhead < scene.start + scene.duration
      ? s.playhead - scene.start
      : scene.duration / 2;
  if (offset < 0.1 || scene.duration - offset < 0.1) {
    useEditor.setState({ error: "Each split must be at least 0.1 seconds." });
    return;
  }
  s.edit((t) => {
    const i = t.scenes.findIndex((c) => c.id === scene.id);
    const right: Scene = {
      ...structuredClone(scene),
      id: crypto.randomUUID(),
      duration: scene.duration - offset,
      trim_in:
        scene.trim_in +
        (s.assets.find((a) => a.id === scene.media_id)?.kind === "video"
          ? offset
          : 0),
    };
    t.scenes[i].duration = offset;
    t.scenes.splice(i + 1, 0, right);
  });
}

export function matchMusic() {
  const s = useEditor.getState();
  const t = s.project?.timeline;
  if (!t?.scenes.length || !t.audio.length) return;
  const length = Math.max(...t.audio.map((a) => a.start + a.duration));
  const per = length / t.scenes.length;
  if (per < 0.1 || length > 3600) {
    useEditor.setState({ error: "Music duration cannot fit these scenes." });
    return;
  }
  if (
    t.scenes.some((c) => {
      const a = s.assets.find((a) => a.id === c.media_id);
      return a?.kind === "video" && per + c.trim_in > a.duration;
    })
  ) {
    useEditor.setState({
      error:
        "A video clip is too short. Use photographs or adjust that clip first.",
    });
    return;
  }
  s.edit((next) => {
    next.scenes.forEach((c) => {
      c.duration = per;
    });
  });
}
