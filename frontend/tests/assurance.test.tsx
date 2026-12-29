// Behaviour tests for the migration-assurance pages (inventory, risk, cutover, backups,
// monitoring/DR/security, incidents). Each test renders the real route through <App />
// against a mocked API that returns the same JSON shapes the FastAPI endpoints return.
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";

import App from "../src/App";
import { tokenStore } from "../src/lib/api";
import { AuthProvider } from "../src/lib/auth";
import { jsonResponse, makeUser, mockApi, page } from "./helpers";

function renderAt(route: string) {
  tokenStore.set("valid");
  return render(
    <MemoryRouter initialEntries={[route]}>
      <AuthProvider>
        <App />
      </AuthProvider>
    </MemoryRouter>,
  );
}

const me = () => jsonResponse(makeUser("admin"));
const INFRA_PAGE = page([
  { id: 10, name: "sim-srv-001", resource_type: "server", side: "source", environment: "production", os_name: "Ubuntu 22.04", cpu_cores: 4, ram_gb: 16, storage_gb: 100, is_simulated: true },
  { id: 11, name: "sim-db-01", resource_type: "database", side: "source", environment: "production", os_name: "PostgreSQL 16", cpu_cores: 8, ram_gb: 32, storage_gb: 500, is_simulated: true },
]);

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Infrastructure & dependencies page", () => {
  it("shows the inventory, critical components and runs an impact simulation", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/simulate-failure$/, () => jsonResponse({ failed_resource: { resource_name: "sim-db-01" }, impact_count: 2, production_impact_count: 2, severity_estimate: "high", impacted: [{ resource_name: "sim-portal-app" }], note: "Read-only planning simulation." })],
      [/\/dependency-intelligence$/, () => jsonResponse({ node_count: 3, edge_count: 2, critical_components: [{ resource_id: 11, resource_name: "sim-db-01", resource_type: "database", side: "source", affected_count: 3, production_affected: 2, criticality_score: 7, single_point_of_failure: true }], cycles: [], missing_dependencies: [] })],
      [/\/dependencies$/, () => jsonResponse(page([{ id: 5, source_name: "sim-portal-app", target_name: "sim-db-01", dependency_type: "network", notes: null }]))],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/infrastructure");

    expect(await screen.findByRole("heading", { level: 1, name: "Infrastructure & dependencies" })).toBeInTheDocument();
    expect(await screen.findByText("sim-srv-001")).toBeInTheDocument();
    expect(screen.getAllByText("sim-portal-app").length).toBeGreaterThan(0);
    expect((await screen.findAllByText("SPOF")).length).toBeGreaterThan(1);
    expect(screen.getByText("7")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Resource"), { target: { value: "11" } });
    fireEvent.click(screen.getByRole("button", { name: "Simulate failure" }));
    expect(await screen.findByText(/Read-only planning simulation/)).toBeInTheDocument();
    expect(calls.some((call) => call.url.endsWith("/simulate-failure") && call.body && (call.body as Record<string, unknown>).resource_id === 11)).toBe(true);
  });
});

