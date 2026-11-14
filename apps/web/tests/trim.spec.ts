import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";
import { trimTimeline } from "../lib/trim";
import type { Asset, Timeline } from "../lib/types";

const assets = [
  { id: "v", kind: "video", duration: 10 },
  { id: "p", kind: "image", duration: 0 },
  { id: "a", kind: "audio", duration: 20 },
] as Asset[];
const scene = (
  id: string,
  media_id: string,
  duration: number,
  trim_in = 0,
) => ({
  id,
  media_id,
  start: 0,
  duration,
  trim_in,
  animation: "none" as const,
  transform: { fit: "contain" as const, zoom: 1 },
  transition: { type: "none" as const, duration: 0.4 },
});
const timeline: Timeline = {
  version: 1,
  aspect: "16:9",
  scenes: [scene("video", "v", 4, 2), scene("photo", "p", 3)],
  audio: [
    {
      id: "music",
      media_id: "a",
      start: 5,
      trim_in: 3,
      duration: 8,
      volume: 0.7,
      fade_in: 2,
      fade_out: 2,
    },
  ],
};

test("trim video source bounds and ripple retain scene order and source identity", () => {
  const head = trimTimeline(timeline, assets, "video", "start", 2);
  expect(
    head.scenes.map((c) => [c.id, c.trim_in, c.duration, c.start]),
  ).toEqual([
    ["video", 4, 2, 0],
    ["photo", 0, 3, 2],
  ]);
  const tail = trimTimeline(head, assets, "video", "end", 100);
  expect(tail.scenes[0].trim_in + tail.scenes[0].duration).toBe(10);
  expect(tail.scenes[1].start).toBe(6);
  expect(timeline.scenes[0].duration).toBe(4);
  expect(head.audio).toEqual(timeline.audio);
});

test("music head trimming preserves right edge and clamps source/start/fades", () => {
  const trimmed = trimTimeline(timeline, assets, "music", "start", 2);
  expect(trimmed.audio[0]).toMatchObject({
    start: 7,
    trim_in: 5,
    duration: 6,
    volume: 0.7,
  });
  expect(trimmed.audio[0].start + trimmed.audio[0].duration).toBe(13);
  const extended = trimTimeline(timeline, assets, "music", "start", -100);
  expect(extended.audio[0]).toMatchObject({
    start: 2,
    trim_in: 0,
    duration: 11,
  });
  const shortest = trimTimeline(timeline, assets, "music", "end", -100)
    .audio[0];
  expect(shortest.duration).toBe(0.1);
  expect(shortest.fade_in).toBe(0.1);
  expect(shortest.fade_out).toBe(0.1);
  expect(
    trimTimeline(timeline, assets, "music", "start", 100).audio[0].duration,
  ).toBe(0.1);
  expect(
    trimTimeline(timeline, assets, "music", "end", 100).audio[0].duration,
  ).toBe(17);
});

test("photo extension respects the one-hour timeline limit without a source-duration cap", () => {
  const long = trimTimeline(timeline, assets, "photo", "end", 10000);
  expect(long.scenes.reduce((n, c) => n + c.duration, 0)).toBe(3600);
  expect(long.scenes[1].media_id).toBe("p");
  expect(trimTimeline(timeline, assets, "photo", "end", 0)).toBe(timeline);
});

