# Frontend (Phase 11)

This folder is intentionally empty in Phase 1. The React application is created
here in Phase 11, after the API contract it consumes actually exists. Scaffolding
a UI before the endpoints exist produces screens wired to guesses, which then have
to be rewritten.

## Planned structure

```
frontend/
|-- index.html
|-- vite.config.ts          dev server + /api proxy to http://localhost:8000
|-- tsconfig.json
|-- tailwind.config.js
|-- src/
    |-- main.tsx            React entry point
    |-- App.tsx             router + layout
    |-- api/                typed API client (one module per resource)
    |-- components/         Sidebar, TopBar, StatusBadge, DataTable, KpiCard
    |-- pages/              Login, Dashboard, Projects, ProjectDetail, Evidence,
    |                       Verification, Risks, Tasks, Reports, Audit, Users, Settings
    |-- hooks/              useAuth, useProjects, useVerification
    |-- lib/                formatters, constants, role helpers
    |-- types/              shared TypeScript types mirroring API schemas
    `-- styles/             Tailwind entry stylesheet
```

## Design system (fixed now so pages stay consistent)

| Token | Value | Use |
|-------|-------|-----|
| Navy 900 | `#0B1220` | Sidebar, page background |
| Navy 800 | `#111C34` | Cards on dark surfaces |
| Blue 500 | `#2563EB` | Primary action, active nav |
| White | `#FFFFFF` | Content surface |
| Slate 500 | `#64748B` | Secondary text |
| Green 600 | `#16A34A` | PASS |
| Red 600 | `#DC2626` | FAIL / critical |
| Amber 500 | `#F59E0B` | WARNING |
| Slate 400 | `#94A3B8` | NOT VERIFIED |

Typography: Inter for UI, JetBrains Mono for values, IDs and log excerpts.
No decorative animation; state changes use colour and icon only.

## How it will run (Phase 11)

```powershell
cd frontend
npm install
npm run dev      # http://localhost:5173, proxies /api to :8000
```