describe("Migration risk analysis page", () => {
  it("shows the explainable risk findings, confidence breakdown and runs cost analysis", async () => {
    mockApi([
      [/\/auth\/me$/, me],
      [/\/migration-risk$/, () => jsonResponse({ score: 48, severity: "high", counts: { critical: 0, high: 2, medium: 1, low: 0 }, findings: [{ code: "configuration_mismatch", title: "Configuration mismatch", severity: "high", weight: 20, explanation: "2 specification differences.", remediation: "Correct the target build.", evidence: { differences: ["sim-srv-003: OS Ubuntu 22.04 -> CentOS 7"] } }], rules_checked: [{ code: "missing_backup", title: "Missing backup" }], explanation: "Score is the capped sum of finding weights." })],
      [/\/migration-confidence$/, () => jsonResponse({ score: 72.5, band: "medium", breakdown: [{ category: "backup", title: "Backup readiness", weight: 20, earned: 20, checks: [{ check: "backup_availability", title: "Backup availability", status: "passed" }] }], blocking_checks: ["cpu_ram_capacity"], unverified_checks: [], go_blocked: true, recommendation: "no_go", pre_cutover_outcome: "no_go", risk_severity: "high", method: "Weighted sum of six categories.", decision_reason: "A blocking pre-cutover check failed, so a GO is not possible." })],
      [/\/cost-analysis$/, () => jsonResponse({ pricing_source: "sample_pricing", resources_analysed: 1, resources_skipped_no_metrics: 0, total_estimated_monthly_cost_usd: 120, total_potential_monthly_savings_usd: 30, disclaimer: "Planning estimate only.", resources: [{ resource_id: 1, resource_name: "sim-srv-001", side: "source", current_monthly_cost_usd: 120, avg_utilization_percent: { cpu: 20, memory: 30, storage: 40 }, overprovisioned: true, estimated_monthly_savings_usd: 30 }] })],
      [/\/executive-report$/, () => jsonResponse({ overview: { total_resources: 28, simulated_resources: 28, dependencies: 6 }, risk_assessment: { score: 48, severity: "high" }, pre_cutover: { outcome: "no_go" }, post_cutover: null, rollback_readiness: { status: "ready" }, backup_verification: { alerts: 1 }, evidence_summary: { count: 10 }, recommended_next_steps: ["Fix the configuration mismatch"], disclaimer: "Generated summary." })],
    ]);

    renderAt("/projects/1/migration-risk");

    expect(await screen.findByRole("heading", { level: 1, name: "Migration risk analysis" })).toBeInTheDocument();
    expect(await screen.findByText("Configuration mismatch")).toBeInTheDocument();
    expect(screen.getAllByText("NO_GO").length).toBeGreaterThan(0);
    expect(screen.getByText("A blocking pre-cutover check failed, so a GO is not possible.")).toBeInTheDocument();
    expect(screen.getByText("Backup readiness")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Run cost analysis" }));
    expect(await screen.findByText("sim-srv-001")).toBeInTheDocument();
    expect(screen.getAllByText("$120").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Load executive report" }));
    expect(await screen.findByText("Fix the configuration mismatch")).toBeInTheDocument();
  });
});

describe("Cutover validation & rollback page", () => {
  it("shows the latest validation checks, rollback gaps and runs a pre-cutover validation", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/pre-cutover-validation$/, () => jsonResponse({ outcome: "go_with_conditions" })],
      [/\/rollback-assessment$/, () => jsonResponse({ status: "not_ready", checks: [{ code: "rollback_plan_documented", title: "Rollback plan documented", passed: false }], missing: ["Rollback plan documented"], notes: "Draft" })],
      [/\/validations(\?|$)/, () => jsonResponse(page([{ id: 1, phase: "pre_cutover", outcome: "no_go", checks: [{ code: "backup_available", title: "Backup available", status: "failed", detail: "No verified backup for sim-db-01." }], created_at: "2026-12-29T09:00:00Z" }]))],
    ]);

    renderAt("/projects/1/cutover");

    expect(await screen.findByRole("heading", { level: 1, name: "Cutover validation & rollback" })).toBeInTheDocument();
    expect(await screen.findByText("No verified backup for sim-db-01.")).toBeInTheDocument();
    expect(screen.getAllByText("Rollback plan documented").length).toBeGreaterThan(0);

    fireEvent.click(screen.getByRole("button", { name: "Run pre-cutover" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/pre-cutover-validation"))).toBe(true));
  });
});

describe("Backup verification page", () => {
  it("lists backups and calls verify and restore-test", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/backups\/136\/verify$/, () => jsonResponse({ status: "valid" })],
      [/\/backups\/137\/restore-test$/, () => jsonResponse({ restore_tested: true })],
      [/\/backup-alerts$/, () => jsonResponse({ count: 1, alerts: [{ title: "Backup failed", detail: "Checksum mismatch on sim-nightly-sim-db-01" }] })],
      [/\/backups(\?|$)/, () => jsonResponse(page([
        { id: 136, resource_id: 10, backup_name: "sim-nightly-sim-srv-001", backup_type: "full", status: "valid", size_bytes: 52428800, checksum_sha256: "a".repeat(64), taken_at: "2026-12-29T08:00:00Z", verified_at: "2026-12-29T08:05:00Z", restore_tested: true, is_simulated: true },
        { id: 137, resource_id: 11, backup_name: "sim-nightly-sim-db-01", backup_type: "full", status: "unverified", size_bytes: 1048576, checksum_sha256: "b".repeat(64), taken_at: "2026-12-29T08:00:00Z", verified_at: null, restore_tested: false, is_simulated: true },
      ]))],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/backups");

    expect(await screen.findByRole("heading", { level: 1, name: "Backup verification" })).toBeInTheDocument();
    expect(await screen.findByText("sim-nightly-sim-srv-001")).toBeInTheDocument();
    expect(screen.getByText(/Checksum mismatch on sim-nightly-sim-db-01/)).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "Verify checksum" })[0]);
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/backups/136/verify") && call.method === "POST")).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Record restore test" }));
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/backups/137/restore-test") && call.method === "POST")).toBe(true));
  });
});

