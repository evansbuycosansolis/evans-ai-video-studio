import { expect, test } from "@playwright/test";
import path from "node:path";
import fs from "node:fs";
import { execFileSync } from "node:child_process";

test("AI Motion is unavailable without worker configuration", async ({
  page,
}) => {
  await page.route("**/api/generation/status", (route) =>
    route.fulfill({
      json: {
        configured: false,
        provider: "none",
        message: "Configure an authenticated ComfyUI worker.",
        models: [{ id: "wan2.2-ti2v-5b", name: "Wan2.2 TI2V-5B" }],
        per_job_budget_usd: 1,
        session_budget_usd: 2,
        reserved_usd: 0,
        available_usd: 2,
      },
    }),
  );
  await page.goto("/");
  if (await page.getByRole("dialog").isVisible())
    await page
      .getByRole("button", { name: "Close projects", exact: true })
      .click();
  await page.getByRole("tab", { name: "AI Motion", exact: true }).click();
  await expect(
    page.locator(".generation-panel .director-notice"),
  ).toContainText("Configure");
  await expect(
    page.getByRole("button", { name: "Test worker", exact: true }),
  ).toBeDisabled();
});

test("isolated mock generation approval → preview → accept → insert/undo → reopen/export", async ({
  page,
  request,
}) => {
  test.skip(
    process.env.EVANS_TEST_GENERATION_MOCK !== "1",
    "Requires the explicit isolated mock server. Not real GPU validation.",
  );
  test.setTimeout(120_000);
  const p = await (
    await request.post("/api/projects", {
      data: { name: `Generation browser fixture ${Date.now()}` },
    })
  ).json();
  const photo = path.resolve("../../data/test-fixtures/scene-1.jpg");
  const asset = await (
    await request.post(`/api/projects/${p.id}/assets`, {
      multipart: {
        file: {
          name: "source.jpg",
          mimeType: "image/jpeg",
          buffer: fs.readFileSync(photo),
        },
      },
    })
  ).json();
  const soundtrack = await (
    await request.post(`/api/projects/${p.id}/assets`, {
      multipart: {
        file: {
          name: "original-music.wav",
          mimeType: "audio/wav",
          buffer: fs.readFileSync(
            path.resolve("../../data/test-fixtures/test-soundtrack.wav"),
          ),
        },
      },
    })
  ).json();
  const audio = [
    {
      id: crypto.randomUUID(),
      media_id: soundtrack.id,
      start: 0,
      trim_in: 0,
      duration: 3,
      volume: 0.8,
      fade_in: 0,
      fade_out: 0,
    },
  ];
  const scene = {
    id: crypto.randomUUID(),
    media_id: asset.id,
    start: 0,
    duration: 1,
    trim_in: 0,
    animation: "none",
    transform: { fit: "contain", zoom: 1 },
    transition: { type: "none", duration: 0.4 },
  };
  await request.put(`/api/projects/${p.id}/timeline`, {
    data: {
      revision: 0,
      timeline: { version: 1, aspect: "16:9", scenes: [scene], audio },
    },
  });
  await page.addInitScript(
    (id) => localStorage.setItem("evans:last-project", id),
    p.id,
  );
  await page.goto("/");
  await expect(page.getByTestId("scene-clip")).toHaveCount(1);
  await page.getByTestId("scene-clip").first().click();
  await page.getByRole("tab", { name: "AI Motion", exact: true }).click();
  await page
    .getByRole("textbox", { name: "Motion prompt", exact: true })
    .fill("Synthetic browser test: moving pattern; not AI generated.");
  await page
    .getByLabel("Generation duration", { exact: true })
    .selectOption("49");
  await page
    .getByLabel("Generation resolution", { exact: true })
    .selectOption("640x352");
  await page
    .getByRole("button", { name: "Review generation proposal", exact: true })
    .click();
  const job = page.getByTestId("generation-job");
  await expect(job).toContainText("awaiting approval");
  await expect(job).toContainText("640x352");
  const submit = page.getByRole("button", {
    name: "Approve and generate",
    exact: true,
  });
  await expect(submit).toBeDisabled();
  await page
    .getByRole("checkbox", { name: "Approve generation cost", exact: true })
    .check();
  await page
    .getByRole("checkbox", { name: "Approve photograph upload", exact: true })
    .check();
  await expect(submit).toBeEnabled();
  await submit.click();
  await expect(page.getByTestId("generation-preview")).toBeVisible({
    timeout: 40_000,
  });
  await expect(job).toContainText("TEST-ONLY");
  await expect(
    page.getByRole("button", { name: "Insert into timeline", exact: true }),
  ).toBeDisabled();
  await page
    .getByRole("checkbox", {
      name: "Confirm generated object motion",
      exact: true,
    })
    .check();
  await page
    .getByRole("button", { name: "Accept result", exact: true })
    .click();
  await expect(job).toContainText("accepted");
  await page
    .getByRole("button", { name: "Insert into timeline", exact: true })
    .click();
  await expect(page.getByTestId("scene-clip")).toHaveCount(2);
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(page.getByTestId("scene-clip")).toHaveCount(1);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect(page.getByTestId("scene-clip")).toHaveCount(2);
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  await expect(page.locator(".save-state")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.getByTestId("scene-clip")).toHaveCount(2);
  await page.getByRole("tab", { name: "AI Motion", exact: true }).click();
  await page
    .getByRole("button", { name: "Regenerate as new proposal", exact: true })
    .count();
  // Generated asset remains in the library and stored history after undo/reopen.
  const jobs = await (
    await request.get(`/api/projects/${p.id}/generations`)
  ).json();
  expect(jobs[0].decision).toBe("accepted");
  const reopened = await (await request.get(`/api/projects/${p.id}`)).json();
  expect(reopened.timeline.audio).toEqual(audio);
  await page.screenshot({
    path: "../../data/phase3-mock-editor.png",
    fullPage: true,
  });
  const enqueued = page.waitForResponse(
    (r) => r.request().method() === "POST" && r.url().endsWith("/exports"),
  );
  await page.getByRole("button", { name: "Export video", exact: true }).click();
  await page.getByRole("button", { name: /Render saved timeline/ }).click();
  const render = await (await enqueued).json();
  const download = page.locator(`a[href="/api/jobs/${render.id}/file"]`);
  await expect(download).toBeVisible({ timeout: 60_000 });
  const bytes = await (
    await request.get((await download.getAttribute("href"))!)
  ).body();
  const file = path.resolve("../../data/phase3-mock-export.mp4");
  fs.writeFileSync(file, bytes);
  execFileSync("ffmpeg", ["-v", "error", "-i", file, "-f", "null", "-"]);
  const report = JSON.parse(
    execFileSync(
      "ffprobe",
      ["-v", "error", "-show_streams", "-of", "json", file],
      { encoding: "utf8" },
    ),
  );
  expect(report.streams.some((s: any) => s.codec_name === "h264")).toBeTruthy();
  const video = report.streams.find((s: any) => s.codec_type === "video");
  const music = report.streams.find((s: any) => s.codec_type === "audio");
  expect(music.codec_name).toBe("aac");
  expect(
    Math.abs(Number(video.duration) - Number(music.duration)),
  ).toBeLessThan(0.1);
});
