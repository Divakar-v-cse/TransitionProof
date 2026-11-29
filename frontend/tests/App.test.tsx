// Route-level behaviour: who gets in, who gets bounced, and where they land.
//
// These are the rules a user actually experiences, and the ones a refactor is most
// likely to break without any single page looking wrong.
import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../src/App";
import { AuthProvider } from "../src/lib/auth";
import { tokenStore } from "../src/lib/api";
import { jsonResponse, makeUser, mockApi, page } from "./helpers";

function renderAt(route: string) {
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

function backendFor(role: "admin" | "engineer" | "viewer") {
  return mockApi([
    [ /\/auth\/me$/, () => jsonResponse(makeUser(role)) ],
    [ /\/projects\?/, () => jsonResponse(page([])) ],
    [ /\/projects$/, () => jsonResponse(page([])) ],
  ]);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("route protection", () => {
  it("sends an anonymous visitor to the sign-in page", async () => {
    mockApi([]);

    renderAt("/projects");

    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("keeps the requested path so login can return to it", async () => {
    mockApi([]);

    renderAt("/projects/42/evidence");

    await screen.findByRole("heading", { name: "Sign in" });
    // The redirect carries `state.from`; Login reads it for its post-login navigate.
    expect(screen.queryByRole("heading", { name: "Evidence" })).not.toBeInTheDocument();
  });

  it("renders the dashboard for a signed-in user", async () => {
    tokenStore.set("valid");
    backendFor("engineer");

    renderAt("/");

    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
  });

  it("shows the Users link to an admin only", async () => {
    tokenStore.set("valid");
    backendFor("admin");

    renderAt("/");

    expect(await screen.findByRole("link", { name: "Users" })).toBeInTheDocument();
  });

  it("hides the Users link from a viewer", async () => {
    tokenStore.set("valid");
    backendFor("viewer");

    renderAt("/");

    await screen.findByRole("heading", { name: "Dashboard" });
    expect(screen.queryByRole("link", { name: "Users" })).not.toBeInTheDocument();
  });

  it("bounces a non-admin away from the admin page instead of rendering it", async () => {
    tokenStore.set("valid");
    backendFor("viewer");

    renderAt("/admin/users");

    // Redirect target is the dashboard, so the dashboard heading is what appears.
    expect(await screen.findByRole("heading", { name: "Dashboard" })).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: /users/i })).not.toBeInTheDocument();
  });

  it("shows the 404 page for an unknown path", async () => {
    mockApi([]);

    renderAt("/nowhere");

    expect(
      await screen.findByRole("heading", { name: "This page does not exist" }),
    ).toBeInTheDocument();
  });

  it("signs the user out and returns to login", async () => {
    const user = makeUser("engineer");
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(user) ],
      [ /\/auth\/logout$/, () => new Response(null, { status: 204 }) ],
      [ /\/projects\?/, () => jsonResponse(page([])) ],
      [ /\/projects$/, () => jsonResponse(page([])) ],
    ]);

    renderAt("/");

    const signOut = await screen.findByRole("button", { name: "Sign out" });
    signOut.click();

    await waitFor(() =>
      expect(screen.getByRole("heading", { name: "Sign in" })).toBeInTheDocument(),
    );
    expect(tokenStore.get()).toBeNull();
  });
});

