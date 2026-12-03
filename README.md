# 3R AI Privacy Analyzer (Backend)

A privacy-preserving CSV statistical analysis package, CLI, and FastAPI gateway designed so external AI CLI tools (Claude, Codex, Gemini CLI) can assist with modeling and interpretation **without ever seeing raw data rows, fitted values, or residuals**.

## Group Members

- `kang1230kk`
- `chenhuacho`

## Repositories & Links

- **Backend repo:** https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend
- **Frontend repo:** https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend (pinned release: `v1.0.0`)
- **Docker Hub image:** `st112024801/ai_privacy_analyzer`
- **PR #1 (Core Engine, CLI, Tests, CI):** https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/1 (merged at `0b27f29`)

## Use Case & Data Source

- **Who uses it & why:** Analysts and researchers who want AI assistance interpreting descriptive statistics and linear models on sensitive tabular datasets while isolating raw records inside a local package/container boundary.
- **Primary sample dataset:** `data/insurance.csv` (1,338 synthetic educational rows from Brett Lantz's *Machine Learning with R* public dataset: `age`, `sex`, `bmi`, `children`, `smoker`, `region`, `charges`; `tests/data/insurance_sample.csv` keeps 25 rows for integration tests).
- **Generic CSV support:** Any valid tabular CSV with at least 2 columns, 5 rows, and 1 numeric column is supported.

## Privacy Design

`analyze_private_csv(source, target=None, group_by=None)` enforces deterministic privacy isolation:

1. **Input Validation:** Rejects empty/malformed CSVs, insufficient rows/columns, infinite values, and invalid target/group columns with `ValueError`. Preserves missing values (`NaN` is never replaced with `0`).
2. **Safe Metadata (`metadata`):** Reports row count, column count, column roles (`numeric`/`categorical`), missing counts, and unique value counts with `raw_rows_exposed = 0`.
3. **Allowlisted Functions:**
   - `numeric_summary`: `count`, `missing_count`, `mean`, `std`, `median` per numeric column.
   - `group_summary`: deterministic per-group `count` and `mean`/`std` for a low-cardinality categorical column.
   - `linear_regression`: aggregate OLS `intercept`, `coefficients`, `r_squared`, and `rmse` only — **fitted values ($\hat{y}$) and residuals ($e$) are intentionally excluded**.

## Local Setup & CLI Usage (Python 3.12 in WSL)

```bash
python3.12 -m venv .venv
source .venv/bin/activate
make install-dev
ai_privacy_analyzer --input tests/data/insurance_sample.csv
```

Copy `.env.example` to `.env` if overriding local environment settings (never commit `.env`).

## FastAPI Service & Swagger UI

```bash
uvicorn ai_privacy_analyzer.api:app --port 8000
```

- `GET /health` -> `{"status": "ok"}`
- `POST /predict` -> accepts uploaded CSV (`file`) plus optional `target` and `group_by` query parameters; returns HTTP `422` on invalid input.
- Interactive Swagger UI: `http://127.0.0.1:8000/docs`

## Docker & Docker Compose

Run the CLI directly from the Docker image:

```bash
docker run --rm -v "$PWD/tests/data:/data" st112024801/ai_privacy_analyzer:0.2.0 --input /data/insurance_sample.csv
```

Start both backend (`http://127.0.0.1:8000`) and frontend (`http://127.0.0.1:8501`) with one command:

```bash
docker compose up --build
```

Inside the Compose network, the frontend container calls the backend via `BACKEND_URL=http://backend:8000`.

## Running Tests & Quality Checks

```bash
make test-all
```
