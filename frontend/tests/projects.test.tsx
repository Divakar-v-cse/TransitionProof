// Project list and creation - the two workflows a new user meets first.
//
// The role assertions here mirror the backend rule: a viewer may read the list but must
// never be shown a create control, and an engineer may create.
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import { tokenStore } from "../src/lib/api";
import { AuthProvider } from "../src/lib/auth";
import { ToastProvider } from "../src/components/ui";
import Projects from "../src/pages/Projects";
import ProjectForm from "../src/pages/ProjectForm";
import { jsonResponse, makeUser, mockApi, page, SAMPLE_PROJECT } from "./helpers";

function renderProjects() {
  return render(
    <MemoryRouter initialEntries={["/projects"]}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/projects" element={<Projects />} />
            <Route path="/projects/new" element={<ProjectForm />} />
            <Route path="/projects/:id" element={<p>project detail reached</p>} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
}

function renderForm() {
  return render(
    <MemoryRouter initialEntries={["/projects/new"]}>
      <ToastProvider>
        <AuthProvider>
          <Routes>
            <Route path="/projects/new" element={<ProjectForm />} />
            <Route path="/projects/:id" element={<p>project detail reached</p>} />
          </Routes>
        </AuthProvider>
      </ToastProvider>
    </MemoryRouter>,
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Projects list", () => {
  it("renders the rows the API returned", async () => {
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
      [ /\/projects\?/, () => jsonResponse(page([SAMPLE_PROJECT])) ],
    ]);

    renderProjects();

    expect(await screen.findByText("Checkout migration")).toBeInTheDocument();
    expect(screen.getByText("on-prem")).toBeInTheDocument();
  });

  it("offers a create control to an engineer", async () => {
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
      [ /\/projects\?/, () => jsonResponse(page([])) ],
    ]);

    renderProjects();

    expect(await screen.findByRole("link", { name: "New project" })).toBeInTheDocument();
  });

  it("hides every create control from a viewer", async () => {
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("viewer")) ],
      [ /\/projects\?/, () => jsonResponse(page([])) ],
    ]);

    renderProjects();

    await screen.findByText("No projects yet");
    expect(screen.queryByRole("link", { name: "New project" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Create project" })).not.toBeInTheDocument();
  });

  it("surfaces an API failure instead of an empty table", async () => {
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
      [ /\/projects\?/, () => jsonResponse({ detail: "Database is unavailable." }, 503) ],
    ]);

    renderProjects();

    expect(await screen.findByText("Database is unavailable.")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});

describe("Project creation", () => {
  it("posts the form and lands on the new project", async () => {
    tokenStore.set("valid");
    const { fake } = mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
      [ /\/projects$/, () => jsonResponse({ ...SAMPLE_PROJECT, id: 12 }, 201) ],
    ]);

    renderForm();
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Project name"), "Checkout migration");
    await user.type(screen.getByLabelText("Source environment"), "on-prem");
    await user.type(screen.getByLabelText("Target environment"), "aws");
    await user.type(screen.getByLabelText("Database type"), "mysql");
    await user.click(screen.getByRole("button", { name: /create|save/i }));

    expect(await screen.findByText("project detail reached")).toBeInTheDocument();

    const post = fake.mock.calls.find(([, init]) => init?.method === "POST");
    expect(post).toBeTruthy();
    expect(JSON.parse(String(post?.[1]?.body))).toMatchObject({
      project_name: "Checkout migration",
      source_environment: "on-prem",
      target_environment: "aws",
      // Empty optional fields are sent as null, not as "".
      description: null,
      application_name: null,
      migration_date: null,
    });
  });

  it("shows a duplicate-name conflict on the form and does not navigate", async () => {
    tokenStore.set("valid");
    mockApi([
      [ /\/auth\/me$/, () => jsonResponse(makeUser("engineer")) ],
      [
        /\/projects$/,
        () => jsonResponse({ detail: "A project named 'Taken' already exists." }, 409),
      ],
    ]);

    renderForm();
    const user = userEvent.setup();

    await user.type(await screen.findByLabelText("Project name"), "Taken");
    await user.type(screen.getByLabelText("Source environment"), "on-prem");
    await user.type(screen.getByLabelText("Target environment"), "aws");
    await user.type(screen.getByLabelText("Database type"), "mysql");
    await user.click(screen.getByRole("button", { name: /create|save/i }));

    await waitFor(() =>
      expect(screen.getByText("A project named 'Taken' already exists.")).toBeInTheDocument(),
    );
    expect(screen.queryByText("project detail reached")).not.toBeInTheDocument();
  });
});
