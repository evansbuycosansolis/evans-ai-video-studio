import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

test("Publish saves current edits and compiles scenes with music in one click", async ({
  page,
  request,
}) => {
  const p = await (
    await request.post("/api/projects", {
      data: { name: `Publish acceptance ${Date.now()}` },
    })
  ).json();
  const upload = async (file: string, mime: string) =>
    (
      await request.post(`/api/projects/${p.id}/assets`, {
        multipart: {
          file: {
            name: file,
            mimeType: mime,
            buffer: fs.readFileSync(
              path.resolve("../../data/test-fixtures", file),
            ),
          },
        },
      })
    ).json();
  const photos = [
    await upload("scene-1.jpg", "image/jpeg"),
    await upload("scene-2.jpg", "image/jpeg"),
  ];
  const music = await upload("test-soundtrack.wav", "audio/wav");
  const scenes = photos.map((a) => ({
    id: crypto.randomUUID(),
    media_id: a.id,
    start: 0,
    duration: 1,
    trim_in: 0,
    animation: "none",
    transform: { fit: "contain", zoom: 1 },
    transition: { type: "none", duration: 0.4 },
  }));
  const audio = [
    {
      id: crypto.randomUUID(),
      media_id: music.id,
      start: 0,
      trim_in: 0,
      duration: 3,
      volume: 0.7,
      fade_in: 0,
      fade_out: 0,
    },
  ];
  await request.put(`/api/projects/${p.id}/timeline`, {
    data: {
      revision: 0,
      timeline: { version: 1, aspect: "16:9", scenes, audio },
    },
  });
  await page.addInitScript(
    (id) => localStorage.setItem("evans:last-project", id),
    p.id,
  );
  await page.goto("/");
  await expect(page.getByTestId("scene-clip")).toHaveCount(2);
  await page.getByTestId("scene-clip").first().click();
  await page.getByLabel("Duration (s)", { exact: true }).fill("2");
  const enqueued = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith(`/projects/${p.id}/exports`),
  );
  await page.getByRole("button", { name: "Publish", exact: true }).click();
  const job = await (await enqueued).json();
  await expect(
    page.getByRole("dialog", { name: "Publish video", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: /Render saved timeline/ }),
  ).toHaveCount(0);
  const download = page.locator(`a[href="/api/jobs/${job.id}/file"]`);
  await expect(download).toBeVisible({ timeout: 60_000 });
  await expect(
    page.getByRole("heading", { name: "Your video is ready.", exact: true }),
  ).toBeVisible();
  const saved = await (await request.get(`/api/projects/${p.id}`)).json();
  expect(
    saved.timeline.scenes.map((s: { duration: number }) => s.duration),
  ).toEqual([2, 1]);
  expect(saved.timeline.audio).toEqual(audio);
  expect(
    await (await request.get(`/api/projects/${p.id}/jobs`)).json(),
  ).toHaveLength(1);
  const file = path.resolve("../../data/publish-acceptance.mp4");
  fs.writeFileSync(
    file,
    await (await request.get(`/api/jobs/${job.id}/file`)).body(),
  );
  execFileSync("ffmpeg", ["-v", "error", "-i", file, "-f", "null", "-"]);
  const probe = JSON.parse(
    execFileSync(
      "ffprobe",
      ["-v", "error", "-show_streams", "-of", "json", file],
      { encoding: "utf8" },
    ),
  );
  const v = probe.streams.find((s: any) => s.codec_type === "video");
  const a = probe.streams.find((s: any) => s.codec_type === "audio");
  expect(v.codec_name).toBe("h264");
  expect(a.codec_name).toBe("aac");
  expect(Number(v.duration)).toBeCloseTo(3, 1);
  expect(Math.abs(Number(v.duration) - Number(a.duration))).toBeLessThan(0.1);
  await page.screenshot({
    path: "../../data/publish-acceptance.png",
    fullPage: true,
  });
});
