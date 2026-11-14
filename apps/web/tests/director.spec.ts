import {
  test,
  expect,
  type Page,
  type APIRequestContext,
} from "@playwright/test";
import fs from "node:fs";
import path from "node:path";
import { execFileSync } from "node:child_process";

const root = path.resolve("../..");

async function saved(request: APIRequestContext, id: string) {
  return (await request.get(`/api/projects/${id}`)).json();
}

async function renderAndCheck(
  page: Page,
  request: APIRequestContext,
  seconds: number,
  filename: string,
) {
  await page.getByRole("button", { name: "Export video", exact: true }).click();
  const queuedResponse=page.waitForResponse(r=>r.request().method()==='POST'&&r.url().endsWith('/exports'));
  await page.getByRole("button", { name: /Render saved timeline/ }).click();
  const queued=await queuedResponse;
  expect(queued.ok(),await queued.text()).toBeTruthy();
  const job=await queued.json();
  const download = page.locator(`a[href="/api/jobs/${job.id}/file"]`);
  await expect(download).toBeVisible({ timeout: 120_000 });
  const response = await request.get((await download.getAttribute("href"))!);
  expect(response.ok()).toBeTruthy();
  const output = path.join(root, "data", filename);
  fs.writeFileSync(output, await response.body());
  const metadata = JSON.parse(
    execFileSync(
      "ffprobe",
      ["-v", "error", "-show_streams", "-of", "json", output],
      { encoding: "utf8" },
    ),
  );
  const video = metadata.streams.find(
    (s: { codec_type: string }) => s.codec_type === "video",
  );
  const audio = metadata.streams.find(
    (s: { codec_type: string }) => s.codec_type === "audio",
  );
  expect(video.codec_name).toBe("h264");
  expect(audio.codec_name).toBe("aac");
  expect(Number(video.duration)).toBeCloseTo(seconds, 1);
  expect(
    Math.abs(Number(video.duration) - Number(audio.duration)),
  ).toBeLessThan(0.08);
  execFileSync("ffmpeg", ["-v", "error", "-i", output, "-f", "null", "-"]);
  await page.getByRole("button", { name: "Close export", exact: true }).click();
  return output;
}

