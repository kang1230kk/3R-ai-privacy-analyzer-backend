# 3R AI Privacy Analyzer (Backend)

A **blind, deterministic CSV data cleaning package, CLI, and FastAPI gateway**. External AI tools (Claude, Codex, Gemini CLI) can develop, test (using synthetic fixtures), and push package updates—while **real CSV files and cleaning outputs stay physically isolated** so only the human operator sees real results, inspects each cleaning step, and tunes parameters via interactive Streamlit sliders and an SVG flowchart.

## Group Members

- `kang1230kk`
- `chenhuacho`

## Showcase Evidence & Navigation

| Requirement | Link / Reference |
| --- | --- |
| **Backend Repository** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend |
| **Frontend Repository (pinned `v2.0.0`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend (tag `v2.0.0`, commit `8d248e6`) |
| **Tagged Release (`v0.2.0`)** | `v0.2.0` at commit `c133d5389a9551c1165b8c10b3f1a4cf40b11dc2` |
| **Docker Hub Image & Tags** | https://hub.docker.com/r/st112024801/ai_privacy_analyzer/tags (`0.2.0`, `latest`) |
| **Release CI Run (`v0.2.0`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/actions/runs/47308590823 |
| **PR #1 (`kang1230kk` authored, `chenhuacho` reviewed)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/1 |
| **PR #2 (`chenhuacho` authored, `kang1230kk` reviewed)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/2 |
| **PR #3 (`REFLECTION.md`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/3 |
| **3R Repeatability & Replicability Report** | [evidence/3r_comparison_report.md](evidence/3r_comparison_report.md) |
| **Reflections & Application Plans** | [REFLECTION.md](REFLECTION.md) |

## Use Case & Data Isolation Model

- **Who uses it & why:** Analysts working with sensitive tabular CSVs who iterate on data cleaning rules with an AI coding assistant without ever exposing real records or cleaning outputs to the AI.
- **Physical Data Isolation:** Real private CSVs stay outside the repo / AI workspace and are uploaded only by the human operator through the local Streamlit frontend (`http://127.0.0.1:8501`) into the backend container. Committed test fixtures (`tests/data/sample_dirty.csv` and `tests/data/insurance_sample.csv`) are purely synthetic/public.
- **Generic CSV Support:** Any valid tabular CSV with at least 2 columns, 5 rows, and 1 numeric column is supported.

## Deterministic 4-Step Cleaning Pipeline

`clean_private_csv(...)` runs four deterministic steps and preserves missing values (`NaN`/`None` are never converted to `0`):

1. **1. Raw Input:** Validates CSV format, structure (`>= 2` columns, `>= 5` rows, `>= 1` numeric column, no `inf`/`-inf`), and parameter bounds (`ValueError` -> HTTP `422`).
2. **2. Deduplication (`drop_duplicates`):** Removes exact duplicate rows.
3. **3. Missing-Ratio Filter (`max_missing_ratio`):** Drops rows whose missing-column fraction exceeds the threshold while preserving remaining nulls intact.
4. **4. Outlier & Range Filter (`iqr_multiplier`, `min_value`, `max_value`, `target`):** Filters extreme non-null target values using `[Q1 - k*IQR, Q3 + k*IQR]` intersected with optional bounds, keeping null target rows intact.

Every step records `rows_before`, `rows_removed`, `rows_after`, `missing_cells_after`, and `step_summary` for human inspection and SVG flowchart rendering, with `raw_rows_exposed = 0`.

## Hard Push Guardrails (for AI & Human Developers)

Instead of relying on soft prompt instructions, repository rules are enforced deterministically:

- **`.githooks/pre-push`** (enable via `make install-hooks`): blocks direct pushes to `main` and runs `make test-all` (`isort`, `black`, `flake8`, `pylint src`, `hadolint`, `pytest`) before any push succeeds.
- **GitHub Actions CI**: runs `test-pytest` and `test-formatting-linting` on every push and PR; `docker-release` publishes to Docker Hub only on `v*` tags after all checks pass.

## Local Setup & CLI Usage (Python 3.12 in WSL)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
make install-dev
make install-hooks
ai_privacy_analyzer --input tests/data/sample_dirty.csv
```

Copy `.env.example` to `.env` if overriding local environment settings (never commit `.env`).

## FastAPI Service & Swagger UI

```bash
uvicorn ai_privacy_analyzer.api:app --port 8000
```

- `GET /health` -> `{"status": "ok"}`
- `GET /schema` -> dynamic parameter schema consumed by the Streamlit frontend (`drop_duplicates`, `max_missing_ratio`, `iqr_multiplier`, `min_value`, `max_value`, `target`)
- `POST /predict` -> accepts uploaded CSV (`file`) plus cleaning parameters; returns HTTP `422` on invalid CSVs or parameters.
- Interactive Swagger UI: `http://127.0.0.1:8000/docs`

## Docker & Docker Compose

```bash
docker run --rm -v "$PWD/tests/data:/data" st112024801/ai_privacy_analyzer:0.2.0 --input /data/sample_dirty.csv
docker compose up --build
```

Inside Compose, the frontend (`#v2.0.0`) calls the backend over `BACKEND_URL=http://backend:8000`. If Windows WinNAT reserves port `8501`, run `FRONTEND_PORT=18501 docker compose up --build` and open `http://127.0.0.1:18501`.

## Running Tests & Quality Checks

```bash
make test-all
```
