# 3R Comparison Report: Release `v0.5.0`

This report records the repeatability and replicability comparisons for Release `v0.5.0`, plus a check of the full stack in Docker Compose. Every output file named here is committed in this folder, so the comparisons can be re-run with the command in [Agreement rules](#agreement-rules).

## What was compared

| Item | Value |
| --- | --- |
| Backend commit | `41fdf42c91cc164f7b70ea0c51ba6e2d0eddbfca` (tag `v0.5.0`) |
| Release CI run | https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/actions/runs/47834692947 (`test-pytest`, `test-formatting-linting`, `docker-release` passed) |
| Docker Hub image | `st112024801/ai_privacy_analyzer:0.5.0` |
| Image digest (multi-platform index; what `docker pull` and the commands below use) | `st112024801/ai_privacy_analyzer@sha256:960ba072b5679b6421264162dd04f5e0323d7084b56e77ebe98cf8ebeb89054e` |
| Image digest for `linux/amd64` (shown on the Docker Hub Tags page) | `sha256:a2698a22279524e2f413cee6fe898fa98afa7a704f8e084f093594c12a331edf` |
| Frontend used by `compose.yaml` | Docker Hub image `st112024801/ai_privacy_analyzer_frontend:6.1.1` (index digest `sha256:e8db24e083834ee7896d834155bd88395b3b307cd8e504ea9ac49a930e646761`, `linux/amd64` digest `sha256:d29b03a0f4dd38f8aa745658c1cd15e1ed4cecf1d6a6a9aa2e31dcd43023d1ff`), published by https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend/actions/runs/47833893941 from tag `v6.1.1`, commit `2fdc09b630a156a78f6842a9a8e89865d137cac2` |
| Input | `data/messy_hospital_billing.csv` (281 data rows, 6 columns; synthetic data, see the README) |
| Input SHA-256 | `d650f8e58f86e535c7dc84a2d177dc711c8491d246d6cdc89910175ea97c0cf0` (the committed file) |
| Date of the runs | 2026-12-07 (UTC) |

### Environments

| | Local runs | Docker runs |
| --- | --- | --- |
| Operating system | Windows 11 (`Windows-11-10.0.26300`) | Linux in Docker Desktop 29.10.1 (`linux/amd64`, `Linux-7.0.14-linuxkit`) |
| Python | 3.12.13 (`.venv`, package installed with `pip install -e .`) | 3.12.16 (from the image) |
| pandas | 3.1.2 | 3.1.2 |
| numpy | 2.5.5 | 2.5.5 |

The local and Docker runs differ in operating system and Python patch version, so the replicability comparison is across two different environments.

## Agreement rules

The rules are in [`src/ai_privacy_analyzer/agreement.py`](../src/ai_privacy_analyzer/agreement.py) and tested in [`tests/unit/test_agreement.py`](../tests/unit/test_agreement.py). The first file is the reference.

- Keys, list lengths, list order, text, integers, booleans, raw values, and nulls must match exactly. A null never equals `0`.
- Only derived decimals (`mean`, `std`, `median`, `total`) may differ, by at most `max(1e-9, 1e-9 * abs(expected))`.

```bash
python -m ai_privacy_analyzer.agreement reference.json candidate.json
# prints AGREE and exits 0, or lists every mismatch and exits 1
```

The tool compares the parsed JSON, not the bytes, so differences in line endings do not count (see the note on line endings below).

## 1. Repeatability: local run 1 vs local run 2

```bash
git checkout v0.5.0
ai_privacy_analyzer --input data/messy_hospital_billing.csv > evidence/local_run1.json
ai_privacy_analyzer --input data/messy_hospital_billing.csv > evidence/local_run2.json
python -m ai_privacy_analyzer.agreement evidence/local_run1.json evidence/local_run2.json
```

Result: **`AGREE`** (exit 0). The two files are also byte-for-byte identical (same SHA-256, below).

## 2. Replicability: local run vs the Docker Hub Release image

```bash
docker pull st112024801/ai_privacy_analyzer@sha256:960ba072b5679b6421264162dd04f5e0323d7084b56e77ebe98cf8ebeb89054e
docker run --rm -v "$PWD/data:/data:ro" \
  st112024801/ai_privacy_analyzer@sha256:960ba072b5679b6421264162dd04f5e0323d7084b56e77ebe98cf8ebeb89054e \
  --input /data/messy_hospital_billing.csv > evidence/docker_run.json
python -m ai_privacy_analyzer.agreement evidence/local_run1.json evidence/docker_run.json
```

Result: **`AGREE`** (exit 0). Every count, null, and derived decimal matched; no value needed the tolerance.

### Output files

| File | SHA-256 as written | SHA-256 with `\r\n` turned into `\n` |
| --- | --- | --- |
| `local_run1.json` | `79cdc6181c12184fb9fd54081b1a88b00fe7ce95a46e0826691dc2683709b1fc` | `fe7759afb820f1eca8934f234f48f2b5b9075f46487e197e0107f843997d28da` |
| `local_run2.json` | `79cdc6181c12184fb9fd54081b1a88b00fe7ce95a46e0826691dc2683709b1fc` | `fe7759afb820f1eca8934f234f48f2b5b9075f46487e197e0107f843997d28da` |
| `docker_run.json` | `fe7759afb820f1eca8934f234f48f2b5b9075f46487e197e0107f843997d28da` | `fe7759afb820f1eca8934f234f48f2b5b9075f46487e197e0107f843997d28da` |

**Note on line endings.** On Windows, the CLI's output ends each line with `\r\n`; in the Linux container it ends each line with `\n`. That is the only difference between the local and Docker files: after turning `\r\n` into `\n`, all three files have the same SHA-256. The files are committed exactly as written (`.gitattributes` turns off line-ending conversion for `evidence/*.json` and `*.csv`), so the hashes above can be checked on any clone.

**Same output as `v0.4.0`.** All three files are byte-for-byte the same as the `v0.4.0` evidence. Between the two releases, `main` gained `POST /clean-csv` (#30), the frontend pin (#31), comments (#32), and the release changes (#33); none of them changes the cleaning steps or the CLI output.

### What the output says

All three runs give the same result:

| Step | Rows after the step |
| --- | --- |
| Raw input | 281 |
| 1. Strip spaces in text columns | 281 |
| 2. Drop duplicate rows | 231 |
| 3. Drop rows missing 4 or more values | 226 |
| 4. Drop rows with a negative `age` or `billing_amount` | 214 |

| `department` | Rows | `billing_amount` total | Mean | Median |
| --- | --- | --- | --- | --- |
| Cardiology | 43 | 1,345,803.88 | 31,297.76 | 14,769.95 |
| Neurology | 43 | 854,817.44 | 19,879.48 | 14,548.37 |
| Oncology | 47 | 2,077,502.38 | 44,202.18 | 17,076.84 |
| Orthopedics | 37 | 1,388,185.13 | 37,518.52 | 16,707.60 |
| Pediatrics | 44 | 1,607,057.10 | 36,524.02 | 19,059.37 |

No department has missing billing amounts after cleaning. `raw_rows_exposed` is `0`: the output contains no data rows.

## 3. Full stack in Docker Compose

Run from the same commit with `docker compose up --build`: the backend is built from this repo, and the frontend image `st112024801/ai_privacy_analyzer_frontend:6.1.1` is pulled from Docker Hub (`docker compose images` shows that tag with the index digest above). Port `8000` was already in use on the test computer, so a local override file, not committed, published the backend on `127.0.0.1:18000`, and `FRONTEND_PORT=18501` moved the frontend; nothing else changed.

| Check | Result |
| --- | --- |
| `GET /health` | `{"status":"ok"}` |
| `GET /schema` | required columns `department, region, age, bmi, stay_days, billing_amount` |
| `POST /predict` with the full CSV | HTTP `200`; `python -m ai_privacy_analyzer.agreement evidence/local_run1.json <response>` → `AGREE` |
| `POST /predict` with a CSV that has only `department,region` | HTTP `422`: `bad.csv: Missing required column(s): age, bmi, stay_days, billing_amount. …` |
| Frontend `GET /_stcore/health` | `ok` |
| Frontend container → `http://backend:8000` (`client.send`) | success; 214 rows after cleaning, `raw_rows_exposed = 0` |
| 正式清理 page with the full CSV | 281 → 214 rows, table and bar chart per department, step flowchart: [`compose_clean_page.png`](compose_clean_page.png) |
| 正式清理 page, 下載清理後的資料（CSV） | `messy_hospital_billing_cleaned.csv` with 214 data rows |
| 正式清理 page with the bad CSV | error message with HTTP `422`: [`compose_clean_page_422.png`](compose_clean_page_422.png) |

So the CLI, the API, and the page all give the same result for this input.

On the page, the flowchart box scrolls after 540 px. For `compose_clean_page.png` that height limit was lifted, so all five boxes (the raw input and the four steps) are visible; nothing else on the page was changed. Both screenshots are cropped below the last content.
