// Shared test plumbing: a fake HTTP layer and small render helpers.
//
// The single rule here: `fetch` is never left real. A test that reaches the network is
// either slow, flaky, or - worst case - passing because a dev server happened to be
// running. `mockApi` throws on any request it was not told about, so a page that starts
// calling a new endpoint fails loudly instead of quietly rendering empty state.
import { render } from "@testing-library/react";
import type { ReactElement, ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";

import { AuthProvider } from "../src/lib/auth";
import type { Role, User } from "../src/lib/api";
import { ToastProvider } from "../src/components/ui";

export function makeUser(role: Role = "engineer", overrides: Partial<User> = {}): User {
  return {
    id: 7,
    username: `${role}-user`,
    email: `${role}@example.com`,
    role,
    is_active: true,
    created_at: "2026-01-05T10:00:00Z",
    ...overrides,
  };
}

export function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

/** A FastAPI-shaped error, which is what the app's error parser expects. */
export function errorResponse(status: number, message: string, code?: string): Response {
  const detail = code ? { message, code } : message;
  return jsonResponse({ detail }, status);
}

type Handler = (url: string, init?: RequestInit) => Response | Promise<Response>;

/**
 * Route table for the fake network. First matching pattern wins, so order the specific
 * patterns before the general ones (`/projects/1` before `/projects`).
 */
export function mockApi(routes: Array<[RegExp, Handler]>) {
  const calls: Array<{ url: string; method: string; body: unknown }> = [];

  const fake = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = String(input);
    const method = init?.method ?? "GET";
    let body: unknown = undefined;
    if (typeof init?.body === "string") {
      try {
        body = JSON.parse(init.body);
      } catch {
        body = init.body;
      }
    }
    calls.push({ url, method, body });

    for (const [pattern, handler] of routes) {
      if (pattern.test(url)) return handler(url, init);
    }
    throw new Error(`Unmocked request: ${method} ${url}`);
  });

  vi.stubGlobal("fetch", fake);
  return { fake, calls };
}

/** The most common backend page shape, so list endpoints need one line. */
export function page<T>(items: T[], total = items.length) {
  return { items, total, limit: 15, offset: 0 };
}

export function renderWithProviders(ui: ReactElement, { route = "/" }: { route?: string } = {}) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <ToastProvider>
        <AuthProvider>{ui}</AuthProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
}

export function wrapper({ children }: { children: ReactNode }) {
  return (
    <MemoryRouter>
      <ToastProvider>
        <AuthProvider>{children}</AuthProvider>
      </ToastProvider>
    </MemoryRouter>
  );
}

export const SAMPLE_PROJECT = {
  id: 1,
  project_name: "Checkout migration",
  cloud_provider: "aws",
  database_type: "mysql",
  application_name: "checkout",
  migration_date: "2026-03-01",
  owner_username: "engineer-user",
  description: null,
  status: "active",
  owner_id: 7,
  source_environment: "on-prem",
  target_environment: "aws",
  created_at: "2026-01-05T10:00:00Z",
  updated_at: "2026-01-05T10:00:00Z",
};
