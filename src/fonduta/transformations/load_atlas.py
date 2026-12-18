from pathlib import Path
import confusius as cf

# src/fonduta/transformations/load_atlas.py -> src/fonduta/atlas_data
ATLAS_DATA_DIR = Path(__file__).resolve().parent.parent / "atlas_data"


def load_atlas(atlas_dir: Path = ATLAS_DATA_DIR) -> dict:
    """Load the Allen atlas NIfTI volumes with ConfUSIus, together with their paths.

    **Parameters**

    - `atlas_dir` : `str` or `Path`, optional.
      Folder with `allen_histology.nii.gz`, `allen_regions.nii.gz` and
      `allen_vascular.nii.gz` (made by `fonduta.mat_2_nifti.atlas_mat_2_nifti`
      from `allen.mat`). Default: `src/fonduta/atlas_data`.

    **Returns**

    `dict` with the three volumes (`"histology"`, `"vasculature"`,
    `"structures"`) and their paths (`"histology_path"`, ...).

    **Example**

    ```python
    from fonduta.transformations import load_atlas

    atlas = load_atlas()
    atlas["histology_path"]
    ```
    """
    data_dir = Path(atlas_dir)

    histology_path = data_dir / "allen_histology.nii.gz"
    vasculature_path = data_dir / "allen_vascular.nii.gz"
    structures_path = data_dir / "allen_regions.nii.gz"

    return {
        "histology": cf.load(histology_path),
        "vasculature": cf.load(vasculature_path),
        "structures": cf.load(structures_path),
        "histology_path": str(histology_path),
        "vasculature_path": str(vasculature_path),
        "structures_path": str(structures_path),
    }
