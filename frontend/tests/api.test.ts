// The HTTP client is the one module every page depends on, so its contract is tested
// directly rather than through a page.
//
// KANNADA: ಎಲ್ಲಾ page ಗಳು ಈ ಒಂದು ಫೈಲ್ ಮೇಲೆ ಅವಲಂಬಿತ. ಹಾಗಾಗಿ ಇದನ್ನು ನೇರವಾಗಿ ಪರೀಕ್ಷಿಸುತ್ತೇವೆ.
import { afterEach, describe, expect, it, vi } from "vitest";

import { api, ApiError, errorMessage, tokenStore, UNAUTHORIZED_EVENT } from "../src/lib/api";
import { errorResponse, jsonResponse, mockApi } from "./helpers";

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("api", () => {
  it("attaches the stored token as a bearer header", async () => {
    tokenStore.set("abc.def.ghi");
    const { fake } = mockApi([[ /\/auth\/me$/, () => jsonResponse({ id: 1 }) ]]);

    await api("/auth/me");

    const init = fake.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>).Authorization).toBe("Bearer abc.def.ghi");
  });

  it("omits the header when no token is stored", async () => {
    const { fake } = mockApi([[ /\/projects$/, () => jsonResponse({ items: [] }) ]]);

    await api("/projects");

    const init = fake.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("skips empty query values and keeps the rest", async () => {
    const { fake } = mockApi([[ /\/projects/, () => jsonResponse({ items: [] }) ]]);

    await api("/projects", { query: { limit: 15, offset: 0, status: "", search: undefined } });

    const url = String(fake.mock.calls[0][0]);
    expect(url).toBe("/api/v1/projects?limit=15&offset=0");
  });

  it("sends JSON bodies with the right content type", async () => {
    const { fake } = mockApi([[ /\/projects$/, () => jsonResponse({ id: 3 }, 201) ]]);

    await api("/projects", { method: "POST", body: { project_name: "x" } });

    const init = fake.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)["Content-Type"]).toBe("application/json");
    expect(init.body).toBe(JSON.stringify({ project_name: "x" }));
  });

  it("never sets a content type for FormData, so the boundary survives", async () => {
    const { fake } = mockApi([[ /\/evidence$/, () => jsonResponse({ id: 9 }, 201) ]]);
    const form = new FormData();
    form.append("category", "security_configuration");

    await api("/evidence", { method: "POST", formData: form });

    const init = fake.mock.calls[0][1] as RequestInit;
    expect((init.headers as Record<string, string>)["Content-Type"]).toBeUndefined();
    expect(init.body).toBe(form);
  });

  it("returns undefined for 204 without trying to parse a body", async () => {
    mockApi([[ /\/evidence\/1$/, () => new Response(null, { status: 204 }) ]]);

    await expect(api("/evidence/1", { method: "DELETE" })).resolves.toBeUndefined();
  });

  it("turns a 401 into a cleared token and a global event", async () => {
    tokenStore.set("expired");
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    mockApi([[ /\/auth\/me$/, () => jsonResponse({ detail: "Not authenticated" }, 401) ]]);

    await expect(api("/auth/me")).rejects.toMatchObject({ status: 401 });

    expect(tokenStore.get()).toBeNull();
    expect(listener).toHaveBeenCalledTimes(1);
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });

  it("reads a structured FastAPI error message and code", async () => {
    mockApi([
      [
        /\/projects$/,
        () =>
          errorResponse(
            409,
            "A project named 'checkout' already exists.",
            "project_name_taken",
          ),
      ],
    ]);

    await expect(api("/projects", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 409,
      code: "project_name_taken",
      message: "A project named 'checkout' already exists.",
    });
  });

  it("flattens a validation-error array into its first message", async () => {
    mockApi([
      [
        /\/projects$/,
        () =>
          jsonResponse(
            { detail: [{ loc: ["body", "project_name"], msg: "Field required" }] },
            422,
          ),
      ],
    ]);

    const error = (await api("/projects", { method: "POST", body: {} }).catch(
      (cause) => cause,
    )) as ApiError;

    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("Field required");
    expect(error.code).toBe("validation_error");
  });

  it("reads the backend error envelope and shows the first field validation message", async () => {
    mockApi([
      [
        /\/auth\/register$/,
        () =>
          jsonResponse(
            {
              error: {
                code: "validation_error",
                message: "Request validation failed.",
                details: [
                  {
                    field: "body.password",
                    message: "String should have at least 10 characters",
                    type: "string_too_short",
                  },
                ],
                request_id: "abc123",
                timestamp: "2026-12-29T09:35:49Z",
              },
            },
            422,
          ),
      ],
    ]);

    const error = (await api("/auth/register", { method: "POST", body: {} }).catch(
      (cause) => cause,
    )) as ApiError;

    expect(error).toBeInstanceOf(ApiError);
    expect(error.message).toBe("password: String should have at least 10 characters");
    expect(error.code).toBe("validation_error");
    expect(error.details).toEqual([
      {
        field: "body.password",
        message: "String should have at least 10 characters",
        type: "string_too_short",
      },
    ]);
  });

  it("uses the envelope message when there are no per-field details", async () => {
    mockApi([
      [
        /\/auth\/register$/,
        () =>
          jsonResponse(
            { error: { code: "email_taken", message: "That email is already registered." } },
            409,
          ),
      ],
    ]);

    await expect(api("/auth/register", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 409,
      code: "email_taken",
      message: "That email is already registered.",
    });
  });

  it("reports a dead backend as a network error rather than a crash", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
    );

    await expect(api("/projects")).rejects.toMatchObject({ status: 0, code: "network_error" });
  });

  it("lets an aborted request surface as an abort, not an API error", async () => {
    const abort = new Error("aborted");
    abort.name = "AbortError";
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(abort));

    await expect(api("/projects", { signal: new AbortController().signal })).rejects.toThrow(
      "aborted",
    );
  });

  it("message helper prefers the API message and falls back safely", () => {
    expect(errorMessage(new ApiError(403, "forbidden", "Not allowed."))).toBe("Not allowed.");
    expect(errorMessage(new Error("boom"))).toBe("boom");
    expect(errorMessage("weird")).toBe("Something went wrong.");
  });
});

  it("does not mistake a rejected login for an expired session", async () => {
    // Login is the one endpoint where a 401 means "wrong password". Clearing the token
    // and announcing a session expiry there showed the wrong message on the sign-in form.
    const listener = vi.fn();
    window.addEventListener(UNAUTHORIZED_EVENT, listener);
    mockApi([
      [
        /\/auth\/login$/,
        () => jsonResponse({ detail: "Email or password is incorrect." }, 401),
      ],
    ]);

    await expect(api("/auth/login", { method: "POST", body: {} })).rejects.toMatchObject({
      status: 401,
      message: "Email or password is incorrect.",
    });
    expect(listener).not.toHaveBeenCalled();
    window.removeEventListener(UNAUTHORIZED_EVENT, listener);
  });

