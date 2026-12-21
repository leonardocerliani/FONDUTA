import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
from IPython.display import display

# src/fonduta/fUSI_data_load.py -> src/fonduta/fUSI_data_location_STORM.tsv
DATA_LOCATION_TSV = Path(__file__).resolve().parent / "fUSI_data_location_STORM.tsv"

# Columns of the original tsv
TSV_COLUMNS = [
    "project",
    "condition",
    "subject_id",
    "session_id",
    "func_run_id",
    "anatomical_path",
    "func_root",
]

# Columns of the DataFrame returned by `load_fusi_data`
OUTPUT_COLUMNS = ["project", "condition", "anatomical_path", "functional_path"]

# Files that must be present in each folder (checked by `check_fusi_data`):
# {path column: {name of the output column: file name}}
REQUIRED_FILES = {
    "anatomical_path": {
        "anatomic_mat": "anatomic.mat",
        "Transformation_mat": "Transformation.mat",
    },
    "functional_path": {
        "PDI_mat": "PDI.mat",
        "prepPDI_mat": "prepPDI.mat",
    },
}


def _read_tsv(tsv_path: Path) -> pd.DataFrame:
    """Read the location tsv as strings (no automatic NaN conversion)."""
    df = pd.read_csv(tsv_path, sep="\t", dtype=str, keep_default_na=False)
    missing = [c for c in TSV_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"{tsv_path} is missing the columns: {missing}")
    return df


def load_fusi_data(
    project: str | None = None,
    tsv_path: str | Path = DATA_LOCATION_TSV,
) -> pd.DataFrame:
    """Load the anatomical and functional paths of the fUSI sessions.

    **Parameters**

    - `project` : `str`, optional.
      Project name (first column of the tsv), e.g. `"fUSIEmotionalContagion"`.
      If `None` (default), all the projects are loaded.
    - `tsv_path` : `str` or `Path`, optional.
      Location tsv. Default: `src/fonduta/fUSI_data_location_STORM.tsv`.

    **Returns**

    `pandas.DataFrame` with one row per tsv row and 4 columns:
    `project`, `condition`, `anatomical_path` (these three are identical to the
    tsv) and `functional_path`, built as
    `/{func_root}/{project}/Data_analysis/{subject_id}/{session_id}/{func_run_id}/Functional`.

    `func_root` is stored in the tsv without a leading slash (e.g. `data06`),
    so it is taken relative to the filesystem root: `/data06/...`.

    **Example**

    ```python
    from fonduta.fUSI_data_load import load_fusi_data

    data_all = load_fusi_data()
    data_contagion = load_fusi_data(project="fUSIEmotionalContagion")
    ```
    """
    df = _read_tsv(Path(tsv_path))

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
            / "Functional"
        )
        for row in df.itertuples(index=False)
    ]
    df = df.assign(functional_path=functional_path)

    return df[OUTPUT_COLUMNS].reset_index(drop=True)


def _list_folders(folders: list[str], max_workers: int) -> dict[str, set[str] | None]:
    """List the content of each folder once, in parallel.

    Returns `{folder: set of file names}`, or `{folder: None}` if the folder
    cannot be read (missing or not a directory).
    """

    def ls(folder: str) -> set[str] | None:
        try:
            return set(os.listdir(folder))
        except OSError:
            return None

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        return dict(zip(folders, pool.map(ls, folders)))


def check_fusi_data(
    tsv_path: str | Path = DATA_LOCATION_TSV,
    max_workers: int = 32,
    show_problems: bool = True,
) -> pd.DataFrame:
    """Check that the paths and the expected files of every tsv entry exist.

    For every entry it checks that:

    - `anatomical_path` exists and contains `anatomic.mat` and `Transformation.mat`
    - `functional_path` exists and contains `PDI.mat` and `prepPDI.mat`

    To be fast on network drives, each distinct folder is listed only once
    (many entries share the same anatomical folder) and the folders are listed
    in parallel.

    **Parameters**

    - `tsv_path` : `str` or `Path`, optional.
      Location tsv. Default: `src/fonduta/fUSI_data_location_STORM.tsv`.
    - `max_workers` : `int`, optional.
      Number of parallel threads used to list the folders. Default: 32.
    - `show_problems` : `bool`, optional.
      If `True` (default), display the rows that have at least one `"NO"`
      (or a message if there are none) when the check is done.

    **Returns**

    `pandas.DataFrame` with one row per tsv row and the columns `project`,
    `anatomical_path`, `anatomical_path_exists`, `anatomic_mat`,
    `Transformation_mat`, `functional_path`, `functional_path_exists`,
    `PDI_mat`, `prepPDI_mat`. All the columns except the first three of each
    path are `"YES"` / `"NO"`. If a folder does not exist, its files are `"NO"`.

    **Example**

    ```python
    from fonduta.fUSI_data_load import check_fusi_data

    report = check_fusi_data()

    # rows with some "NO" (this is what is displayed at the end of the check)
    report[(report.drop(columns=["project", "anatomical_path", "functional_path"]) == "NO").any(axis=1)]
    ```
    """
    data = load_fusi_data(tsv_path=tsv_path)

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

    if show_problems:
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
