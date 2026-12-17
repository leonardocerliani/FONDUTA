"""
Convert the Allen atlas template (`allen_brain_atlas.mat`, MATLAB struct
`atlas`) to nii.gz files, one per volume: Histology, Regions and Vascular.

The array layout is the MATLAB one, `(160, 264, 228)`, the same convention as
`anatomic_2_nifti`. The affine maps these axes to world space using
`atlas.Direction` and `atlas.VoxelSize` (um converted to mm). The origin is the
volume centre by default (see `nifti_geometry`). The original dtypes are
preserved (uint8, int16, float32).
"""
import sys
from pathlib import Path

import matio
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nifti_geometry import (  # noqa: E402
    ORIGIN_NOTE, _field, _json_safe,
    build_affine, print_check, save_nifti, write_sidecar,
)

FIELDS = ("Histology", "Regions", "Vascular")


def atlas_mat_2_nifti(mat_path, out_dir=None, fields=FIELDS, origin_vox=None):
    """
    Convert `allen_brain_atlas.mat` to one nii.gz (plus json sidecar) per
    volume.

    sform and qform are identical, with code 1. The affine of this atlas has a
    negative determinant (direction `DV.AP.LR`), so `qfac` is `-1`.

    **Parameters**

    - `mat_path` : `str` or `Path`.
      Path to `allen_brain_atlas.mat`.
    - `out_dir` : `str` or `Path`, optional.
      Output folder. Default: the folder of `mat_path`.
    - `fields` : iterable of `str`.
      Volumes to export. Default: `"Histology"`, `"Regions"`, `"Vascular"`.
    - `origin_vox` : `(i, j, k)`, optional.
      0-based voxel index placed at world `(0, 0, 0)`. Default: volume centre.
      Use `(0, 0, 0)` for the corner (dorsal, anterior, left), or e.g. the
      bregma voxel once it is known.

    **Returns**

    `dict` mapping the field name to its `nibabel.Nifti1Image`.

    **Output files**

    `<mat name>_histology.nii.gz`, `<mat name>_regions.nii.gz` and
    `<mat name>_vascular.nii.gz` (e.g. `allen_brain_atlas_regions.nii.gz`),
    each with a json sidecar.

    **Example**

    ```python
    imgs = atlas_mat_2_nifti(atlas_mat_path)
    imgs["Regions"].shape   # (160, 264, 228)
    ```
    """
    mat_path = Path(mat_path)
    out_dir = mat_path.parent if out_dir is None else Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    atlas = matio.load_from_mat(str(mat_path))["atlas"]

    vox_um = np.asarray(_field(atlas, "VoxelSize"), dtype=float).ravel()
    vox_mm = vox_um[:3] / 1000.0  # um -> mm
    direction = str(np.asarray(_field(atlas, "Direction")).squeeze())

    # Load the volumes, keeping their original dtype
    volumes = {}
    for name in fields:
        data = np.asarray(_field(atlas, name))
        assert data.ndim == 3, f"{name} should be 3D, got {data.shape}"
        volumes[name] = data
    shapes = {name: v.shape for name, v in volumes.items()}
    assert len(set(shapes.values())) == 1, f"Volumes differ in shape: {shapes}"
    shape = next(iter(shapes.values()))
    print("Volume shape:", shape)  # expected (160, 264, 228)

    affine, origin = build_affine(direction, vox_mm, shape, origin_vox)

    imgs = {}
    for name, data in volumes.items():
        out_path = out_dir / f"{mat_path.stem}_{name.lower()}.nii.gz"
        img = save_nifti(data, affine, out_path)

        sidecar = {"attr": {
            "Field": name,
            "VoxelSize": _json_safe(vox_um),   # um, original values
            "Direction": direction,
            "Data_shape": list(data.shape),
            "dtype": str(data.dtype),
            "origin": ORIGIN_NOTE,
            "origin_vox_at_world_zero": origin.tolist(),  # 0-based
        }}
        json_path = write_sidecar(out_path, sidecar)

        # Self-check
        print(f"\n[{name}] dtype {data.dtype}")
        print("Saved to          :", out_path)
        print("Sidecar           :", json_path)
        print("Direction string  :", direction)
        print("Origin voxel (0b) :", origin)
        print_check(img, affine)   # expect axis codes ('I','P','R'), qfac -1
        imgs[name] = img
    return imgs


# Alias with the other naming style
atlas_mat_to_nifti = atlas_mat_2_nifti
