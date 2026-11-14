import { expect, test } from "@playwright/test";
import fs from "node:fs";
import path from "node:path";

test("OpenAI missing credentials is explicit; switching preserves local editing", async ({
  page,
}) => {
  await page.route("**/api/director/status**", (route) =>
    route.fulfill({
      json: {
        configured: false,
        provider:
          new URL(route.request().url()).searchParams.get("provider") || "none",
        model: "",
        remote: false,
        remote_enabled: false,
        message:
          "OpenAI is unavailable. Set OPENAI_API_KEY on the FastAPI backend.",
      },
    }),
  );
  await page.goto("/");
  if (await page.getByRole("dialog").isVisible())
    await page
      .getByRole("button", { name: "Close projects", exact: true })
      .click();
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await page.getByLabel("AI Provider", { exact: true }).selectOption("openai");
  await expect(page.locator(".director-notice")).toContainText(
    "OPENAI_API_KEY",
  );
  await expect(
    page.getByRole("button", { name: "Test connection", exact: true }),
  ).toBeDisabled();
  await expect(
    page.getByRole("textbox", { name: "AI Director instruction", exact: true }),
  ).toBeDisabled();
  await page.getByRole("tab", { name: "Scene settings", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Import your media" }),
  ).toBeEnabled();
});

test("isolated OpenAI SDK provider → consent → plan/reject/apply → undo/redo and reopen", async ({
  page,
  request,
}) => {
  test.skip(
    process.env.EVANS_TEST_OPENAI_MOCK !== "1",
    "Requires isolated test_openai_server.py; no billable API test.",
  );
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const p = await (
    await request.post("/api/projects", {
      data: { name: `SDK provider acceptance ${Date.now()}` },
    })
  ).json();
  const asset = await (
    await request.post(`/api/projects/${p.id}/assets`, {
      multipart: {
        file: {
          name: "photo.jpg",
          mimeType: "image/jpeg",
          buffer: fs.readFileSync(
            path.resolve("../../data/test-fixtures/scene-1.jpg"),
          ),
        },
      },
    })
  ).json();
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
      timeline: { version: 1, aspect: "16:9", scenes: [scene], audio: [] },
    },
  });
  await page.addInitScript(
    (id) => localStorage.setItem("evans:last-project", id),
    p.id,
  );
  await page.goto("/");
  await expect(page.getByTestId("scene-clip")).toHaveCount(1);
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  const provider = page.getByLabel("AI Provider", { exact: true });
  await provider.selectOption("openai");
  await expect(page.getByTestId("director-usage")).toContainText("USD $0.050");
  await page
    .getByRole("button", { name: "Test connection", exact: true })
    .click();
  await expect(page.locator(".director-panel")).toContainText(
    "No text generation requested",
  );
  const instruction = page.getByRole("textbox", {
    name: "AI Director instruction",
    exact: true,
  });
  const send = page.getByRole("button", { name: "Send", exact: true });
  const consent = page.locator(".director-compose input[type=checkbox]");
  await instruction.fill("Make scene 1 last two seconds.");
  await expect(send).toBeDisabled();
  await consent.check();
  await provider.selectOption("ollama");
  await expect(page.locator(".director-provider")).toContainText("ollama");
  await provider.selectOption("openai");
  await expect(consent).not.toBeChecked();
  await expect(send).toBeDisabled();
  await consent.check();
  await send.click();
  await expect(page.getByTestId("director-plan")).toHaveCount(1);
  await expect(consent).not.toBeChecked();
  expect(
    (await (await request.get(`/api/projects/${p.id}`)).json()).timeline
      .scenes[0].duration,
  ).toBe(1);
  await page.getByRole("button", { name: "Reject", exact: true }).click();
  await expect(page.getByTestId("director-plan")).toContainText("rejected");
  await instruction.fill("Make scene 1 last two seconds.");
  await consent.check();
  await send.click();
  await expect(page.getByTestId("director-plan")).toHaveCount(2);
  await page.getByRole("button", { name: "Apply plan", exact: true }).click();
  await expect(page.locator(".save-state")).toHaveText("Saved locally");
  expect(
    (await (await request.get(`/api/projects/${p.id}`)).json()).timeline
      .scenes[0].duration,
  ).toBe(2);
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  await expect(page.locator(".save-state")).toHaveText("Saved locally");
  expect(
    (await (await request.get(`/api/projects/${p.id}`)).json()).timeline
      .scenes[0].duration,
  ).toBe(1);
  await page.getByRole("button", { name: "Redo", exact: true }).click();
  await page.getByRole("button", { name: "Save project", exact: true }).click();
  await expect(page.locator(".save-state")).toHaveText("Saved locally");
  await page.reload();
  await expect(page.getByTestId("scene-clip")).toHaveCount(1);
  await page.getByRole("tab", { name: "AI Director", exact: true }).click();
  await provider.selectOption("openai");
  await expect(page.getByTestId("director-usage")).toContainText(
    "120 input / 40 output tokens",
  );
  await expect(page.getByTestId("director-plan")).toHaveCount(2);
  await page.screenshot({
    path: "../../data/openai-director-mock.png",
    fullPage: true,
  });
  expect(errors).toEqual([]);
});
