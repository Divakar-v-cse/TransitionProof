// Screenshot regression: the pages a user meets first, compared pixel by pixel.
//
// WHAT A FAILURE MEANS
// --------------------
// Playwright compares the new screenshot with the baseline committed next to this file
// (`e2e/__screenshots__/<name>.png`). A failure is not automatically a bug: it means
// the page looks different from the approved baseline. Look at the diff in
// `test-results/`, decide whether the change was intended, and either fix the code or
// approve the new look with:
//
//     npx playwright test e2e/visual.spec.ts --update-snapshots
//
// PLATFORM NOTE (read before debugging a red CI job)
// --------------------------------------------------
// Text anti-aliasing differs between Windows and Linux, so a baseline captured on one
// is not a valid reference on the other. These tests therefore run only where the
// baselines were captured (Windows + Edge here). On another platform they are skipped
// with this reason, not silently passed. To enable them elsewhere, generate baselines
// there once and set TP_VISUAL_BASELINES=1.
import { expect, test } from "@playwright/test";

import { PROJECT, mockBackend, signInAs } from "./support";

const baselinesMatchThisPlatform =
  process.platform === "win32" || process.env.TP_VISUAL_BASELINES === "1";

test.skip(
  !baselinesMatchThisPlatform,
  "Screenshot baselines were captured on Windows + Edge; regenerate with --update-snapshots on this platform and set TP_VISUAL_BASELINES=1.",
);

test.describe("visual regression", () => {
  test("sign-in page", async ({ page }) => {
    await mockBackend(page);
    await page.goto("/login");
    await page.getByRole("heading", { name: "Sign in" }).waitFor();

    await expect(page).toHaveScreenshot("login.png", { fullPage: true, maxDiffPixelRatio: 0.01 });
  });

  test("projects list with one project", async ({ page }) => {
    await mockBackend(page, { role: "engineer", projects: [PROJECT] });
    await signInAs(page);
    await page.goto("/projects");
    await page.getByText("Checkout migration").waitFor();

    await expect(page).toHaveScreenshot("projects-list.png", {
      fullPage: true,
      maxDiffPixelRatio: 0.01,
    });
  });

  test("project detail with its navigation", async ({ page }) => {
    await mockBackend(page, { role: "engineer", projects: [PROJECT] });
    await signInAs(page);
    await page.goto("/projects/1");
    await page.getByRole("heading", { level: 1, name: "Checkout migration" }).waitFor();

    await expect(page).toHaveScreenshot("project-detail.png", {
      fullPage: true,
      maxDiffPixelRatio: 0.01,
    });
  });

  test("dashboard with one project", async ({ page }) => {
    await mockBackend(page, { role: "engineer", projects: [PROJECT] });
    await signInAs(page);
    await page.goto("/");
    await page.getByRole("heading", { level: 1, name: "Dashboard" }).waitFor();

    await expect(page).toHaveScreenshot("dashboard.png", { fullPage: true, maxDiffPixelRatio: 0.01 });
  });
});
