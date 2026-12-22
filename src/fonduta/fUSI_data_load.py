import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from IPython.display import display

# src/fonduta/fUSI_data_load.py -> src/fonduta/fUSI_data_location_STORM.csv
DATA_LOCATION_CSV = Path(__file__).resolve().parent / "fUSI_data_location_STORM.csv"

# Columns of the original csv
CSV_COLUMNS = [
    "project",
    "condition",
    "subject_id",
    "session_id",
    "func_run_id",
    "pdi_path",
    "anatomical_path",
    "func_root",
]

# Columns of the DataFrame returned by `load_fusi_data`
OUTPUT_COLUMNS = ["project", "condition", "anatomical_path", "functional_path", "PDI_mat"]

# Files that must be present in each folder (checked by `check_fusi_data`):
# {path column: {name of the output column: file name}}
REQUIRED_FILES = {
    "anatomical_path": {
        "anatomic_mat": "anatomic.mat",
        "Transformation_mat": "Transformation.mat",
    },
    "functional_path": {
        "PDI_mat_exists": "PDI.mat",
    },
}


def _read_csv(csv_path: Path) -> pd.DataFrame:
    """Read the location csv as strings (no automatic NaN conversion)."""
    df = pd.read_csv(csv_path, dtype=str, keep_default_na=False)
    missing = [c for c in CSV_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"{csv_path} is missing the columns: {missing}")
    return df


def load_fusi_data(
    project: str | None = None,
    csv_path: str | Path = DATA_LOCATION_CSV,
    check: bool = True,
    max_workers: int = 32,
) -> pd.DataFrame:
    """Load the anatomical and functional paths of the fUSI sessions.

    **Parameters**

    - `project` : `str`, optional.
      Project name (`project` column of the csv), e.g. `"fUSIEmotionalContagion"`.
      If `None` (default), all the projects are loaded.
    - `csv_path` : `str` or `Path`, optional.
      Location csv. Default: `src/fonduta/fUSI_data_location_STORM.csv`.
    - `check` : `bool`, optional.
      If `True` (default), run the same check as `check_fusi_data` on the loaded
      rows, print how many `anatomic.mat`, `Transformation.mat` and `PDI.mat`
      are missing and display the corresponding rows of the csv (with their
      `csv_line` and the `missing` files). This lists the folders on disk, so it is slower (on network
      drives) and needs the data drives mounted. Use `check=False` to skip it.
    - `max_workers` : `int`, optional.
      Number of parallel threads used by the check. Default: 32.

    **Returns**

    `pandas.DataFrame` with one row per csv row and 5 columns:
    `project`, `condition`, `anatomical_path` (these three are identical to the
    csv), `functional_path`, the folder containing `PDI.mat`, and `PDI_mat`, the
    full path of the PDI file (`functional_path` + file name from `pdi_path`).
    `functional_path` is built as
    `/{func_root}/{project}/Data_analysis/{subject_id}/{session_id}/{func_run_id}/{dirname(pdi_path)}`.

    `func_root` is stored in the csv without a leading slash (e.g. `data06`),
    so it is taken relative to the filesystem root: `/data06/...`.
    If `pdi_path` is empty in the csv, `functional_path` and `PDI_mat` are `""`.

    **Example**

    ```python
    from fonduta.fUSI_data_load import load_fusi_data

    data_all = load_fusi_data()
    data_contagion = load_fusi_data(project="fUSIEmotionalContagion")
    ```
    """
    full = _build_table(Path(csv_path), project)
    if check:
        report = _run_check(full, max_workers)
        _print_missing_summary(report)
        _print_missing_rows(full, report)
    return full[OUTPUT_COLUMNS].reset_index(drop=True)


def _build_table(csv_path: Path, project: str | None) -> pd.DataFrame:
    """Read the csv and add `functional_path` and `PDI_mat` (no check on disk).

    Keeps all the csv columns and the csv row index (csv line = index + 2).
    """
    df = _read_csv(csv_path)

    if project is not None:
        available = sorted(df["project"].unique())
        if project not in available:
            raise ValueError(f"Unknown project {project!r}. Available: {available}")
        df = df[df["project"] == project]

    functional_path = [
        str(
            Path("/")
            / row.func_root
            / row.project
            / "Data_analysis"
            / row.subject_id
            / row.session_id
            / row.func_run_id
            / Path(row.pdi_path).parent
        )
        if row.pdi_path
        else ""
        for row in df.itertuples(index=False)
    ]
    PDI_mat = [
        str(Path(folder) / Path(row.pdi_path).name) if folder else ""
        for folder, row in zip(functional_path, df.itertuples(index=False))
    ]
    df = df.assign(functional_path=functional_path, PDI_mat=PDI_mat)

    return df


def _list_folders(folders: list[str], max_workers: int) -> dict[str, set[str] | None]:
    """List the content of each folder once, in parallel.

    Returns `{folder: set of file names}`, or `{folder: None}` if the folder
    cannot be read (missing, not a directory, or empty string).
    """

    def ls(folder: str) -> set[str] | None:
        if not folder:
            return None
        try:
            return set(os.listdir(folder))
        except OSError:
            return None

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return dict(zip(folders, pool.map(ls, folders)))


