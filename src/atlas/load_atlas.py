from pathlib import Path
import confusius as cf

ATLAS_DATA_DIR = Path(__file__).resolve().parent.parent / "atlas_data"


def load_atlas(atlas_dir: Path = ATLAS_DATA_DIR) -> dict:
    """Load Allen atlas NIfTI volumes using ConfUSIus along with their paths."""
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