import { expect, test } from "@playwright/test";
import path from "node:path";

test("five images + music → edits → saved project → playable MP4", async ({
  page,
  request,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const name = `Browser acceptance ${Date.now()}`;
  await page.goto("/");
  if (!(await page.getByRole("dialog").isVisible()))
    await page
      .getByRole("button", { name: /Choose a project|Acceptance|story/i })
      .first()
      .click();
  await page.getByRole("textbox", { name: "New project name" }).fill(name);
  await page
    .getByRole("button", { name: "Create project", exact: true })
    .click();
  await expect(page.getByRole("dialog")).not.toBeVisible();
  const project = (await (await request.get("/api/projects")).json()).find(
    (p: { name: string }) => p.name === name,
  );
  const fixtures = path.resolve("../../data/test-fixtures");
  try {
    await page
      .locator("input[type=file]")
      .setInputFiles([
        ...Array.from({ length: 5 }, (_, i) =>
          path.join(fixtures, `scene-${i + 1}.jpg`),
        ),
        path.join(fixtures, "test-soundtrack.wav"),
      ]);
    await expect(
      page.getByRole("button", { name: "Import your media" }),
    ).toBeEnabled({ timeout: 60_000 });
    for (let i = 1; i <= 5; i++)
      await page
        .getByRole("button", { name: `Add scene-${i}.jpg to timeline` })
        .click();
    await page
      .getByRole("button", { name: "Add test-soundtrack.wav to timeline" })
      .click();
    await expect(page.getByTestId("scene-clip")).toHaveCount(5);
    await page.getByRole("button", { name: "Match scenes to music" }).click();
    await page.getByTestId("scene-clip").first().click();
    await page.getByLabel("Smart Motion").selectOption("zoom_in");
    await page
      .getByRole("combobox", { name: "Transition", exact: true })
      .selectOption("fade");
    await page.getByRole("button", { name: "Duplicate", exact: true }).click();
    await expect(page.getByTestId("scene-clip")).toHaveCount(6);
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await expect(page.getByTestId("scene-clip")).toHaveCount(5);
    await page.getByRole("button", { name: "Redo", exact: true }).click();
    await expect(page.getByTestId("scene-clip")).toHaveCount(6);
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await page.getByRole("button", { name: "Split", exact: true }).click();
    await expect(page.getByTestId("scene-clip")).toHaveCount(6);
    await page.getByRole("button", { name: "Undo", exact: true }).click();
    await page
      .getByTestId("scene-clip")
      .last()
      .dragTo(page.getByTestId("scene-clip").first());
    await expect(page.getByTestId("scene-clip").first()).toContainText(
      "scene-5.jpg",
    );
    await expect
      .poll(async () => {
        const saved = await (
          await request.get(`/api/projects/${project.id}`)
        ).json();
        return saved.timeline.scenes[0]?.media_id;
      })
      .toBe(
        (
          await (await request.get(`/api/projects/${project.id}/assets`)).json()
        ).find((a: { name: string }) => a.name === "scene-5.jpg").id,
      );
    await page
      .getByRole("button", { name: "Save project", exact: true })
      .click();
    await expect(page.locator(".save-state")).toHaveText("Saved locally");
    await page.getByRole("button", { name: "Play", exact: true }).click();
    await expect(
      page.getByRole("button", { name: "Pause", exact: true }),
    ).toBeVisible();
    await expect(page.locator(".timecode")).not.toContainText("00:00.0 /");
    await page.getByRole("button", { name: "Pause", exact: true }).click();
    await page.reload();
    await expect(page.getByTestId("scene-clip")).toHaveCount(5);
    await expect(page.getByTestId("scene-clip").first()).toContainText(
      "scene-5.jpg",
    );
    await page.screenshot({
      path: "../../data/acceptance-editor.png",
      fullPage: true,
    });
    await page
      .getByRole("button", { name: "Export video", exact: true })
      .click();
    await page.getByRole("button", { name: /Render saved timeline/ }).click();
    const download = page.getByRole("link", { name: "Download MP4" }).first();
    await expect(download).toBeVisible({ timeout: 100_000 });
    const rendered = page.locator(".render-job video").first();
    await expect
      .poll(() => rendered.evaluate((v: HTMLVideoElement) => v.readyState))
      .toBeGreaterThanOrEqual(1);
    const media = await rendered.evaluate((v: HTMLVideoElement) => ({
      duration: v.duration,
      width: v.videoWidth,
      height: v.videoHeight,
    }));
    expect(media.width).toBe(1280);
    expect(media.height).toBe(720);
    expect(media.duration).toBeCloseTo(10, 0);
    await rendered.evaluate((v: HTMLVideoElement) => {
      v.muted = true;
      return v.play();
    });
    await expect
      .poll(() => rendered.evaluate((v: HTMLVideoElement) => v.currentTime))
      .toBeGreaterThan(0.1);
    await rendered.evaluate((v: HTMLVideoElement) => v.pause());
    await page.screenshot({
      path: "../../data/acceptance-export.png",
      fullPage: true,
    });
    expect(errors).toEqual([]);
    // Preserve this small acceptance project and its playable export for review.
  } catch (e) {
    throw e;
  }
});

test("responsive editor has no document overflow", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.locator(".brand")).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBeTruthy();
});