def _run_check(data: pd.DataFrame, max_workers: int) -> pd.DataFrame:
    """Build the YES/NO report for the rows of `data` (output of `_build_table`)."""
    path_columns = list(REQUIRED_FILES)
    folders = sorted(set(data["anatomical_path"]) | set(data["functional_path"]))
    listing = _list_folders(folders, max_workers)

    def yes_no(flag: bool) -> str:
        return "YES" if flag else "NO"

    report = pd.DataFrame({"project": data["project"]})
    for path_column in path_columns:
        report[path_column] = data[path_column]
        report[f"{path_column}_exists"] = [
            yes_no(listing[folder] is not None) for folder in data[path_column]
        ]
        for out_column, file_name in REQUIRED_FILES[path_column].items():
            report[out_column] = [
                yes_no(listing[folder] is not None and file_name in listing[folder])
                for folder in data[path_column]
            ]
    return report


def _print_missing_summary(report: pd.DataFrame) -> None:
    """Print how many of the three required .mat files are missing."""
    missing = {
        "anatomic.mat": (report["anatomic_mat"] == "NO").sum(),
        "Transformation.mat": (report["Transformation_mat"] == "NO").sum(),
        "PDI.mat": (report["PDI_mat_exists"] == "NO").sum(),
    }
    n_bad = int((report[["anatomic_mat", "Transformation_mat", "PDI_mat_exists"]] == "NO").any(axis=1).sum())
    print(f"Missing files ({n_bad} of {len(report)} entries): "
          + ", ".join(f"{name}: {count}" for name, count in missing.items()))


def _print_missing_rows(full: pd.DataFrame, report: pd.DataFrame) -> None:
    """Display the rows of the csv that have at least one missing file.

    Adds `csv_line` (line number in the csv file, header = line 1) and `missing`
    (which of the three files are missing).
    """
    flags = {
        "anatomic.mat": report["anatomic_mat"],
        "Transformation.mat": report["Transformation_mat"],
        "PDI.mat": report["PDI_mat_exists"],
    }
    bad = pd.concat(flags, axis=1).eq("NO")
    rows = bad.any(axis=1)
    if not rows.any():
        return
    out = full.loc[rows, CSV_COLUMNS].copy()
    out.insert(0, "csv_line", out.index + 2)
    out.insert(1, "missing", bad[rows].apply(lambda r: ", ".join(r.index[r]), axis=1))
    with pd.option_context(
        "display.max_rows", None,
        "display.max_columns", None,
        "display.max_colwidth", None,
        "display.width", 250,
    ):
        display(out)


def check_fusi_data(
    csv_path: str | Path = DATA_LOCATION_CSV,
    max_workers: int = 32,
    show_problems: bool = True,
) -> pd.DataFrame:
    """Check that the paths and the expected files of every csv entry exist.

    For every entry it checks that:

    - `anatomical_path` exists and contains `anatomic.mat` and `Transformation.mat`
    - `functional_path` exists and contains `PDI.mat` (rows with an empty `pdi_path` in the csv have
      `functional_path = ""` and are reported as `"NO"`)

    To be fast on network drives, each distinct folder is listed only once
    (many entries share the same anatomical folder) and the folders are listed
    in parallel.

    **Parameters**

    - `csv_path` : `str` or `Path`, optional.
      Location csv. Default: `src/fonduta/fUSI_data_location_STORM.csv`.
    - `max_workers` : `int`, optional.
      Number of parallel threads used to list the folders. Default: 32.
    - `show_problems` : `bool`, optional.
      If `True` (default), print the missing-files summary, then display the rows that have at least one
      `"NO"` (or a message if there are none) when the check is done.

    **Returns**

    `pandas.DataFrame` with one row per csv row and the columns `project`,
    `anatomical_path`, `anatomical_path_exists`, `anatomic_mat`,
    `Transformation_mat`, `functional_path`, `functional_path_exists`,
    `PDI_mat_exists`. All the columns except the first three of each
    path are `"YES"` / `"NO"`. If a folder does not exist, its files are `"NO"`.

    **Example**

    ```python
    from fonduta.fUSI_data_load import check_fusi_data

    report = check_fusi_data()

    # rows with some "NO" (this is what is displayed at the end of the check)
    report[(report.drop(columns=["project", "anatomical_path", "functional_path"]) == "NO").any(axis=1)]
    ```
    """
    data = _build_table(Path(csv_path), None)
    report = _run_check(data, max_workers)
    path_columns = list(REQUIRED_FILES)

    if show_problems:
        _print_missing_summary(report)
        yes_no_columns = [c for c in report.columns if c not in ("project", *path_columns)]
        problems = report[(report[yes_no_columns] == "NO").any(axis=1)]
        if problems.empty:
            print(f"OK: all the {len(report)} entries have their folders and files.")
        else:
            print(f"PROBLEMS: {len(problems)} of {len(report)} entries have something missing.")
            with pd.option_context(
                "display.max_rows", None,
                "display.max_columns", None,
                "display.max_colwidth", None,
                "display.width", 250,
            ):
                display(problems)

    return report