describe("Predictive monitoring, DR & security page", () => {
  it("shows predictions, runs a security assessment and records a DR simulation", async () => {
    let securityRecorded = false;
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/security-assessment$/, (_url, init) => {
        if (init?.method === "POST") {
          securityRecorded = true;
          return jsonResponse({ id: 1, score: 85, severity: "medium", findings: [{ code: "unencrypted_storage", title: "Unencrypted storage", severity: "high", detail: "sim-san-01 has no encryption at rest.", remediation: "Enable encryption and record the control." }], disclaimer: "Advisory only - not a certification." });
        }
        return securityRecorded ? jsonResponse({ score: 85, severity: "medium", findings: [{ code: "unencrypted_storage", title: "Unencrypted storage", severity: "high", detail: "sim-san-01 has no encryption at rest.", remediation: "Enable encryption and record the control." }], disclaimer: "Advisory only - not a certification." }) : jsonResponse({ error: { code: "not_found", message: "No security assessment has been recorded for this project yet." } }, 404);
      }],
      [/\/dr-simulations$/, (_url, init) => (init?.method === "POST" ? jsonResponse({ id: 1, name: "SIMULATED DR drill", outcome: "passed" }, 201) : jsonResponse({ total: 0, items: [] }))],
      [/\/predictions$/, () => jsonResponse({ predictions: [{ resource_id: 10, resource_name: "sim-srv-001", metric: "cpu_percent", samples: 20, current: 91.1, threshold: 80, z_score: 1.65, trend_per_day: 0.5, forecast_hours_to_threshold: null, anomaly_detected: false, predicted_risk: "high", confidence: "medium", summary: "Current value 91.1 is already at or beyond the 80 threshold." }], series_analysed: 1, insufficient_data: 0, disclaimer: "Estimates, not confirmed failures." })],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/monitoring");

    expect(await screen.findByRole("heading", { level: 1, name: "Predictive monitoring, DR & security" })).toBeInTheDocument();
    expect(await screen.findByText("Current value 91.1 is already at or beyond the 80 threshold.")).toBeInTheDocument();
    expect(screen.getByText("Estimates, not confirmed failures.")).toBeInTheDocument();
    expect(screen.getByText("No security assessment has been recorded for this project yet.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Run assessment" }));
    expect(await screen.findByText("Unencrypted storage")).toBeInTheDocument();
    expect(screen.getByText("Enable encryption and record the control.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Record simulated drill" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/dr-simulations"))).toBe(true));
    const post = calls.find((call) => call.method === "POST" && call.url.endsWith("/dr-simulations"));
    const body = post?.body as Record<string, unknown>;
    expect(body.is_simulated).toBe(true);
    expect(Array.isArray(body.steps)).toBe(true);
    expect((body.steps as unknown[]).length).toBe(2);
  });
});

