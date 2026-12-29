import { NavLink, useParams } from "react-router-dom";

const TABS = [
  { to: "", label: "Overview" },
  { to: "evidence", label: "Evidence" },
  { to: "verifications", label: "Verification" },
  { to: "configurations", label: "Configurations" },
  { to: "drifts", label: "Drift" },
  { to: "risks", label: "Risks" },
  { to: "remediation", label: "Remediation" },
  { to: "readiness", label: "Readiness" },
  { to: "infrastructure", label: "Infrastructure" },
  { to: "migration-risk", label: "Migration risk" },
  { to: "cutover", label: "Cutover & rollback" },
  { to: "backups", label: "Backups" },
  { to: "monitoring", label: "Monitoring & DR" },
  { to: "incidents", label: "Incidents" },
  { to: "audit", label: "Audit" },
  { to: "reports", label: "Reports" },
];

export default function ProjectNav() {
  const { id } = useParams();
  return (
    <div className="mb-5 overflow-x-auto border-b border-slate-200">
      <nav className="-mb-px flex min-w-max gap-1">
        {TABS.map((tab) => (
          <NavLink
            key={tab.label}
            end={tab.to === ""}
            to={tab.to === "" ? `/projects/${id}` : `/projects/${id}/${tab.to}`}
            className={({ isActive }) =>
              isActive
                ? "whitespace-nowrap border-b-2 border-brand-600 px-3 py-2 text-sm font-medium text-brand-700"
                : "whitespace-nowrap border-b-2 border-transparent px-3 py-2 text-sm text-slate-500 hover:border-slate-300 hover:text-ink"
            }
          >
            {tab.label}
          </NavLink>
        ))}
      </nav>
    </div>
  );
}
