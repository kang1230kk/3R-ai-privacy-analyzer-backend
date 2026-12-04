# 3R Repeatability, Replicability, and Compose Verification Evidence

## Demonstrated Release Identity

- **Backend Repository:** https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend
- **Frontend Repository:** https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend (pinned tag `v2.0.0`, commit `8d248e68a4d6517080b4515f86c8eabd159d9333`)
- **Demonstrated Release Tag:** `v0.2.0` (commit `c133d5389a9551c1165b8c10b3f1a4cf40b11dc2`)
- **Docker Hub Release Image:** `st112024801/ai_privacy_analyzer:0.2.0`
- **Docker Hub Digest:** `st112024801/ai_privacy_analyzer@sha256:d2b6e31e7da355d807837f71f0b5b01013bd371721b0a8781e0e4338d3b89824`
- **Release CI Run:** https://github.com/kang1230kk/3R-ai-privacy-analyzer-backend/actions/runs/47308590823 (`test-pytest`, `test-formatting-linting`, `docker-release` all passed)
- **Input CSV:** `tests/data/sample_dirty.csv`
- **Input CSV SHA-256:** `7cdc746fbebb00c6d5ea0de94255a7de4c7dae2df71defff9eaf7ac6c57d56ed`
- **Local Environment:** WSL Ubuntu-24.04, `.venv/bin/python` (`Python 3.12.3`)

## Declared Agreement Rules

- Dictionary keys, list lengths, element order, strings, integers, booleans, and `None`/null counts must match **exactly** (missing values remain distinct from `0`).
- Derived floating-point statistics (`mean`, `std`, `median`) must satisfy:
  `abs(actual - expected) <= max(1e-9, 1e-9 * abs(expected))`

## 1. Repeatability (Local Run 1 vs. Local Run 2)

```bash
ai_privacy_analyzer --input tests/data/sample_dirty.csv > /tmp/local_run1.json
ai_privacy_analyzer --input tests/data/sample_dirty.csv > /tmp/local_run2.json
```

- **Result:** `REPEATABILITY_BYTES_EXACT: PASS` (byte-for-byte identical JSON outputs)
- **Observed step flow:** `[20, 18, 16, 14]`, `raw_rows_exposed = 0`

## 2. Replicability (Local Run 1 vs. Pulled Docker Hub `0.2.0` Image)

```bash
docker pull st112024801/ai_privacy_analyzer:0.2.0
docker run --rm -v "$PWD/tests/data:/data" st112024801/ai_privacy_analyzer:0.2.0 --input /data/sample_dirty.csv > /tmp/docker_run.json
```

- **Result:** `REPLICABILITY_STRICT_COMPARE: PASS`
- Every key, integer count (`n_rows_before=20`, `n_rows_after=14`, `total_rows_removed=6`), missing count (`score.missing_count=1`), step order, and `None` field matched exactly; all derived floats matched within `1e-9`.

## 3. End-to-End Docker Compose Verification

Verified with `compose.yaml` (`backend` built from repo + `frontend` built from `https://github.com/kang1230kk/3R-ai-privacy-analyzer-frontend.git#v2.0.0` with `BACKEND_URL=http://backend:8000`; `FRONTEND_PORT=18501` used because Windows WinNAT excluded `8476-8575` on the test host):

- `GET http://127.0.0.1:8000/health` -> `{"status":"ok"}`
- `GET http://127.0.0.1:8000/schema` -> `['drop_duplicates', 'max_missing_ratio', 'iqr_multiplier', 'min_value', 'max_value', 'target']`
- `POST http://127.0.0.1:8000/predict` (`tests/data/sample_dirty.csv`) -> HTTP `200`, `n_rows_before=20`, `n_rows_after=14`, `raw_rows_exposed=0`
- `POST http://127.0.0.1:8000/predict?iqr_multiplier=-1` -> HTTP `422`
- `GET http://127.0.0.1:18501/_stcore/health` -> `ok`
- Cross-container `frontend -> http://backend:8000` (`client.fetch_schema` & `client.send`) -> `http://backend:8000 True 6 True 5 0`
