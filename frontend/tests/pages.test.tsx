// Every route in the application renders for the role that is allowed to open it.
//
// WHY THIS FILE EXISTS
// --------------------
// The behaviour tests cover sign-in, the project list and a few forms in depth. Nothing
// rendered the other twelve pages, so a broken import, a renamed field or a crash on an
// empty list would only be found by clicking through the app by hand. This file is the
// smoke test for the whole route table, driven through the real <App /> so the guards,
// the layout and the project navigation are part of what is exercised.
//
// It is also where the coverage of `src/pages/*` comes from: an empty list is the
// cheapest state to produce, but it still runs the component, its effects and its
// render branches.
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../src/App";
import { tokenStore, type Role } from "../src/lib/api";
import { AuthProvider } from "../src/lib/auth";
import { jsonResponse, makeUser, mockApi, page, SAMPLE_PROJECT } from "./helpers";

function renderAt(route: string) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

/**
 * A permissive backend for the pages that only need "nothing to show yet".
 *
 * Order matters: the specific summary shapes come first because a summary object is not
 * a page ({total, by_status, pass_rate_pct} has no `items`), and the catch-all answers
 * every remaining list endpoint with an empty page.
 */
function backend(role: Role = "engineer") {
  return mockApi([
    [/\/auth\/me$/, () => jsonResponse(makeUser(role))],
    [/\/projects\/\d+\/verification-summary$/, () => jsonResponse({ total: 0, by_status: {}, pass_rate_pct: null })],
    [/\/projects\/\d+\/drift-summary$/, () => jsonResponse({ open_count: 0, open_critical: 0 })],
    [/\/projects\/\d+\/risk-summary$/, () => jsonResponse({ open_count: 0, open_critical: 0 })],
    [/\/projects\/\d+\/readiness$/, () => jsonResponse({ latest: null, is_stale: false })],
    [/\/projects\/\d+$/, () => jsonResponse(SAMPLE_PROJECT)],
    [/\/projects(\?|$)/, () => jsonResponse(page([]))],
    [/\/users(\?|$)/, () => jsonResponse(page([]))],
    [/\/api\/v1\//, () => jsonResponse(page([]))],
  ]);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

const ROUTES: Array<{ path: string; heading: string; role?: Role }> = [
  { path: "/", heading: "Dashboard" },
  { path: "/projects", heading: "Projects" },
  { path: "/projects/new", heading: "New project" },
  { path: "/projects/1", heading: "Checkout migration" },
  { path: "/projects/1/edit", heading: "Edit project" },
  { path: "/projects/1/evidence", heading: "Evidence" },
  { path: "/projects/1/verifications", heading: "Verification" },
  { path: "/projects/1/configurations", heading: "Configurations" },
  { path: "/projects/1/drifts", heading: "Configuration drift" },
  { path: "/projects/1/risks", heading: "Risks" },
  { path: "/projects/1/remediation", heading: "Remediation" },
  { path: "/projects/1/readiness", heading: "Migration readiness" },
  { path: "/projects/1/infrastructure", heading: "Infrastructure & dependencies" },
  { path: "/projects/1/migration-risk", heading: "Migration risk analysis" },
  { path: "/projects/1/cutover", heading: "Cutover validation & rollback" },
  { path: "/projects/1/backups", heading: "Backup verification" },
  { path: "/projects/1/monitoring", heading: "Predictive monitoring, DR & security" },
  { path: "/projects/1/incidents", heading: "Incidents & alert correlation" },
  { path: "/projects/1/audit", heading: "Audit history" },
  { path: "/projects/1/reports", heading: "Reports" },
  { path: "/profile", heading: "Profile" },
  { path: "/admin/users", heading: "Users", role: "admin" },
];

describe("every route renders", () => {
  it.each(ROUTES)("$path shows the $heading page", async ({ path, heading, role }) => {
    tokenStore.set("valid");
    backend(role ?? "engineer");

    renderAt(path);

    expect(await screen.findByRole("heading", { level: 1, name: heading })).toBeInTheDocument();
  });
});

describe("public routes", () => {
  it("renders the sign-in page for an anonymous visitor", async () => {
    mockApi([]);
    renderAt("/login");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("renders the registration page for an anonymous visitor", async () => {
    mockApi([]);
    renderAt("/register");
    expect(await screen.findByRole("heading", { name: "Create your account" })).toBeInTheDocument();
  });
});

describe("project navigation", () => {
  it("shows every project tab on a project page", async () => {
    tokenStore.set("valid");
    backend("engineer");

    renderAt("/projects/1");

    await screen.findByRole("heading", { level: 1, name: "Checkout migration" });
    for (const label of [
      "Overview",
      "Evidence",
      "Verification",
      "Configurations",
      "Drift",
      "Risks",
      "Remediation",
      "Readiness",
      "Audit",
      "Reports",
    ]) {
      expect(screen.getByRole("link", { name: label })).toBeInTheDocument();
    }
  });
});
