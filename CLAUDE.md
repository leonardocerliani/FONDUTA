# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# FONDUTA

Python package `fonduta` (import `fonduta`) for functional ultrasound imaging (fUSI) analysis:
- conversion from `.mat` to compressed NIfTI (`.nii.gz`)
- transformation from native acquisition space to the Allen atlas, and back
- voxelwise image analysis (e.g. GLM)
- visualization (`pqnii.py`)

## Scope
- Python is the maintained code: `src/fonduta/`.
- `MATLAB/` is the legacy toolbox. Don't scan or explore it. Open only the specific files I point you to, and edit them only when I ask.
- `sample_data/` is example data. Never modify it.
- `TUT/` holds tutorials and documentation. Propose edits and ask before rewriting a whole `.qmd`. Keep `README.md` consistent with `TUT/`.
- `TUT/AI_generated/` is machine-written. Don't treat it as authoritative.

## Layout
- `src/fonduta/`: the package
- New functions go in the matching subpackage (`mat_2_nifti`, `transformations` or `shared`), plus one import line in that subpackage's `__init__.py`.
- `README.md`: will become the reference point for everything in `TUT/`
- `requirements.txt`, `pyproject.toml`: dependencies and package config

## Environment
- Python >=3.14, managed with `uv`. Always use the virtual environment: `source .venv_fonduta/bin/activate` before running Python or other tools.
- Dependencies are already installed and `fonduta` is installed in editable mode. Don't install anything on your own. If a package seems missing, tell me first; if I approve, use `uv pip install`.
- Tests: no test suite yet. Planned layout: `tests/` run with `pytest` (config in `pyproject.toml`). Whenever you create a new function or change the behavior of an existing one, suggest a test for it (don't write it unless I agree), using small synthetic arrays instead of files from `sample_data/`.
- Linting: `ruff` is configured in `pyproject.toml` (`ruff check src`). Don't reformat code you aren't otherwise changing.
- I render tutorials myself. Never run `quarto render` unless I ask.
- New tutorials start from `TUT/_TUT_template.qmd`. Their setup cells hardcode `root_dir`; keep that pattern.
- Human-authored tutorials (e.g. `TUT/migration_from_mat_to_niigz.qmd`) take precedence over their `TUT/AI_generated/` counterparts.

## Working with data
- Never put the contents of large files (`.mat`, `.nii.gz`) into the conversation, and don't open them with the file-reading tool.
- Inspect them with Python in the venv instead: nibabel for NIfTI, `mat-io` (`import matio`), `scipy` or `h5py` for `.mat` (`matio` as preferred reader). Print only headers, shapes, dtypes, affines and summary statistics, never the data arrays.
- Do not read anything under `.venv_fonduta/`.
- `src/fonduta/fUSI_data_location_STORM.csv` holds absolute lab-server data paths (e.g. `/data06/...`) that won't resolve on other machines. Don't modify it without my permission, and read only its first 10 lines unless I ask for more.

## Conventions
- Don't edit generated files: `src/fonduta.egg-info/`, `__pycache__/`.

## Session history
- `history/` holds one summary per working session (`YYYY-MM-DD_HHMM_topic.md`). At the start of a session, read only the most recent file, and older ones only if I ask.