test("drag trim handles produce one undo step, respect video limits and persist", async ({
  page,
  request,
}) => {
  const p = await (
    await request.post("/api/projects", {
      data: { name: `Trim acceptance ${Date.now()}` },
    })
  ).json();
  const fixture = path.resolve("../../data/test-fixtures/trim-video.mp4");
  execFileSync("ffmpeg", [
    "-v",
    "error",
    "-f",
    "lavfi",
    "-i",
    "testsrc2=s=160x96:r=24",
    "-t",
    "4",
    "-c:v",
    "libx264",
    "-preset",
    "veryfast",
    "-threads",
    "2",
    "-pix_fmt",
    "yuv420p",
    "-y",
    fixture,
  ]);
  const upload = async (file: string, mime: string) =>
    (
      await request.post(`/api/projects/${p.id}/assets`, {
        multipart: {
          file: {
            name: path.basename(file),
            mimeType: mime,
            buffer: fs.readFileSync(file),
          },
        },
      })
    ).json();
  const video = await upload(fixture, "video/mp4");
  const photo = await upload(
    path.resolve("../../data/test-fixtures/scene-1.jpg"),
    "image/jpeg",
  );
  const music = await upload(
    path.resolve("../../data/test-fixtures/test-soundtrack.wav"),
    "audio/wav",
  );
  const audio = [
    {
      id: "music",
      media_id: music.id,
      start: 1,
      trim_in: 2,
      duration: 3,
      volume: 0.7,
      fade_in: 0,
      fade_out: 0,
    },
  ];
  await request.put(`/api/projects/${p.id}/timeline`, {
    data: {
      revision: 0,
      timeline: {
        version: 1,
        aspect: "16:9",
        scenes: [scene("video", video.id, 2, 1), scene("photo", photo.id, 2)],
        audio,
      },
    },
  });
  await page.addInitScript(
    (id) => localStorage.setItem("evans:last-project", id),
    p.id,
  );
  await page.goto("/");
  await expect(page.getByTestId("scene-clip")).toHaveCount(2);
  const saved = async () =>
    (await (await request.get(`/api/projects/${p.id}`)).json()).timeline;
  const save = async () => {
    await page
      .getByRole("button", { name: "Save project", exact: true })
      .click();
    await expect(page.locator(".save-state")).toHaveText("Saved locally");
  };
  const drag = async (
    clip: ReturnType<typeof page.getByTestId>,
    edge: "start" | "end",
    pixels: number,
  ) => {
    const handle = clip.getByTestId(`trim-${edge}`);
    await handle.scrollIntoViewIfNeeded();
    const box = (await handle.boundingBox())!;
    await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
    await page.mouse.down();
    await page.mouse.move(
      box.x + box.width / 2 + pixels,
      box.y + box.height / 2,
      { steps: 8 },
    );
    await page.mouse.up();
  };
  const audioClip = page.getByTestId("audio-clip");
  await drag(audioClip, "end", 32);
  await save();
  expect((await saved()).audio[0].duration).toBe(4);
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await save();
  expect((await saved()).audio[0].duration).toBe(3);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await drag(audioClip, "start", 32);
  await save();
  expect((await saved()).audio[0]).toMatchObject({
    start: 2,
    trim_in: 3,
    duration: 3,
    volume: 0.7,
  });
  await drag(page.getByTestId("scene-clip").first(), "start", 32);
  await save();
  expect((await saved()).scenes[0]).toMatchObject({ trim_in: 2, duration: 1 });
  expect((await saved()).scenes[1].start).toBe(1);
  await drag(page.getByTestId("scene-clip").first(), "end", 320);
  await save();
  expect((await saved()).scenes[0]).toMatchObject({ trim_in: 2, duration: 2 });
  await page.reload();
  await expect(page.getByTestId("audio-clip")).toBeVisible();
  expect((await saved()).audio[0]).toMatchObject({
    start: 2,
    trim_in: 3,
    duration: 3,
  });
  const photoHandle = page
    .getByTestId("scene-clip")
    .nth(1)
    .getByTestId("trim-end");
  await photoHandle.focus();
  await photoHandle.press("Shift+ArrowRight");
  await save();
  expect((await saved()).scenes[1].duration).toBe(3);
  const box = (await photoHandle.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 32, box.y + box.height / 2, {
    steps: 4,
  });
  await page.keyboard.press("Escape");
  await page.mouse.up();
  await save();
  expect((await saved()).scenes[1].duration).toBe(3);
  await page.screenshot({
    path: "../../data/trim-handles-acceptance.png",
    fullPage: true,
  });
});
