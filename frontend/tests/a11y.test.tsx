// Accessibility (Phase C): axe-core against the screens a user meets first.
//
// HOW THIS WORKS, AND WHAT IT CANNOT SEE
// --------------------------------------
// `axe.run(container)` evaluates the rendered DOM against the WCAG 2.0/2.1 A and AA rule
// sets and returns violations with the offending nodes. It runs in jsdom, which means:
//
//   * `color-contrast` is DISABLED - jsdom computes no colours, so the rule can only
//     report "incomplete". Contrast is checked by eye in the screenshot review, not here;
//   * layout-dependent rules (target size, clipping) are likewise not evaluated.
//
// Everything else is real: roles, accessible names, labels, landmarks, heading order,
// duplicate ids, ARIA validity, form field naming.
//
// A failure here is a defect to fix in the component, never a rule to switch off.
import axe from "axe-core";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../src/App";
import { tokenStore, type Role } from "../src/lib/api";
import { AuthProvider } from "../src/lib/auth";
import { jsonResponse, makeUser, mockApi, page, SAMPLE_PROJECT } from "./helpers";

const AXE_OPTIONS: axe.RunOptions = {
  runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
  rules: {
    // jsdom has no layout, so colour contrast cannot be evaluated here.
    "color-contrast": { enabled: false },
  },
};

async function audit(container: HTMLElement): Promise<string[]> {
  const results = await axe.run(container, AXE_OPTIONS);
  return results.violations.map(
    (violation) =>
      `${violation.id} [${violation.impact ?? "unknown"}]: ${violation.nodes
        .map((node) => node.target.join(" "))
        .join(", ")}`,
  );
}

function renderAt(route: string) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

type ProjectPage = { items: unknown[]; total: number; limit: number; offset: number };

function backend(role: Role = "engineer", projects: ProjectPage = page([])) {
  return mockApi([
    [/\/auth\/me$/, () => jsonResponse(makeUser(role))],
    [/\/projects\/\d+\/verification-summary$/, () => jsonResponse({ total: 0, by_status: {}, pass_rate_pct: null })],
    [/\/projects\/\d+\/drift-summary$/, () => jsonResponse({ open_count: 0, open_critical: 0 })],
    [/\/projects\/\d+\/risk-summary$/, () => jsonResponse({ open_count: 0, open_critical: 0 })],
    [/\/projects\/\d+\/readiness$/, () => jsonResponse({ latest: null, is_stale: false })],
    [/\/projects\/\d+$/, () => jsonResponse(SAMPLE_PROJECT)],
    [/\/projects(\?|$)/, () => jsonResponse(projects)],
    [/\/api\/v1\//, () => jsonResponse(page([]))],
  ]);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("accessibility", () => {
  it("sign-in page has no WCAG A/AA violations", async () => {
    mockApi([]);
    const { container } = renderAt("/login");
    await screen.findByRole("heading", { name: "Sign in" });

    expect(await audit(container)).toEqual([]);
  });

  it("registration page has no WCAG A/AA violations", async () => {
    mockApi([]);
    const { container } = renderAt("/register");
    await screen.findByRole("heading", { name: "Create your account" });

    expect(await audit(container)).toEqual([]);
  });

  it("dashboard inside the application shell has no WCAG A/AA violations", async () => {
    tokenStore.set("valid");
    backend("engineer");
    const { container } = renderAt("/");
    await screen.findByRole("heading", { level: 1, name: "Dashboard" });

    expect(await audit(container)).toEqual([]);
  });

  it("project list with a row has no WCAG A/AA violations", async () => {
    tokenStore.set("valid");
    backend("engineer", page([SAMPLE_PROJECT]));
    const { container } = renderAt("/projects");
    await screen.findByText("Checkout migration");

    expect(await audit(container)).toEqual([]);
  });

  it("project detail with its navigation has no WCAG A/AA violations", async () => {
    tokenStore.set("valid");
    backend("engineer");
    const { container } = renderAt("/projects/1");
    await screen.findByRole("heading", { level: 1, name: "Checkout migration" });

    expect(await audit(container)).toEqual([]);
  });
});

// The same audit for every remaining route, in its empty state. Forms, filters and
// dialogs live on these pages; an unlabelled <select> on one of them is exactly the kind
// of defect this sweep exists to find (the Projects status filter was one).
const EVERY_ROUTE: Array<{ path: string; heading: string; role?: Role }> = [
  { path: "/projects/new", heading: "New project" },
  { path: "/projects/1/edit", heading: "Edit project" },
  { path: "/projects/1/evidence", heading: "Evidence" },
  { path: "/projects/1/verifications", heading: "Verification" },
  { path: "/projects/1/configurations", heading: "Configurations" },
  { path: "/projects/1/drifts", heading: "Configuration drift" },
  { path: "/projects/1/risks", heading: "Risks" },
  { path: "/projects/1/remediation", heading: "Remediation" },
  { path: "/projects/1/readiness", heading: "Migration readiness" },
  { path: "/projects/1/audit", heading: "Audit history" },
  { path: "/projects/1/reports", heading: "Reports" },
  { path: "/profile", heading: "Profile" },
  { path: "/admin/users", heading: "Users", role: "admin" },
];

describe("accessibility of every route", () => {
  it.each(EVERY_ROUTE)("$path has no WCAG A/AA violations", async ({ path, heading, role }) => {
    tokenStore.set("valid");
    backend(role ?? "engineer");
    const { container } = renderAt(path);
    await screen.findByRole("heading", { level: 1, name: heading });

    expect(await audit(container)).toEqual([]);
  });
});
