// Critical user journeys, end to end in a real browser.
//
// Each test is one thing a user must be able to do: be sent to sign-in when anonymous,
// sign in and land on the dashboard, open a project from the list, be kept out of an
// admin page, sign out. They run against the production bundle with a mocked API.
import { expect, test } from "@playwright/test";

import { PROJECT, mockBackend, signInAs } from "./support";

test.describe("critical journeys", () => {
  test("an anonymous visitor is redirected to sign-in", async ({ page }) => {
    await mockBackend(page);

    await page.goto("/projects");

    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
  });

  test("signing in lands on the dashboard and stores the token", async ({ page }) => {
    await mockBackend(page, { role: "engineer", projects: [PROJECT] });

    await page.goto("/login");
    await page.getByLabel("Email").fill("engineer@example.com");
    await page.getByLabel("Password").fill("Str0ng-Passphrase-2026");
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
    const token = await page.evaluate(() => window.localStorage.getItem("tp.access_token"));
    expect(token).toBe("e2e-access-token");
  });

  test("a wrong password shows the server message and stays on the form", async ({ page }) => {
    await mockBackend(page);
    await page.route("**/api/v1/auth/login", (route) =>
      route.fulfill({
        status: 401,
        contentType: "application/json",
        body: JSON.stringify({ detail: "Email or password is incorrect." }),
      }),
    );

    await page.goto("/login");
    await page.getByLabel("Email").fill("engineer@example.com");
    await page.getByLabel("Password").fill("wrong-password");
    await page.getByRole("button", { name: "Sign in" }).click();

    await expect(page.getByText("Email or password is incorrect.")).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
  });

  test("an engineer opens a project from the list and sees its navigation", async ({ page }) => {
    await mockBackend(page, { role: "engineer", projects: [PROJECT] });
    await signInAs(page);

    await page.goto("/projects");
    await page.getByRole("link", { name: "Checkout migration" }).click();

    await expect(page).toHaveURL(/\/projects\/1$/);
    await expect(page.getByRole("heading", { level: 1, name: "Checkout migration" })).toBeVisible();
    for (const tab of ["Overview", "Evidence", "Verification", "Readiness", "Reports"]) {
      await expect(page.getByRole("link", { name: tab, exact: true })).toBeVisible();
    }
  });

  test("a viewer is never offered the create-project control", async ({ page }) => {
    await mockBackend(page, { role: "viewer", projects: [PROJECT] });
    await signInAs(page);

    await page.goto("/projects");

    await expect(page.getByRole("link", { name: "Checkout migration" })).toBeVisible();
    await expect(page.getByRole("link", { name: "New project" })).toHaveCount(0);
  });

  test("a viewer is bounced from the admin page", async ({ page }) => {
    await mockBackend(page, { role: "viewer" });
    await signInAs(page);

    await page.goto("/admin/users");

    await expect(page).toHaveURL(/\/$/);
    await expect(page.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
  });

  test("signing out clears the token and returns to sign-in", async ({ page }) => {
    await mockBackend(page, { role: "engineer" });
    await signInAs(page);

    await page.goto("/");
    await page.getByRole("button", { name: "Sign out" }).click();

    await expect(page).toHaveURL(/\/login$/);
    await expect(page.getByRole("heading", { name: "Sign in" })).toBeVisible();
    const token = await page.evaluate(() => window.localStorage.getItem("tp.access_token"));
    expect(token).toBeNull();
  });

  test("an unknown path shows the not-found page", async ({ page }) => {
    await mockBackend(page);

    await page.goto("/nowhere-at-all");

    await expect(page.getByRole("heading", { name: "This page does not exist" })).toBeVisible();
  });
});
