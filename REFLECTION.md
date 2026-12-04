# Reflections and Application Plans

## kang1230kk

### What I learned

Before this course, I usually wrote data-processing scripts directly against local CSV files in a single global Python environment, without separating the core logic from scripts, adding automated tests, or thinking about how another machine would reproduce the exact same execution. Through building `ai_privacy_analyzer`, several engineering practices became concrete habits for me: structuring a Python package with `setup.cfg` and `src/` layout, isolating Python 3.12 in a `.venv` inside WSL Ubuntu-24.04, enforcing code style and correctness with `isort`, `black`, `flake8`, `pylint`, `hadolint`, and `pytest`, and connecting a FastAPI backend container to a separate Streamlit frontend container through Docker Compose (`http://backend:8000`). I also learned how Git `.githooks/pre-push` and GitHub Actions CI can act as deterministic guardrails so that even AI-assisted updates cannot accidentally push untested code or push directly to `main`.

One concrete problem I hit during this project was an environment and packaging mismatch: Windows only had Python 3.11 installed while the course requirement specifies Python 3.12 in an active `venv`, and `pytest` 9.x initially failed with `unexpected value continuation` because the template's `setup.cfg` indented keys under `[options.extras_require]`. I solved the environment issue by setting up the project `.venv` with Python 3.12.3 inside WSL Ubuntu-24.04 while keeping LF line endings consistent across Windows and WSL (`core.autocrlf false`), and fixed `setup.cfg` indentation so both `setuptools` and `pytest` parsed cleanly.

To me, the three Rs now have clear operational boundaries in data pipelines:
- **Repeatability:** Running `ai_privacy_analyzer --input tests/data/sample_dirty.csv` twice in the same WSL Python 3.12 `.venv` at the same commit produces byte-for-byte identical JSON step counts (`20 -> 18 -> 16 -> 14`) and summary statistics.
- **Replicability:** Pulling our published `st112024801/ai_privacy_analyzer:0.2.0` image from Docker Hub and running it inside a Linux container against the exact same `sample_dirty.csv` produces matching counts, exact null preservation (`missing_count = 1`), and derived means agreeing within `1e-9`.
- **Reproducibility:** An independent re-implementation of our 4-step deterministic cleaning rules using different libraries or freshly simulated data should arrive at consistent statistical behavior, though our project focuses on verifying repeatability and replicability.

### My plan for applying it

I plan to apply this framework to my upcoming **graduate research / data-analysis workflow**, where sensitive tabular datasets cannot be shared directly with external AI assistants or collaborators while cleaning rules are being developed.

My first three concrete steps:
1. **Package the preprocessing pipeline:** Move my analysis preprocessing scripts into a `src/`-layout Python 3.12 package inside an isolated `.venv` with pinned `requirements.txt` and `.env.example` configuration hygiene, keeping raw data strictly outside the Git repository.
2. **Write boundary and null-preservation tests:** Add `pytest` unit tests (with synthetic fixtures and `pytest.approx`) verifying that missing values remain `None`/`NaN` rather than silently becoming `0`, and add GitHub Actions CI plus a `pre-push` hook.
3. **Containerize for advisor and lab review:** Package the pipeline in Docker and share a pinned Compose configuration with my advisor or labmates so they can inspect cleaned summaries and visual flowcharts on `localhost` without manually debugging Python dependencies.

**Timeline and success criteria:** I will complete Step 1 and Step 2 within two weeks of starting my next research project, and Step 3 before the first lab progress meeting. It will count as working when a clean clone passes `make test-all` in CI, runs via `docker compose up --build` on a labmate's computer, and matches local CLI outputs on shared synthetic test data.

---

## chenhuacho

### What I learned

This course changed how I think about collaborative data-science code. Previously, I treated cleaning scripts as one-off notebooks and rarely wrote tests for invalid inputs or reviewed a teammate's code line by line. While working on this project, I learned how feature branches, descriptive commits, Pull Requests, and substantive code reviews catch real edge cases before code reaches `main`. Reviewing `kang1230kk`'s PR #1 taught me to check whether validation paths (`np.isinf`) and all-missing columns (`NaN` returning `None` instead of `0`) are actually backed by tests, and authoring PR #2 taught me how one core Python function (`clean_private_csv`) can power both a Click CLI and a FastAPI service (`/health`, `/schema`, `/predict` with HTTP `422` validation errors) without duplicating logic.

A concrete technical problem I encountered while building PR #2 was `pylint` failing with `too-many-positional-arguments` and `duplicate-code` across `ai_privacy_analyzer.py`, `api.py`, and the CLI script when all six cleaning parameters (`drop_duplicates`, `max_missing_ratio`, `iqr_multiplier`, `min_value`, `max_value`, `target`) were passed separately. Solving this by introducing an immutable `CleaningConfig` dataclass (consumed via FastAPI `Depends()` and unpacked in the CLI) both eliminated the duplication and pushed our `pylint src` score back to `10.00/10`, while keeping `GET /schema` as the single source of truth for the Streamlit frontend's sliders and numeric bounds.

For me, the three Rs distinguish what kind of confidence a check gives us:
- **Repeatability** means running the deterministic `clean_private_csv` pipeline twice on `sample_dirty.csv` in the same local environment yields identical flowchart counts and preserved missing counts.
- **Replicability** means running the exact same code and `sample_dirty.csv` inside the tagged Docker Hub Release (`st112024801/ai_privacy_analyzer:0.2.0`) matches our local CLI output within declared tolerances (`1e-9` for derived floats, exact equality for integers and `None`).
- **Reproducibility** is the broader scientific question of whether an independent team writing their own pipeline on new data reaches compatible findings, which relies on clearly documenting our cleaning rules and parameter definitions.

### My plan for applying it

I plan to apply this engineering workflow to my **future statistical modeling and lab/internship data-cleaning projects**, especially when collaborating with teammates on shared preprocessing pipelines.

My first three concrete steps:
1. **Separate core processing from UI/notebooks:** Put every reusable cleaning and validation step into an installable Python package with explicit `ValueError` checks and a CLI entry point before building any dashboard or notebook on top of it.
2. **Require PRs and automated CI checks:** Use feature branches, `.githooks/pre-push`, and GitHub Actions (`pytest` + `black` + `flake8` + `pylint`) so every change—including AI-assisted edits—is verified against synthetic tests before review and merge.
3. **Ship versioned Docker releases with Compose:** Tag verified releases (`v0.1.0`, `v0.2.0`) to push reproducible Docker images and wire frontend/backend services via `compose.yaml` using service names (`http://backend:8000`) instead of hardcoded `localhost`.

**Timeline and success criteria:** I will set up this template on my next team data project during the first week of work and enforce PR reviews from the first feature branch onward. Success will be shown by green CI runs on every PR, at least 60%+ unit test coverage on core validation logic, and another teammate successfully pulling and running the tagged Docker image on their machine with matching outputs.
