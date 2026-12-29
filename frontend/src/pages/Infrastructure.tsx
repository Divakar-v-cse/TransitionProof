import { useCallback, useEffect, useState } from "react";
import { useParams } from "react-router-dom";
import { api, downloadFile, errorMessage, type Page } from "../lib/api";
import { useAuth } from "../lib/auth";
import { humanise } from "../lib/format";
import { arr, listText, num, obj, text, type Row } from "../lib/assurance";
import ProjectNav from "../components/ProjectNav";
import { Badge, Card, EmptyState, ErrorState, PageHeader, SkeletonRows, Stat, Table, useToast } from "../components/ui";

const RESOURCE_TYPES = ["server", "vm", "application", "database", "storage", "network", "cloud_environment"];
const ENVIRONMENTS = ["production", "staging", "testing", "development"];
const SIDES = ["source", "target"];

export default function Infrastructure() {
  const { id } = useParams();
  const { canWrite } = useAuth();
  const toast = useToast();
  const [resources, setResources] = useState<Row[] | null>(null);
  const [deps, setDeps] = useState<Row[]>([]);
  const [intel, setIntel] = useState<Row>({});
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [showAdd, setShowAdd] = useState(false);
  const [showImport, setShowImport] = useState(false);
  const [csvText, setCsvText] = useState("name,resource_type,environment,side,os_name,cpu_cores,ram_gb,storage_gb\nsim-new-srv-01,server,production,source,Ubuntu 22.04,4,16,100");
  const [form, setForm] = useState({ name: "", resource_type: "server", side: "source", environment: "production", os_name: "", cpu_cores: "", ram_gb: "", storage_gb: "" });
  const [depForm, setDepForm] = useState({ source_id: "", target_id: "", dependency_type: "network" });
  const [impactId, setImpactId] = useState("");
  const [impact, setImpact] = useState<Row | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, depList, intelligence] = await Promise.all([
        api<Page<Row>>(`/projects/${id}/infrastructure`, { query: { limit: 200 } }),
        api<Page<Row>>(`/projects/${id}/dependencies`),
        api<Row>(`/projects/${id}/dependency-intelligence`),
      ]);
      setResources(arr<Row>(list.items));
      setDeps(arr<Row>(depList.items));
      setIntel(obj(intelligence));
    } catch (cause) { setError(errorMessage(cause)); }
  }, [id]);

  useEffect(() => { void load(); }, [load]);

  const importCsv = async () => {
    setBusy(true);
    try {
      const result = await api<Row>(`/projects/${id}/infrastructure/import`, { method: "POST", body: { csv: csvText } });
      toast.push("success", `Imported ${text(result.imported)} resource(s); ${text(result.skipped_duplicates)} duplicate row(s) skipped.`);
      setShowImport(false);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const exportCsv = async () => {
    try {
      await downloadFile(`/projects/${id}/infrastructure/export`, `transitionproof-inventory-${id}.csv`);
    } catch (cause) { toast.push("error", errorMessage(cause)); }
  };

  const addResource = async () => {
    setBusy(true);
    try {
      const body: Row = { name: form.name.trim(), resource_type: form.resource_type, side: form.side, environment: form.environment };
      if (form.os_name.trim()) body.os_name = form.os_name.trim();
      if (form.cpu_cores) body.cpu_cores = Number(form.cpu_cores);
      if (form.ram_gb) body.ram_gb = Number(form.ram_gb);
      if (form.storage_gb) body.storage_gb = Number(form.storage_gb);
      await api<Row>(`/projects/${id}/infrastructure`, { method: "POST", body });
      toast.push("success", "Resource added to the inventory.");
      setForm({ name: "", resource_type: "server", side: "source", environment: "production", os_name: "", cpu_cores: "", ram_gb: "", storage_gb: "" });
      setShowAdd(false);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const removeResource = async (row: Row) => {
    setBusy(true);
    try {
      await api<void>(`/infrastructure/${row.id}`, { method: "DELETE" });
      toast.push("success", `Removed ${text(row.name)}.`);
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const addDependency = async () => {
    if (!depForm.source_id || !depForm.target_id) { toast.push("error", "Choose both a source and a target resource."); return; }
    setBusy(true);
    try {
      await api<Row>(`/projects/${id}/dependencies`, { method: "POST", body: { source_id: Number(depForm.source_id), target_id: Number(depForm.target_id), dependency_type: depForm.dependency_type || "network" } });
      toast.push("success", "Dependency recorded.");
      setDepForm({ source_id: "", target_id: "", dependency_type: "network" });
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const removeDependency = async (row: Row) => {
    setBusy(true);
    try {
      await api<void>(`/dependencies/${row.id}`, { method: "DELETE" });
      toast.push("success", "Dependency removed.");
      await load();
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  const simulate = async () => {
    if (!impactId) { toast.push("error", "Choose a resource to simulate."); return; }
    setBusy(true);
    try {
      const result = await api<Row>(`/projects/${id}/dependency-intelligence/simulate-failure`, { method: "POST", body: { resource_id: Number(impactId) } });
      setImpact(obj(result));
    } catch (cause) { toast.push("error", errorMessage(cause)); }
    finally { setBusy(false); }
  };

  if (error) return <ErrorState message={error} onRetry={() => void load()} />;

  const items = resources ?? [];
  const critical = arr<Row>(intel.critical_components);
  const cycles = arr<unknown>(intel.cycles);
  const missing = arr<unknown>(intel.missing_dependencies);
  const label = (row: Row) => `${text(row.name)} [${text(row.side)} · ${text(row.resource_type)}]`;

  return (
    <>
      <PageHeader
        title="Infrastructure & dependencies"
        subtitle="The migration inventory (source and target resources), the dependency graph and failure-impact simulations."
        actions={
          <>
            <button type="button" className="btn-ghost" onClick={() => void exportCsv()}>Export CSV</button>
            {canWrite ? <button type="button" className="btn-ghost" onClick={() => setShowImport((value) => !value)}>{showImport ? "Cancel import" : "Import CSV"}</button> : null}
            {canWrite ? <button type="button" className="btn-primary" onClick={() => setShowAdd((value) => !value)}>{showAdd ? "Cancel" : "Add resource"}</button> : null}
          </>
        }
      />
      <ProjectNav />

      {resources === null ? <Card><SkeletonRows rows={5} /></Card> : (
        <div className="space-y-5">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <Stat label="Resources" value={items.length} />
            <Stat label="Source / Target" value={`${items.filter((r) => r.side === "source").length} / ${items.filter((r) => r.side === "target").length}`} />
            <Stat label="Dependencies" value={deps.length} />
            <Stat label="Critical components" value={critical.length} hint={`${num(intel.node_count, 0)} nodes, ${num(intel.edge_count, 0)} edges`} />
          </div>

          {showAdd && canWrite ? (
            <Card className="p-5">
              <h2 className="mb-3 text-sm font-semibold text-ink">Add an infrastructure resource</h2>
              <div className="grid gap-3 sm:grid-cols-4">
                <label className="text-xs text-slate-600">Name<input className="input mt-1 w-full" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
                <label className="text-xs text-slate-600">Type<select className="input mt-1 w-full" value={form.resource_type} onChange={(e) => setForm({ ...form, resource_type: e.target.value })}>{RESOURCE_TYPES.map((t) => <option key={t} value={t}>{humanise(t)}</option>)}</select></label>
                <label className="text-xs text-slate-600">Side<select className="input mt-1 w-full" value={form.side} onChange={(e) => setForm({ ...form, side: e.target.value })}>{SIDES.map((s) => <option key={s} value={s}>{humanise(s)}</option>)}</select></label>
                <label className="text-xs text-slate-600">Environment<select className="input mt-1 w-full" value={form.environment} onChange={(e) => setForm({ ...form, environment: e.target.value })}>{ENVIRONMENTS.map((s) => <option key={s} value={s}>{humanise(s)}</option>)}</select></label>
                <label className="text-xs text-slate-600">OS<input className="input mt-1 w-full" value={form.os_name} onChange={(e) => setForm({ ...form, os_name: e.target.value })} /></label>
                <label className="text-xs text-slate-600">CPU cores<input className="input mt-1 w-full" type="number" min={0} value={form.cpu_cores} onChange={(e) => setForm({ ...form, cpu_cores: e.target.value })} /></label>
                <label className="text-xs text-slate-600">RAM (GB)<input className="input mt-1 w-full" type="number" min={0} value={form.ram_gb} onChange={(e) => setForm({ ...form, ram_gb: e.target.value })} /></label>
                <label className="text-xs text-slate-600">Storage (GB)<input className="input mt-1 w-full" type="number" min={0} value={form.storage_gb} onChange={(e) => setForm({ ...form, storage_gb: e.target.value })} /></label>
              </div>
              <div className="mt-3"><button type="button" className="btn-primary" disabled={busy || !form.name.trim()} onClick={() => void addResource()}>Save resource</button></div>
            </Card>
          ) : null}

          {showImport && canWrite ? (
            <Card className="p-5">
              <h2 className="mb-1 text-sm font-semibold text-ink">Import inventory from CSV</h2>
              <p className="mb-3 text-xs text-slate-500">Header row required: name, resource_type, environment, side, os_name, cpu_cores, ram_gb, storage_gb, ip_address, location, encryption_at_rest, network_verified, health_status, notes. Duplicate (side, name) rows are skipped, never overwritten.</p>
              <textarea className="input w-full font-mono text-xs" rows={5} value={csvText} onChange={(event) => setCsvText(event.target.value)} />
              <div className="mt-3"><button type="button" className="btn-primary" disabled={busy || !csvText.trim()} onClick={() => void importCsv()}>Import rows</button></div>
            </Card>
          ) : null}

          <Card>
            <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3">
              <h2 className="text-sm font-semibold text-ink">Infrastructure inventory</h2>
              <span className="text-xs text-slate-500">{items.length > 60 ? `Showing the first 60 of ${items.length}` : `${items.length} resource(s)`}</span>
            </div>
            {items.length === 0 ? <EmptyState title="No resources recorded" description="Add a resource or import a CSV to build the inventory." /> : (
              <Table headers={["Name", "Type", "Side", "Environment", "OS", "CPU", "RAM (GB)", "Storage (GB)", "Simulated", ""]}>
                {items.slice(0, 60).map((row) => (
                  <tr key={text(row.id)} className="hover:bg-slate-50">
                    <td className="td font-medium">{text(row.name)}</td>
                    <td className="td">{humanise(text(row.resource_type))}</td>
                    <td className="td"><Badge value={text(row.side)} /></td>
                    <td className="td">{humanise(text(row.environment))}</td>
                    <td className="td">{text(row.os_name)}</td>
                    <td className="td">{text(row.cpu_cores)}</td>
                    <td className="td">{text(row.ram_gb)}</td>
                    <td className="td">{text(row.storage_gb)}</td>
                    <td className="td">{row.is_simulated ? <Badge value="simulated" label="SIMULATED" /> : "-"}</td>
                    <td className="td">{canWrite ? <button type="button" className="text-xs text-rose-600 hover:underline" disabled={busy} onClick={() => void removeResource(row)}>Remove</button> : null}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>

          <Card>
            <div className="border-b border-slate-200 px-4 py-3"><h2 className="text-sm font-semibold text-ink">Dependencies</h2></div>
            {canWrite ? (
              <div className="flex flex-wrap items-end gap-2 border-b border-slate-100 px-4 py-3">
                <label className="text-xs text-slate-600">Depends on (source)<select className="input mt-1 block" value={depForm.source_id} onChange={(e) => setDepForm({ ...depForm, source_id: e.target.value })}><option value="">Select...</option>{items.map((r) => <option key={text(r.id)} value={String(r.id)}>{label(r)}</option>)}</select></label>
                <label className="text-xs text-slate-600">Needs (target)<select className="input mt-1 block" value={depForm.target_id} onChange={(e) => setDepForm({ ...depForm, target_id: e.target.value })}><option value="">Select...</option>{items.map((r) => <option key={text(r.id)} value={String(r.id)}>{label(r)}</option>)}</select></label>
                <label className="text-xs text-slate-600">Type<input className="input mt-1 block" value={depForm.dependency_type} onChange={(e) => setDepForm({ ...depForm, dependency_type: e.target.value })} /></label>
                <button type="button" className="btn-primary" disabled={busy} onClick={() => void addDependency()}>Add dependency</button>
              </div>
            ) : null}
            {deps.length === 0 ? <EmptyState title="No dependencies recorded" description="Dependencies power the impact analysis and the missing-dependency risk rule." /> : (
              <Table headers={["From", "To", "Type", "Notes", ""]}>
                {deps.map((row) => (
                  <tr key={text(row.id)} className="hover:bg-slate-50">
                    <td className="td">{text(row.source_name)}</td>
                    <td className="td">{text(row.target_name)}</td>
                    <td className="td">{text(row.dependency_type)}</td>
                    <td className="td">{text(row.notes)}</td>
                    <td className="td">{canWrite ? <button type="button" className="text-xs text-rose-600 hover:underline" disabled={busy} onClick={() => void removeDependency(row)}>Remove</button> : null}</td>
                  </tr>
                ))}
              </Table>
            )}
          </Card>

          <div className="grid gap-4 lg:grid-cols-2">
            <Card className="p-4">
              <h2 className="mb-2 text-sm font-semibold text-ink">Critical components</h2>
              <p className="mb-3 text-xs text-slate-500">Criticality score = affected resources + 2 × affected production resources. Flagged as a single point of failure at 3 or more dependents.</p>
              {critical.length === 0 ? <p className="text-sm text-slate-500">No critical components calculated.</p> : (
                <Table headers={["Resource", "Type", "Side", "Affected", "Production", "Score", "SPOF"]}>
                  {critical.map((row) => (
                    <tr key={text(row.resource_id)}>
                      <td className="td">{text(row.resource_name)}</td>
                      <td className="td">{humanise(text(row.resource_type))}</td>
                      <td className="td">{text(row.side)}</td>
                      <td className="td">{text(row.affected_count)}</td>
                      <td className="td">{text(row.production_affected)}</td>
                      <td className="td font-semibold">{text(row.criticality_score)}</td>
                      <td className="td">{row.single_point_of_failure ? <Badge value="critical" label="SPOF" /> : "-"}</td>
                    </tr>
                  ))}
                </Table>
              )}
              {(cycles.length > 0 || missing.length > 0) ? (
                <div className="mt-3 text-xs text-slate-600">
                  {cycles.length > 0 ? <p>Dependency cycles: {text(JSON.stringify(cycles))}</p> : null}
                  {missing.length > 0 ? <p>Missing dependency links: {listText(missing)}</p> : null}
                </div>
              ) : null}
            </Card>

            <Card className="p-4">
              <h2 className="mb-2 text-sm font-semibold text-ink">Failure impact simulation</h2>
              <p className="mb-3 text-xs text-slate-500">Read-only planning estimate: if this resource failed, which dependents would be affected.</p>
              <div className="flex flex-wrap items-end gap-2">
                <label className="text-xs text-slate-600">Resource<select className="input mt-1 block" value={impactId} onChange={(e) => setImpactId(e.target.value)}><option value="">Select...</option>{items.map((r) => <option key={text(r.id)} value={String(r.id)}>{label(r)}</option>)}</select></label>
                <button type="button" className="btn-ghost" disabled={busy || !impactId} onClick={() => void simulate()}>Simulate failure</button>
              </div>
              {impact ? (
                <div className="mt-4 space-y-2 text-sm">
                  <p><span className="text-slate-500">Failed resource:</span> {text(obj(impact.failed_resource).resource_name)}</p>
                  <p><span className="text-slate-500">Impacted resources:</span> {text(impact.impact_count)} ({text(impact.production_impact_count)} production)</p>
                  <p><span className="text-slate-500">Severity estimate:</span> <Badge value={text(impact.severity_estimate)} /></p>
                  {arr<Row>(impact.impacted).length > 0 ? (
                    <ul className="list-disc pl-5 text-xs text-slate-600">
                      {arr<Row>(impact.impacted).slice(0, 12).map((item, index) => <li key={index}>{text(item.resource_name ?? item.name ?? JSON.stringify(item))}</li>)}
                    </ul>
                  ) : null}
                  <p className="text-xs text-slate-500">{text(impact.note)}</p>
                </div>
              ) : null}
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
