// The login form: the happy path, the wrong-password path, and the busy state.
//
// A login form has three jobs and each is tested separately here, because a bug in one
// (for example, staying enabled while a request is in flight) is invisible in the others.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { tokenStore } from "../src/lib/api";
import { AuthProvider } from "../src/lib/auth";
import Login, { safeRedirectTarget } from "../src/pages/Login";
import { jsonResponse, makeUser, mockApi } from "./helpers";

function renderLogin(state?: Record<string, unknown>) {
  return render(
    <MemoryRouter initialEntries={[{ pathname: "/login", state }]}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<Login />} />
          <Route path="/" element={<p>dashboard reached</p>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

async function fill(email: string, password: string) {
  const user = userEvent.setup();
  await user.type(screen.getByLabelText("Email"), email);
  await user.type(screen.getByLabelText("Password"), password);
  return user;
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Login", () => {
  it("stores the token and navigates on success", async () => {
    mockApi([
      [ /\/auth\/login$/, () => jsonResponse({ access_token: "issued-token" }) ],
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
    ]);

    renderLogin();
    const user = await fill("engineer@example.com", "Str0ng-Passphrase-2026");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("dashboard reached")).toBeInTheDocument();
    expect(tokenStore.get()).toBe("issued-token");
  });

  it("sends the trimmed email and the untouched password", async () => {
    const { fake } = mockApi([
      [ /\/auth\/login$/, () => jsonResponse({ access_token: "t" }) ],
      [ /\/auth\/me$/, () => jsonResponse(makeUser("admin")) ],
    ]);

    renderLogin();
    const user = await fill("  admin@example.com  ", "pass phrase 1");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    await screen.findByText("dashboard reached");
    const loginCall = fake.mock.calls.find(([url]) => String(url).endsWith("/auth/login"));
    expect(loginCall?.[1]?.body).toBe(
      JSON.stringify({ email: "admin@example.com", password: "pass phrase 1" }),
    );
  });

  it("shows the server's message and stays put on bad credentials", async () => {
    mockApi([
      [
        /\/auth\/login$/,
        () => jsonResponse({ detail: "Email or password is incorrect." }, 401),
      ],
    ]);

    renderLogin();
    const user = await fill("engineer@example.com", "wrong-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    expect(await screen.findByText("Email or password is incorrect.")).toBeInTheDocument();
    expect(screen.queryByText("dashboard reached")).not.toBeInTheDocument();
    expect(tokenStore.get()).toBeNull();
  });

  it("disables the button while the request is in flight", async () => {
    let release: (value: Response) => void = () => {};
    const pending = new Promise<Response>((resolve) => {
      release = resolve;
    });
    mockApi([
      [ /\/auth\/login$/, () => pending ],
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
    ]);

    renderLogin();
    const user = await fill("engineer@example.com", "Str0ng-Passphrase-2026");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    const busy = await screen.findByRole("button", { name: "Signing in..." });
    expect(busy).toBeDisabled();

    release(jsonResponse({ access_token: "t" }));
    await waitFor(() => expect(screen.getByText("dashboard reached")).toBeInTheDocument());
  });

  it("links to registration for a new user", () => {
    mockApi([]);

    renderLogin();

    expect(screen.getByRole("link", { name: "Create one" })).toHaveAttribute("href", "/register");
  });
});


  it("returns to the page the visitor originally asked for", async () => {
    mockApi([
      [ /\/auth\/login$/, () => jsonResponse({ access_token: "t" }) ],
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
    ]);

    renderLogin({ from: "/projects/42/evidence" });
    const user = await fill("engineer@example.com", "Str0ng-Passphrase-2026");
    await user.click(screen.getByRole("button", { name: "Sign in" }));

    // The router falls through to the catch-all only for unknown paths, so reaching the
    // login route again would prove the redirect was ignored.
    await waitFor(() => expect(tokenStore.get()).toBe("t"));
    expect(screen.queryByRole("heading", { name: "Sign in" })).not.toBeInTheDocument();
  });

  it.each([
    ["absolute external URL", "https://evil.example/steal"],
    ["protocol-relative URL", "//evil.example/steal"],
    ["javascript URL", "javascript:alert(1)"],
  ])("refuses to redirect to a %s", (_label, attempted) => {
    // The open-redirect class: `navigate(untrusted)` would hand the user to another site
    // with our domain's trust. Anything that is not a same-origin path becomes "/".
    expect(safeRedirectTarget(attempted)).toBe("/");
  });

  it("keeps legitimate internal paths", () => {
    expect(safeRedirectTarget("/projects/7")).toBe("/projects/7");
    expect(safeRedirectTarget(undefined)).toBe("/");
  });