describe("Incidents & alert correlation page", () => {
  it("correlates alerts, shows the troubleshooting plan and records an approval decision", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/alerts\/correlate$/, () => jsonResponse({ alerts_processed: 3, incidents_created: 1, incidents_updated: 2, duplicates_flagged: 1, window_minutes: 30 })],
      [/\/incidents\/1\/troubleshooting\/approvals$/, () => jsonResponse({ order: 2, decision: "approved" })],
      [/\/incidents\/1\/status$/, () => jsonResponse({ id: 1, status: "resolved" })],
      [/\/incidents\/1\/troubleshooting$/, () => jsonResponse({ plan: [{ order: 1, alert_type: "high_cpu", action: "Check load and top CPU processes", command: "uptime; ps -eo pid,pcpu,comm --sort=-pcpu | head", reason: "Confirms the alert reflects current load.", read_only: true, requires_approval: false, executed: false }, { order: 2, alert_type: "high_cpu", action: "Restart the service", command: "systemctl restart app", reason: "Recovers the service after evidence is captured.", read_only: false, requires_approval: true, executed: false }] })],
      [/\/incidents\/1$/, () => jsonResponse({ id: 1, project_id: 1, title: "HIGH high_cpu on sim-srv-001", severity: "high", priority_score: 115, business_impact: 5, status: "open", alert_count: 2, duplicate_alert_count: 0, alerts: [{ id: 1, alert_type: "high_cpu", severity: "high", resource_id: 10, message: "CPU above 90% for 10 minutes", occurred_at: "2026-12-29T09:00:00Z", is_duplicate: false, is_simulated: true }] })],
      [/\/alerts(\?|$)/, () => jsonResponse(page([{ id: 1, alert_type: "high_cpu", severity: "high", resource_id: 10, message: "CPU above 90% for 10 minutes", source: "monitoring", occurred_at: "2026-12-29T09:00:00Z", incident_id: 1, is_duplicate: false, is_simulated: true }]))],
      [/\/incidents(\?|$)/, () => jsonResponse(page([{ id: 1, title: "HIGH high_cpu on sim-srv-001", severity: "high", priority_score: 115, business_impact: 5, status: "open", alert_count: 2, duplicate_alert_count: 0, first_seen_at: "2026-12-29T09:00:00Z", last_seen_at: "2026-12-29T09:10:00Z" }]))],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/incidents");

    expect(await screen.findByRole("heading", { level: 1, name: "Incidents & alert correlation" })).toBeInTheDocument();
    expect(await screen.findByText("Check load and top CPU processes")).toBeInTheDocument();
    expect(screen.getByText("Recovers the service after evidence is captured.")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Correlate alerts" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/alerts/correlate"))).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/incidents/1/troubleshooting/approvals") && (call.body as Record<string, unknown>).decision === "approved" && (call.body as Record<string, unknown>).step_order === 2)).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Resolve" }));
    await waitFor(() => expect(calls.some((call) => call.method === "PATCH" && call.url.endsWith("/incidents/1/status") && (call.body as Record<string, unknown>).status === "resolved")).toBe(true));
  });
});

describe("CSV import/export on the Infrastructure page", () => {
  it("posts CSV text to the import endpoint and downloads the export through the API base", async () => {
    Object.defineProperty(URL, "createObjectURL", { value: vi.fn(() => "blob:mock"), configurable: true });
    Object.defineProperty(URL, "revokeObjectURL", { value: vi.fn(), configurable: true });
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/infrastructure\/import$/, () => jsonResponse({ imported: 1, skipped_duplicates: 0, total_rows: 1 }, 201)],
      [/\/infrastructure\/export$/, () => new Response("name,resource_type\nsim-srv-001,server\n", { status: 200, headers: { "Content-Type": "text/csv" } })],
      [/\/dependency-intelligence$/, () => jsonResponse({ node_count: 0, edge_count: 0, critical_components: [], cycles: [], missing_dependencies: [] })],
      [/\/dependencies(\?|$)/, () => jsonResponse(page([]))],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/infrastructure");
    expect(await screen.findByText("sim-srv-001")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Import CSV" }));
    const textarea = await screen.findByDisplayValue(/sim-new-srv-01/);
    expect(textarea).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Import rows" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/infrastructure/import") && typeof (call.body as Record<string, unknown>).csv === "string")).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Export CSV" }));
    await waitFor(() => expect(calls.some((call) => call.url.endsWith("/infrastructure/export"))).toBe(true));
  });
});

