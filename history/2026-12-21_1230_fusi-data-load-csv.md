# Switch fUSI_data_load to the new location CSV
Date: 2026-12-21 12:30 · Branch: main · Last commit: 70237e9 claude init

## Goal
Make `load_fusi_data` and `check_fusi_data` read the cleaned-up `fUSI_data_location_STORM.csv` instead of the old tsv. Drop the `prepPDI.mat` check, add a `PDI_mat` path column, and report missing files.

## Done
- `src/fonduta/fUSI_data_load.py`: reads the CSV (`DATA_LOCATION_CSV`, `csv_path`, `CSV_COLUMNS`).
- `load_fusi_data` returns 5 columns: `project`, `condition`, `anatomical_path`, `functional_path` (folder with PDI.mat), `PDI_mat` (full file path). Empty `pdi_path` gives `""` and the row is kept.
- `load_fusi_data(check=True, max_workers=32)` runs the disk check internally. It prints `Missing files (N of M entries): anatomic.mat: a, Transformation.mat: b, PDI.mat: c`, then displays the matching raw CSV rows with `csv_line` and `missing`.
- `check_fusi_data`: checks only `PDI.mat` (no prepPDI), YES/NO column renamed `PDI_mat_exists`, prints the same summary line.
- Shared code split into private helpers: `_build_table`, `_run_check`, `_print_missing_summary`, `_print_missing_rows`.
- `tests/test_fusi_data_load.py`: 6 synthetic tests. `pytest` and `ruff` installed in the venv with `uv pip install` (approved).

## Decisions
- `functional_path` stays a folder, as before. The file path is in the new `PDI_mat` column.
- Rows with empty `pdi_path` (66 of 206) are kept, not dropped, so they show up as problems.
- The check runs inside `load_fusi_data` (user accepts the slower load). `check=False` skips it.
- The module name `fUSI_data_load` (ruff N999) is left alone because renaming it would break imports.

## State
- Uncommitted (`git status --short`): M CLAUDE.md (edited by user), M src/fonduta/fUSI_data_load.py, D src/fonduta/fUSI_data_location_STORM.tsv, ?? .claude/skills/, TUT/loading_fusi_data.qmd, the new CSV, the OLD_VERSION tsv, tests/.
- 6 tests pass. `ruff` shows only N999 on this module; `ruff check src` has about 28 older issues in other files, untouched.
- TUT/*.qmd and README.md not checked for the new column, the rename or the printed summary.
- On real data: 66 of 206 entries lack PDI.mat (empty `pdi_path`); anatomic.mat and Transformation.mat are present for all.

## Next
- Commit the changes.
- Check `TUT/loading_fusi_data.qmd`, `TUT/migration_from_mat_to_niigz.qmd` and `README.md` for tsv, prepPDI, `PDI_mat` and the summary output.
- Fill in or remove the 66 empty `pdi_path` entries in the CSV.
- Decide whether `check_fusi_data` should also display raw CSV rows.
