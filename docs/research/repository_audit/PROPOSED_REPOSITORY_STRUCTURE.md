# Proposed Clean Repository Structure for VeriFact (GitHub Public Release)

```text
verifact/
├── .github/                      # CI workflows (pytest, ruff, vitest, vite build)
├── .gitignore                    # Excludes .env*, *.db, .agents/, caches, build outputs
├── .env.example                  # Root environment template (placeholders only)
├── AGENTS.md                     # AI coding agent safety & research-integrity guardrails
├── ARCHITECTURE.md               # System architecture & v1.2 pipeline specification
├── DESIGN.md                     # Technical & product design specification
├── LICENSE                       # Repository license
├── MEMORY.md                     # Concise operational cheatsheet (updated for v1.2/Gate 5)
├── PRD.md                        # Product requirements document
├── README.md                     # Primary project overview, setup, and verified results summary
├── RULES.md                      # Engineering & research rules
├── TASKS.md                      # Completed milestone tracker
├── analysis/                     # Protected baseline analysis scripts & output/ figures
├── backend/
│   ├── .env.example              # Backend environment template (placeholders only)
│   ├── README.md                 # Backend setup, API, and testing guide
│   ├── pytest.ini
│   ├── requirements.txt          # Core runtime + test dependencies
│   ├── ruff.toml
│   ├── app/                      # FastAPI backend (api, core, db, evaluation, llm, metaqa, v1_1, v1_2, web_evidence)
│   ├── data/
│   │   ├── .gitkeep
│   │   └── datasets/             # Frozen canonical benchmarks & manifests (no *.db, no backups/)
│   ├── scripts/                  # Production utilities + reproducible Gate 2/4/5/v1.1/v1.2 scripts
│   └── tests/                    # Automated unit, integration, and offline research tests
├── docs/
│   ├── README.md                 # Documentation index
│   ├── architecture.md / methodology.md / limitations.md / temporal_validation_policy.md
│   ├── final_results_lock.md     # Locked baseline specification
│   ├── screenshots/              # UI screenshots
│   └── research/
│       ├── final_paper/          # PROTECTED: Final Results & Analysis DOCX, figures, scripts, manifest
│       ├── gate4/                # Gate 4 (n=440) raw outputs, metrics, figures, audit reports
│       ├── gate5/                # Gate 5 (n=110) held-out outputs & independent audit
│       ├── verifact_v1_2_final_audit/  # Frozen v1.2 release manifest & Gate 5 protocol
│       ├── verifact_v1_2/        # v1.2 validation & audit trail
│       ├── repository_audit/     # Pre-GitHub audit reports
│       └── archive/              # Historical v1.1, dataset_audit, annotation_packages (no *.db), task logs
├── experiments/                  # Protected baseline experiment config & 58baff20-* artifacts
└── frontend/
    ├── .env.example              # Frontend environment template (placeholders only)
    ├── README.md                 # Frontend setup & architecture guide
    ├── package.json
    └── src/                      # React 19 + Vite + Tailwind 4 UI (sanitized of local file:/// paths)
```

## Key Structural Improvements
1. **Clean Root Directory:** Removes `env.example` and relocates `GATE4_AUDIT_CORRECTIONS_REPORT.md` out of the repo root.
2. **Zero Local State in Git:** `.agents/`, `skills-lock.json`, `backend/=`, `backend/data/backups/` (`244` `.db` files), and all `*.db` files are excluded.
3. **Clear Research Hierarchy:** `docs/research/final_paper/`, `gate4/`, `gate5/`, and `verifact_v1_2_final_audit/` remain first-class reproducible evidence, while superseded intermediate artifacts live cleanly under `docs/research/archive/`.
