# 3R AI Privacy Analyzer (Backend)

A Python package, command-line tool, and FastAPI service that clean a hospital billing CSV and summarise billing per department. A Streamlit frontend ([3R-ai-privacy-analyzer-frontend](https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend)) uploads the CSV and shows the results. The cleaning steps are designed in the frontend's studio with an AI assistant that never sees the data, then committed to this package through a reviewed pull request.

## Group Members

- `kang1230kk`
- `chenhuacho`

## Showcase Evidence & Navigation

| Requirement | Link / Reference |
| --- | --- |
| **Backend Repository** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend |
| **Frontend Repository & Image (pinned `6.1.1`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend (tag `v6.1.1`, commit `2fdc09b630a156a78f6842a9a8e89865d137cac2`); `compose.yaml` runs its Docker Hub image `st112024801/ai_privacy_analyzer_frontend:6.1.1` (https://hub.docker.com/r/st112024801/ai_privacy_analyzer_frontend/tags; index digest `sha256:e8db24e083834ee7896d834155bd88395b3b307cd8e504ea9ac49a930e646761`, `linux/amd64` digest `sha256:d29b03a0f4dd38f8aa745658c1cd15e1ed4cecf1d6a6a9aa2e31dcd43023d1ff`), published by https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend/actions/runs/47833893941 |
| **Demonstrated Release (`v0.5.0`)** | tag `v0.5.0` at commit `41fdf42c91cc164f7b70ea0c51ba6e2d0eddbfca` |
| **Docker Hub Image & Tags** | https://hub.docker.com/r/st112024801/ai_privacy_analyzer/tags (`0.5.0`, `latest`; index digest `sha256:960ba072b5679b6421264162dd04f5e0323d7084b56e77ebe98cf8ebeb89054e`, `linux/amd64` digest `sha256:a2698a22279524e2f413cee6fe898fa98afa7a704f8e084f093594c12a331edf`) |
| **Release CI Run (`v0.5.0`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/actions/runs/47834692947 |
| **PR #1 (`kang1230kk` authored, `chenhuacho` reviewed, changes requested then approved)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/1 |
| **PR #2 (`chenhuacho` authored, `kang1230kk` reviewed, changes requested then approved)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/2 |
| **PR #3 (`REFLECTION.md`)** | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/3 |
| **Hospital billing pipeline PRs (`kang1230kk` authored, `chenhuacho` reviewed)** | backend [#22](https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/22) (dataset), [#23](https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/23) (cleaning steps in the package), [#24](https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/24) (`/export`), [#26](https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/26) (release 0.4.0), [#27](https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/pull/27) (fix from the #24 review); frontend [#1](https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend/pull/1)–[#5](https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend/pull/5) |
| **3R Repeatability & Replicability Report (`v0.5.0`)** | [evidence/3r_comparison_report.md](evidence/3r_comparison_report.md): local run vs local run and local run vs the `0.5.0` image both `AGREE` |
| **Reflections & Application Plans** | [REFLECTION.md](REFLECTION.md) |

## Use Case

Hospital finance analysts export billing records every month, but the exports contain duplicate entries, stray spaces, missing values, and negative or extreme amounts. This tool cleans the export and summarises billing per department, so analysts can trust the data before they compare department costs or prepare a budget report.

**Question:** after removing invalid records, how much does each department bill in total and on average?

## Dataset

- **`data/messy_hospital_billing.csv`** (281 rows, 6 columns): synthetic (fake) data created by the project team to imitate a hospital billing export, with deliberate dirty values. It contains no real patients or hospital records. The instructor approved using fake data for this project. Because the team created it, no third-party licence applies.
- **`tests/data/hospital_sample.csv`**: the first 50 data rows of that file, unchanged, used by the tests. It contains every kind of dirty value in the full file.

### Input columns

The CSV must have exactly these six columns, in any order:

| Column | Type | Meaning |
| --- | --- | --- |
| `department` | text | Hospital department, for example `Cardiology` |
| `region` | text | Region of the patient, for example `North` |
| `age` | number | Patient age in years |
| `bmi` | number | Body mass index |
| `stay_days` | number | Length of stay in days |
| `billing_amount` | number | Amount billed for the stay |

Empty cells are allowed in every column and are treated as missing values.

### Rejected input

These inputs raise `ValueError` in the package, exit with an error in the CLI, and return HTTP `422` from the API, with a message that names the problem:

- a file that is empty or is not a readable CSV, or a header with no data rows;
- a missing required column, or a column that is not in the table above;
- text, `true`/`false`, or infinite values in a number column (the message gives the first bad value and its data row);
- a cleaning step that fails on the input (the message names the step).

## Cleaning Steps

`clean_private_csv(source)` in `src/ai_privacy_analyzer/ai_privacy_analyzer.py` is the one processing function: the CLI and `POST /predict` both call it, so they return the same output. It validates the CSV against `src/ai_privacy_analyzer/dataset.py`, then runs the steps in `src/ai_privacy_analyzer/pipeline_steps.py` in order.

Both files are generated from `clean_data.pipeline.json`, the pipeline designed in the studio; do not edit them by hand. To change the pipeline:

1. Design the steps in the studio on a CSV (`POST /execute` accepts any CSV).
2. Finalise them: `POST /export` checks the steps on that CSV, takes the expected columns from it, and returns the new `clean_data.pipeline.json`, `dataset.py`, and `pipeline_steps.py`. (Or edit the JSON and run `make render`.)
3. Open a pull request with those files. If the output changes, run `make update-expected` and include `tests/data/hospital_sample_expected.json`.

CI checks that the generated files match the JSON, and that the package cleans the sample CSV exactly like the studio (`tests/integration/test_pipeline_consistency.py`).

1. **Strip spaces in text columns.** Values that become empty are treated as missing.
2. **Drop duplicate rows** that are identical in every column, keeping the first. Because step 1 runs first, rows that differ only by spaces count as duplicates.
3. **Drop rows missing 4 or more values.** Rows missing 3 or fewer values are kept, with their missing values still missing.
4. **Drop rows with a negative `age` or `billing_amount`.** Rows where these values are missing are kept.

Dirty values that these steps clean are not errors; the input is rejected only for the reasons listed above. Extreme but positive billing amounts are kept, because no step removes outliers.

## Output

The CLI prints, and `POST /predict` returns, one JSON object. It never contains raw rows (`raw_rows_exposed` is `0`). To get the cleaned rows themselves, use `POST /clean-csv` (see below).

- **`group_summary`**: the result table. One row per department (sorted by name) with `n_rows`, and for `billing_amount`: `count`, `missing_count`, `total`, `mean`, `median`, `min`, `max`. A department whose amounts are all missing gets `null` for the statistics, not `0`.
- **`flowchart_steps`**: one record per step (the raw input first) with `rows_before`, `rows_removed`, `rows_after`, `missing_cells_after`, column statistics after the step, and the step's title, description, and code.
- **`before_summary`** and **`after_summary`**: `count`, `missing_count`, `mean`, `std`, and `median` for each number column, before and after cleaning.
- **`metadata`**: row counts before and after cleaning, and the missing values per column after cleaning.
- **`dataset`**: the expected columns, as in the table above.

### Agreement rules for comparing outputs

`src/ai_privacy_analyzer/agreement.py` compares two outputs, for example two local runs or a local run and a Docker run. Keys, counts, list order, text, raw values, and nulls must match exactly, and a null never equals `0`. Only derived decimals (`mean`, `std`, `median`, `total`) may differ, by at most `max(1e-9, 1e-9 * abs(expected))`. The tests use these rules to compare the CLI output with `tests/data/hospital_sample_expected.json`. To compare two saved outputs:

```bash
python -m ai_privacy_analyzer.agreement reference.json candidate.json
```

It prints `AGREE` and exits `0`, prints every mismatch and exits `1`, or exits `2` if a file cannot be read.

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
ai_privacy_analyzer --input tests/data/hospital_sample.csv
```

Copy `.env.example` to `.env` if overriding local environment settings (never commit `.env`).

## FastAPI Service & Swagger UI

```bash
uvicorn ai_privacy_analyzer.api:app --port 8000
```

- `GET /health` -> `{"status": "ok"}`
- `POST /predict` -> takes an uploaded CSV (`file`), calls `clean_private_csv`, and returns the output described above; HTTP `422` on invalid input.
- `POST /clean-csv` -> takes the same uploaded CSV (`file`), runs the same steps as `/predict`, and returns the cleaned rows as a CSV download (`<name>_cleaned.csv`); HTTP `422` on invalid input. Unlike `/predict`, this response contains data rows. It is only for the person who uploaded the file (the 正式清理 page's download button); the AI assistant never calls it.
- `GET /schema` -> the expected columns, the cleaning steps (`pipeline_steps`: title, description, and source code of each step, no data), and the step catalog for the studio. `parameters` is an empty list, kept so that frontends up to `v5.3.2` can still read the response.
- `POST /execute` -> used only by the studio to try out cleaning steps and data commands before they are committed to `pipeline_steps.py`. It is not part of the cleaning path.
- `POST /export` -> takes the studio's CSV (`file`), `pipeline` (JSON), `group_column`, and `value_column`; returns the three generated files as `{"files": [{"path", "content"}]}`. It returns code and column names only, never data rows; HTTP `422` if a step fails on the CSV or a column is wrong.
- Interactive Swagger UI: `http://127.0.0.1:8000/docs`

## Docker & Docker Compose

```bash
docker build -t ai_privacy_analyzer .
docker run --rm -v "$PWD/tests/data:/data" ai_privacy_analyzer --input /data/hospital_sample.csv
docker compose up --build
```

`docker compose up --build` builds the backend from this folder and pulls the frontend image `st112024801/ai_privacy_analyzer_frontend:6.1.1` from Docker Hub. The frontend's CI publishes that image from its tag `v6.1.1`, so Compose no longer builds the frontend from GitHub.

The Docker Hub images up to `0.3.0` still contain the earlier, parameter-based pipeline; `0.4.0` and later contain these cleaning steps.

Inside Compose, the frontend calls the backend over `BACKEND_URL=http://backend:8000`. The 正式清理 page needs nothing else. The studio's AI assistant and its 定稿並開 PR button also need the host bridge (`python ai_bridge.py` from the frontend repo) and the same `AI_BRIDGE_TOKEN` in `.env`; see the frontend README. If Windows WinNAT reserves port `8501`, run `FRONTEND_PORT=18501 docker compose up --build` and open `http://127.0.0.1:18501`.

## Running Tests & Quality Checks

```bash
make test-all
```