test("real local Director approval → undo/redo → reopen → single and batch MP4", async ({
  page,
  request,
}) => {
  test.skip(
    process.env.EVANS_TEST_REAL_LLM !== "1",
    "Real LLM acceptance is explicit and local-only.",
  );
  test.setTimeout(600_000);
  const status = await (await request.get("/api/director/status")).json();
  expect(status.configured).toBeTruthy();
  expect(status.provider).toBe("ollama");
  expect(status.remote).toBeFalsy();
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const response = await request.post("/api/projects", {
    data: { name: `Phase 2 acceptance ${Date.now()}` },
  });
  const project = await response.json();
  const images: any[] = [];
  for (let i = 1; i <= 5; i++) {
    const asset = await request.post(`/api/projects/${project.id}/assets`, {
      multipart: {
        file: {
          name: `scene-${i}.jpg`,
          mimeType: "image/jpeg",
          buffer: fs.readFileSync(
            path.join(root, "data/test-fixtures", `scene-${i}.jpg`),
          ),
        },
      },
    });
    expect(asset.ok()).toBeTruthy();
    images.push(await asset.json());
  }
  const music = await (
    await request.post(`/api/projects/${project.id}/assets`, {
      multipart: {
        file: {
          name: "test-soundtrack.wav",
          mimeType: "audio/wav",
          buffer: fs.readFileSync(
            path.join(root, "data/test-fixtures/test-soundtrack.wav"),
          ),
        },
      },
    })
  ).json();
  const timeline = {
    version: 1,
    aspect: "16:9",
    scenes: images.map((a) => ({
      id: crypto.randomUUID(),
      media_id: a.id,
      start: 0,
      duration: 2,
      trim_in: 0,
      animation: "none",
      transform: { fit: "contain", zoom: 1 },
      transition: { type: "none", duration: 0.4 },
    })),
    audio: [
      {
        id: crypto.randomUUID(),
        media_id: music.id,
        start: 0,
        trim_in: 0,
        duration: 10,
        volume: 1,
        fade_in: 0,
        fade_out: 0,
      },
    ],
  };
  expect(
    (
      await request.put(`/api/projects/${project.id}/timeline`, {
        data: { revision: 0, timeline },
      })
    ).ok(),
  ).toBeTruthy();
  await page.addInitScript(
    (id) => localStorage.setItem("evans:last-project", id),
    project.id,
  );
  await page.goto("/");
  await expect(page.getByTestId("scene-clip")).toHaveCount(5);
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await page
    .getByRole("textbox", { name: "AI Director instruction" })
    .fill("Make scene 3 last 10 seconds.");
  const firstResponse = page.waitForResponse(
    (r) => r.url().endsWith("/director/messages"),
    { timeout: 240_000 },
  );
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const firstReply = await firstResponse;
  expect(firstReply.ok(), await firstReply.text()).toBeTruthy();
  const pending = page.getByTestId("director-plan").filter({
    has: page.getByRole("button", { name: "Apply plan", exact: true }),
  });
  await expect(pending).toBeVisible({ timeout: 240_000 });
  await expect(pending).toContainText("10 seconds");
  expect((await saved(request, project.id)).timeline.scenes[2].duration).toBe(
    2,
  );
  await pending
    .getByRole("button", { name: "Apply plan", exact: true })
    .click();
  await expect
    .poll(
      async () =>
        (await saved(request, project.id)).timeline.scenes[2].duration,
    )
    .toBe(10);
  await page
    .getByRole("button", { name: "Undo AI change", exact: true })
    .click();
  await expect
    .poll(
      async () =>
        (await saved(request, project.id)).timeline.scenes[2].duration,
    )
    .toBe(2);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await saved(request, project.id)).timeline.scenes[2].duration,
    )
    .toBe(10);
  await page.reload();
  await expect(page.getByTestId("scene-clip").nth(2)).toContainText("10.0s");
  const single = await renderAndCheck(page, request, 18, "phase2-single.mp4");
  const frame = (t: number) =>
    execFileSync("ffmpeg", [
      "-v",
      "error",
      "-ss",
      String(t),
      "-i",
      single,
      "-frames:v",
      "1",
      "-vf",
      "scale=16:9",
      "-f",
      "rawvideo",
      "-pix_fmt",
      "rgb24",
      "pipe:1",
    ]);
  const a = frame(4.5),
    b = frame(13.5),
    c = frame(14.5);
  const difference = (x: Buffer, y: Buffer) =>
    x.reduce((sum, v, i) => sum + Math.abs(v - y[i]), 0) / x.length;
  expect(difference(a, b)).toBeLessThan(3);
  expect(difference(a, c)).toBeGreaterThan(5);
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await page
    .getByRole("textbox", { name: "AI Director instruction" })
    .fill("Make all scenes five seconds long and apply gentle zoom effects.");
  const batchResponse = page.waitForResponse(
    (r) => r.url().endsWith("/director/messages"),
    { timeout: 240_000 },
  );
  await page.getByRole("button", { name: "Send", exact: true }).click();
  const batchReply = await batchResponse;
  expect(batchReply.ok(), await batchReply.text()).toBeTruthy();
  const batchResult = await batchReply.json();
  if (batchResult.kind === "clarification") {
    // Clarifications are real model responses, never silently converted into
    // fabricated plans. Supply the user's explicit effect choice as a new turn.
    expect(batchResult.plan).toBeNull();
    expect((await saved(request, project.id)).timeline.scenes[2].duration).toBe(
      10,
    );
    await page
      .getByRole("textbox", { name: "AI Director instruction" })
      .fill(
        "Use slow zoom in on every photograph and set every scene duration to 5 seconds.",
      );
    const clarifiedResponse = page.waitForResponse(
      (r) => r.url().endsWith("/director/messages"),
      { timeout: 240_000 },
    );
    await page.getByRole("button", { name: "Send", exact: true }).click();
    const clarified = await clarifiedResponse;
    expect(clarified.ok(), await clarified.text()).toBeTruthy();
    expect((await clarified.json()).kind).toBe("plan");
  } else expect(batchResult.kind).toBe("plan");
  await expect(pending).toBeVisible({ timeout: 240_000 });
  await pending
    .getByRole("button", { name: "Apply plan", exact: true })
    .click();
  await expect
    .poll(async () => {
      const p = await saved(request, project.id);
      return p.timeline.scenes.every(
        (s: any) => s.duration === 5 && s.animation === "zoom_in",
      );
    })
    .toBeTruthy();
  await page
    .getByRole("button", { name: "Undo AI change", exact: true })
    .click();
  await expect
    .poll(
      async () =>
        (await saved(request, project.id)).timeline.scenes[2].duration,
    )
    .toBe(10);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await expect
    .poll(
      async () =>
        (await saved(request, project.id)).timeline.scenes[2].duration,
    )
    .toBe(5);
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  await page.reload();
  await expect(page.getByTestId("scene-clip").nth(2)).toContainText("5.0s");
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await expect(page.getByTestId("director-plan")).toHaveCount(2);
  await page.screenshot({
    path: path.join(root, "data/phase2-director.png"),
    fullPage: true,
  });
  await renderAndCheck(page, request, 25, "phase2-batch.mp4");
  fs.writeFileSync(
    path.join(root, "data/phase2-report.json"),
    JSON.stringify(
      {
        project_id: project.id,
        provider: status.provider,
        model: status.model,
        real_llm: true,
        single_duration: 18,
        batch_duration: 25,
        commands: [
          "Make scene 3 last 10 seconds.",
          "Make all scenes five seconds long and apply gentle zoom effects.",
        ],
        browser_errors: errors,
        batch_clarification: batchResult.kind === "clarification",
      },
      null,
      2,
    ),
  );
  expect(errors).toEqual([]);
});

test("unconfigured Director is explicit and manual editing remains available", async ({
  page,
}) => {
  await page.route("**/api/director/status", (route) =>
    route.fulfill({
      json: {
        configured: false,
        provider: "none",
        model: "",
        remote: false,
        remote_enabled: false,
        message:
          "Conversational AI is unavailable. Configure a local Ollama model.",
      },
    }),
  );
  await page.goto("/");
  if (await page.getByRole("dialog").isVisible())
    await page
      .getByRole("button", { name: "Close projects", exact: true })
      .click();
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await expect(
    page.getByRole("textbox", { name: "AI Director instruction" }),
  ).toBeDisabled();
  await expect(page.locator(".director-notice")).toContainText("unavailable");
  await page.getByRole("tab", { name: "Scene settings", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Import your media" }),
  ).toBeEnabled();
});
