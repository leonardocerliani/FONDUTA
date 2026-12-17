"""
Convert a fUSI `anatomic.mat` file (MATLAB struct `anatomic`) to a nii.gz with
sform and qform set, plus a json sidecar.

The affine and origin logic lives in `nifti_geometry` (shared with
`atlas_mat_2_nifti`).
"""
import sys
from pathlib import Path

import matio
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nifti_geometry import (  # noqa: E402
    ORIGIN_NOTE, _field, _json_safe, _parse_direction,  # noqa: F401 (re-exported)
    build_affine, print_check, save_nifti, write_sidecar,
)


def _build_sidecar(anatomic, origin_vox):
    """
    Collect the original mat fields for the json sidecar.

    The arrays `oriData` and `Data` are reduced to their shape. Everything is
    stored under the `"attr"` key, together with a note on the origin used.

    **Parameters**

    - `anatomic` : `matio` struct of the `anatomic` variable.
    - `origin_vox` : array-like of 3 `float`. Origin voxel used (0-based).

    **Returns**

    `dict` with the single key `"attr"`.
    """
    def get(name):
        try:
            return _field(anatomic, name)
        except KeyError:
            return None

    attr = {
        "VoxelSize": _json_safe(get("VoxelSize")),     # um
        "oriData_shape": list(np.shape(get("oriData"))) if get("oriData") is not None else None,
        "Type": _json_safe(get("Type")),
        "Direction": _json_safe(get("Direction")),
        "datapath": _json_safe(get("datapath")),
        "savepath": _json_safe(get("savepath")),
        "Data_shape": list(np.shape(get("Data"))) if get("Data") is not None else None,
        "Planes": _json_safe(get("Planes")),
        "cDim": _json_safe(get("cDim")),
        "cropWin": _json_safe(get("cropWin")),
        "funcSlice": _json_safe(get("funcSlice")),     # MATLAB, 1-based
        "origin": ORIGIN_NOTE,
        "origin_vox_at_world_zero": np.asarray(origin_vox).tolist(),  # 0-based
    }
    return {"attr": attr}


def anatomic_mat_to_nifti(mat_path, out_path=None, slice_step_mm=None,
                          origin_vox=None):
    """
    Convert `anatomic.mat` to a nii.gz (qform and sform set) plus a json
    sidecar.

    The array keeps the MATLAB layout, e.g. `(158, 90, 19)`. The affine is built
    from `Direction` and `VoxelSize` (um converted to mm). The origin is the
    volume centre unless `origin_vox` is given. sform and qform are identical,
    with code 1.

    The sidecar has the same name as the nii.gz, with extension `.json`. Under
    the `"attr"` key it stores the original fields of the struct (`VoxelSize`,
    `Type`, `Direction`, `datapath`, `savepath`, `Planes`, `cDim`, `cropWin`,
    `funcSlice`), the shapes of `Data` and `oriData`, and a note on the origin.
    `funcSlice` keeps the MATLAB 1-based values.

    **Parameters**

    - `mat_path` : `str` or `Path`.
      Path to `anatomic.mat`.
    - `out_path` : `str` or `Path`, optional.
      Output file. Default: same folder and name as `mat_path`, with extension
      `.nii.gz`.
    - `slice_step_mm` : `float`, optional.
      Override of the voxel size of the third axis, in mm.
      Default: `VoxelSize[2]` converted from um to mm.
    - `origin_vox` : `(i, j, k)`, optional.
      0-based voxel index placed at world `(0, 0, 0)`. Default: volume centre.

    **Returns**

    `nibabel.Nifti1Image`.

    **Example**

    ```python
    img = anatomic_mat_to_nifti(anatomic_mat_path)
    nib.aff2axcodes(img.affine)   # ('I', 'R', 'P')
    ```

    `anatomic_2_nifti` is an alias of this function.
    """
    mat_path = Path(mat_path)
    out_path = mat_path.with_suffix(".nii.gz") if out_path is None else Path(out_path)

    anatomic = matio.load_from_mat(str(mat_path))["anatomic"]

    data = np.asarray(_field(anatomic, "Data"), dtype=np.float32)
    assert data.ndim == 3, f"Data should be 3D, got {data.shape}"
    print("Data shape:", data.shape)  # expected (158, 90, 19)

    vox_um = np.asarray(_field(anatomic, "VoxelSize"), dtype=float).ravel()
    vox_mm = vox_um[:3] / 1000.0  # um -> mm
    if slice_step_mm is not None:
        vox_mm[2] = slice_step_mm

    direction = str(np.asarray(_field(anatomic, "Direction")).squeeze())
    affine, origin = build_affine(direction, vox_mm, data.shape, origin_vox)

    img = save_nifti(data, affine, out_path)
    json_path = write_sidecar(out_path, _build_sidecar(anatomic, origin))

    # Self-check
    print("Saved to          :", out_path)
    print("Sidecar           :", json_path)
    print("Direction string  :", direction)
    print("Origin voxel (0b) :", origin)
    print_check(img, affine)   # expect axis codes ('I','R','P')
    return img


# Alias so that `from anatomic_2_nifti import anatomic_2_nifti` also works
anatomic_2_nifti = anatomic_mat_to_nifti
