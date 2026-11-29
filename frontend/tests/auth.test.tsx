// AuthProvider behaviour. The point of these tests is the *session* contract other pages
// rely on: who is signed in, what role, and what happens when the token dies.
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { tokenStore, UNAUTHORIZED_EVENT } from "../src/lib/api";
import { AuthProvider, useAuth } from "../src/lib/auth";
import { jsonResponse, makeUser, mockApi } from "./helpers";

function Probe() {
  const { user, loading, canWrite, isAdmin } = useAuth();
  return (
    <div>
      <span data-testid="state">{loading ? "loading" : user ? user.role : "anonymous"}</span>
      <span data-testid="write">{String(canWrite)}</span>
      <span data-testid="admin">{String(isAdmin)}</span>
    </div>
  );
}

function renderProbe() {
  return render(
    <AuthProvider>
      <Probe />
    </AuthProvider>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("AuthProvider", () => {
  it("resolves to anonymous with no network call when no token is stored", async () => {
    const { fake } = mockApi([]);

    renderProbe();

    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("anonymous"));
    expect(fake).not.toHaveBeenCalled();
  });

  it("restores the session from a stored token", async () => {
    tokenStore.set("valid");
    mockApi([[ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ]]);

    renderProbe();

    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("engineer"));
    expect(screen.getByTestId("write")).toHaveTextContent("true");
    expect(screen.getByTestId("admin")).toHaveTextContent("false");
  });

  it("gives a viewer read-only powers even though the session is valid", async () => {
    tokenStore.set("valid");
    mockApi([[ /\/auth\/me$/, () => jsonResponse(makeUser("viewer")) ]]);

    renderProbe();

    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("viewer"));
    expect(screen.getByTestId("write")).toHaveTextContent("false");
    expect(screen.getByTestId("admin")).toHaveTextContent("false");
  });

  it("marks an admin as both a writer and an admin", async () => {
    tokenStore.set("valid");
    mockApi([[ /\/auth\/me$/, () => jsonResponse(makeUser("admin")) ]]);

    renderProbe();

    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("admin"));
    expect(screen.getByTestId("write")).toHaveTextContent("true");
    expect(screen.getByTestId("admin")).toHaveTextContent("true");
  });

  it("drops the session when the token is rejected", async () => {
    tokenStore.set("expired");
    mockApi([[ /\/auth\/me$/, () => jsonResponse({ detail: "Not authenticated" }, 401) ]]);

    renderProbe();

    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("anonymous"));
    expect(tokenStore.get()).toBeNull();
  });

  it("clears the user when another request reports 401", async () => {
    tokenStore.set("valid");
    mockApi([[ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ]]);

    renderProbe();
    await waitFor(() => expect(screen.getByTestId("state")).toHaveTextContent("engineer"));

    act(() => {
      window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT));
    });

    expect(screen.getByTestId("state")).toHaveTextContent("anonymous");
  });

  it("refuses to be used outside the provider", () => {
    // A silent null context would make every page look logged out; throwing is the
    // developer-facing failure we want instead.
    const spy = vi.spyOn(console, "error").mockImplementation(() => {});
    expect(() => render(<Probe />)).toThrow(/inside AuthProvider/);
    spy.mockRestore();
  });
});