describe("Recording metric samples and alerts from the UI", () => {
  it("posts a metric sample from the Monitoring page", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/metrics$/, () => jsonResponse({ recorded: 1, series: 1 }, 201)],
      [/\/security-assessment$/, () => jsonResponse({ error: { code: "not_found", message: "none" } }, 404)],
      [/\/dr-simulations$/, () => jsonResponse({ total: 0, items: [] })],
      [/\/predictions$/, () => jsonResponse({ predictions: [], series_analysed: 0, insufficient_data: 0, disclaimer: "Estimates." })],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/monitoring");
    expect(await screen.findByRole("heading", { level: 1, name: "Predictive monitoring, DR & security" })).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Resource"), { target: { value: "10" } });
    fireEvent.change(screen.getByLabelText("Value (%)"), { target: { value: "91.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Record metric sample" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/metrics"))).toBe(true));
    const body = calls.find((call) => call.method === "POST" && call.url.endsWith("/metrics"))?.body as { samples: Array<Record<string, unknown>> };
    expect(body.samples[0]).toMatchObject({ resource_id: 10, metric: "cpu_percent", value: 91.5, is_simulated: true });
  });

  it("posts an alert from the Incidents page", async () => {
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/alerts(\?|$)/, (_url, init) => (init?.method === "POST" ? jsonResponse({ recorded: 1 }, 201) : jsonResponse(page([])))],
      [/\/incidents(\?|$)/, () => jsonResponse(page([]))],
      [/\/infrastructure(\?|$)/, () => jsonResponse(INFRA_PAGE)],
    ]);

    renderAt("/projects/1/incidents");
    expect(await screen.findByRole("heading", { level: 1, name: "Incidents & alert correlation" })).toBeInTheDocument();
    fireEvent.change(await screen.findByLabelText("Message"), { target: { value: "CPU above 90% on sim-srv-001" } });
    fireEvent.click(screen.getByRole("button", { name: "Record alert" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/alerts"))).toBe(true));
    const body = calls.find((call) => call.method === "POST" && call.url.endsWith("/alerts"))?.body as { alerts: Array<Record<string, unknown>> };
    expect(body.alerts[0]).toMatchObject({ alert_type: "high_cpu", severity: "high", message: "CPU above 90% on sim-srv-001", is_simulated: true });
  });
});

describe("Project access (members) panel", () => {
  it("lists members and lets an admin add and remove one", async () => {
    const project = { id: 1, project_name: "Demo project", status: "draft", owner_id: 1, owner_username: "owner", created_at: "2026-12-29T09:00:00Z", updated_at: "2026-12-29T09:00:00Z" };
    const { calls } = mockApi([
      [/\/auth\/me$/, me],
      [/\/projects\/1\/members\/2$/, () => new Response(null, { status: 204 })],
      [/\/projects\/1\/members$/, (_url, init) => (init?.method === "POST" ? jsonResponse({ user_id: 3, username: "viewer1", email: "viewer1@example.com", role: "viewer", added_at: "2026-12-29T10:00:00Z" }, 201) : jsonResponse({ items: [{ user_id: 1, username: "owner", email: "owner@example.com", role: "admin", added_at: "2026-12-29T09:00:00Z" }, { user_id: 2, username: "viewer1", email: "viewer1@example.com", role: "viewer", added_at: "2026-12-29T09:30:00Z" }], total: 2 }))],
      [/\/users(\?|$)/, () => jsonResponse(page([{ id: 2, username: "viewer1", email: "viewer1@example.com", role: "viewer", is_active: true }, { id: 3, username: "viewer2", email: "viewer2@example.com", role: "viewer", is_active: true }]))],
      [/\/projects\/1$/, () => jsonResponse(project)],
    ]);

    renderAt("/projects/1");
    expect(await screen.findByText("Project access")).toBeInTheDocument();
    expect(await screen.findByText("viewer1")).toBeInTheDocument();

    fireEvent.change(screen.getByLabelText("Grant access to"), { target: { value: "3" } });
    fireEvent.click(screen.getByRole("button", { name: "Add member" }));
    await waitFor(() => expect(calls.some((call) => call.method === "POST" && call.url.endsWith("/projects/1/members") && (call.body as Record<string, unknown>).user_id === 3)).toBe(true));

    fireEvent.click(screen.getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(calls.some((call) => call.method === "DELETE" && call.url.endsWith("/projects/1/members/2"))).toBe(true));
  });
});
