import { expect, test } from "@playwright/test";
import {
  acceptDirectorProject,
  flushSave,
  splitScene,
  useEditor,
} from "../lib/store";
import type { Asset, Project } from "../lib/types";

const project: Project = {
  id: "test",
  name: "Test",
  revision: 0,
  created_at: "",
  updated_at: "",
  timeline: { version: 1, aspect: "16:9", scenes: [], audio: [] },
};
const asset: Asset = {
  id: "image",
  project_id: "test",
  name: "Test image",
  kind: "image",
  duration: 0,
  width: 640,
  height: 360,
  size: 100,
  waveform: [],
  missing: false,
  url: "",
  thumbnail_url: null,
};
const reset = () =>
  useEditor.setState({
    project: structuredClone(project),
    assets: [asset],
    past: [],
    future: [],
    pastPlanIds: [],
    futurePlanIds: [],
    directorApplying: false,
    pendingDescription: "Manual edit",
    pendingPlanId: null,
    dirty: false,
    saving: false,
    selected: null,
    playhead: 0,
    playing: false,
    error: null,
  });

test("timeline split and undo/redo preserve duration and source references", () => {
  reset();
  useEditor.getState().add(asset);
  const id = useEditor.getState().project!.timeline.scenes[0].id;
  useEditor.setState({ selected: id, playhead: 1.5 });
  splitScene();
  expect(
    useEditor
      .getState()
      .project!.timeline.scenes.map((s) => [s.duration, s.start, s.media_id]),
  ).toEqual([
    [1.5, 0, "image"],
    [2.5, 1.5, "image"],
  ]);
  useEditor.getState().undo();
  expect(useEditor.getState().project!.timeline.scenes).toHaveLength(1);
  useEditor.getState().redo();
  expect(useEditor.getState().project!.timeline.scenes).toHaveLength(2);
});

test("an AI batch is one undo transaction and preserves earlier manual history", () => {
  reset();
  useEditor.getState().add(asset);
  const manual = structuredClone(useEditor.getState().project!);
  useEditor.setState({ dirty: false });
  const approved = structuredClone(manual);
  approved.revision++;
  approved.timeline.scenes[0].duration = 10;
  approved.timeline.scenes[0].animation = "zoom_in";
  acceptDirectorProject(approved, "plan-1");
  expect(useEditor.getState().past).toHaveLength(2);
  expect(useEditor.getState().pastPlanIds.at(-1)).toBe("plan-1");
  useEditor.getState().undo();
  expect(useEditor.getState().project!.timeline).toEqual(manual.timeline);
  useEditor.getState().redo();
  expect(useEditor.getState().project!.timeline).toEqual(approved.timeline);
  useEditor.getState().undo();
  useEditor.getState().undo();
  expect(useEditor.getState().project!.timeline.scenes).toHaveLength(0);
});

test("clean saves do not block autosave; edits during a save are serialized", async () => {
  reset();
  await flushSave();
  const original = globalThis.fetch;
  let calls = 0;
  let release!: () => void;
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  globalThis.fetch = async (_url, init) => {
    calls++;
    const body = JSON.parse(init!.body as string);
    if (calls === 1) await gate;
    return new Response(
      JSON.stringify({
        ...project,
        revision: body.revision + 1,
        timeline: body.timeline,
      }),
      { status: 200, headers: { "Content-Type": "application/json" } },
    );
  };
  try {
    useEditor.getState().add(asset);
    const save = flushSave();
    useEditor.getState().edit((t) => {
      t.scenes[0].duration = 2;
    });
    release();
    await save;
    expect(calls).toBe(2);
    expect(useEditor.getState().project!.revision).toBe(2);
    expect(useEditor.getState().project!.timeline.scenes[0].duration).toBe(2);
    expect(useEditor.getState().dirty).toBe(false);
  } finally {
    globalThis.fetch = original;
  }
});
