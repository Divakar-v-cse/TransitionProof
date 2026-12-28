// Shared plumbing for the Playwright suite: one fake backend and the fixtures it serves.
//
// The application talks to `/api/v1/...` on the same origin. `page.route` intercepts
// those requests inside the browser before they reach the preview server, so the tests
// need no backend process, no database and no credentials - and they run in the same
// order on a laptop and on CI.
import type { Page, Route } from "@playwright/test";

export type Role = "admin" | "engineer" | "viewer";

export const TOKEN_KEY = "tp.access_token";

export function userFor(role: Role) {
  return {
    id: 7,
    username: `${role}-user`,
    email: `${role}@example.com`,
    role,
    is_active: true,
    created_at: "2026-01-05T10:00:00Z",
  };
}

export const PROJECT = {
  id: 1,
  project_name: "Checkout migration",
  cloud_provider: "aws",
  database_type: "mysql",
  application_name: "checkout",
  migration_date: "2026-03-01",
  owner_username: "engineer-user",
  description: "Move the checkout stack from the data centre to AWS",
  status: "in_progress",
  owner_id: 7,
  source_environment: "on-prem",
  target_environment: "aws",
  created_at: "2026-01-05T10:00:00Z",
  updated_at: "2026-01-05T10:00:00Z",
};

const EMPTY_PAGE = { items: [], total: 0, limit: 15, offset: 0 };

/**
 * Answer every API call the UI can make.
 *
 * `options.role` decides who `/auth/me` returns, `options.projects` what `/projects`
 * lists. Anything not named explicitly answers an empty page - the same shape a real
 * empty list has - so a page that starts calling a new endpoint renders its empty state
 * instead of hanging on a request nobody answers.
 */
export async function mockBackend(
  page: Page,
  options: { role?: Role; projects?: unknown[] } = {},
): Promise<void> {
  const role = options.role ?? "engineer";
  const projects = options.projects ?? [];

  await page.route("**/api/v1/**", async (route: Route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname.replace(/^\/api\/v1/, "");
    const method = request.method();
    const json = (body: unknown, status = 200) =>
      route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });

    if (path === "/auth/login" && method === "POST") {
      return json({ access_token: "e2e-access-token", token_type: "bearer" });
    }
    if (path === "/auth/logout") return route.fulfill({ status: 204 });
    if (path === "/auth/me") return json(userFor(role));

    if (/^\/projects\/\d+\/verification-summary$/.test(path)) {
      return json({ total: 0, by_status: {}, pass_rate_pct: null });
    }
    if (/^\/projects\/\d+\/(drift|risk)-summary$/.test(path)) {
      return json({ open_count: 0, open_critical: 0 });
    }
    if (/^\/projects\/\d+\/readiness$/.test(path)) return json({ latest: null, is_stale: false });
    if (/^\/projects\/\d+$/.test(path)) return json(projects[0] ?? PROJECT);
    if (/^\/projects$/.test(path)) {
      return json({ items: projects, total: projects.length, limit: 15, offset: 0 });
    }
    return json(EMPTY_PAGE);
  });
}

/** Put a token in localStorage before any script runs, i.e. arrive already signed in. */
export async function signInAs(page: Page, token = "e2e-access-token"): Promise<void> {
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    [TOKEN_KEY, token],
  );
}
