"""
Cut the functional plane `funcSlice(3)` out of `anatomic.nii.gz` into a
self-standing one-plane volume.

It works on the nii.gz made by `anatomic_mat_2_nifti` (MATLAB array layout,
json sidecar). The slice keeps the position of the plane in space, so it
overlays on the output of `atlas2individual(mode="slice")`.
"""
from pathlib import Path

import nibabel as nib
import numpy as np

from ..shared.nifti_geometry import save_nifti, slice_affine, write_sidecar
from .fusi_transform import load_anatomic_nii


def extract_funcslice(
    anatomic,
    slice_index=None,
    out_dir=None,
    save=True,
):
    """
    Extract one plane of the anatomic volume as a volume of its own.

    **Parameters**

    - `anatomic` : `str` or `Path`.
      `anatomic.nii.gz`. Its json sidecar must be in the same folder.
    - `slice_index` : `int`, optional.
      1-based plane. Default: `funcSlice(3)` from the anatomic sidecar.
    - `out_dir` : `str` or `Path`, optional.
      Output folder. Default: the folder of `anatomic`.
    - `save` : `bool`, default `True`.
      Save the nii.gz and its json sidecar.

    **Returns**

    `dict` with two keys:

    - `"image"` : `nibabel.Nifti1Image`, shape `(158, 90, 1)`.
    - `"path"` : `Path` of the saved nii.gz, `None` if `save=False`.

    **Output files**

    `slice_anatomic.nii.gz` plus a json sidecar.

    **Geometry**

    The affine is the one of `anatomic` with the origin shifted by
    `(plane - 1) * (third affine column)`, see `nifti_geometry.slice_affine`.
    The slice is not centred on its own. sform = qform, with code 1.

    **Example**

    ```python
    from fonduta.transformations import extract_funcslice

    res = extract_funcslice(anatomic_path, out_dir=out_dir)
    res["image"]   # one-plane volume
    res["path"]    # e.g. for pqnii
    ```
    """
    anatomic = Path(anatomic)
    out_dir = anatomic.parent if out_dir is None else Path(out_dir)

    anat = load_anatomic_nii(anatomic)
    n_planes = anat["data"].shape[2]

    plane = anat["func_plane"] if slice_index is None else int(slice_index)
    if plane is None:
        raise ValueError("funcSlice is missing in the sidecar: pass slice_index=.")
    if not 1 <= plane <= n_planes:
        raise ValueError(f"slice_index={plane} outside 1..{n_planes}.")

    data = anat["data"][:, :, plane - 1:plane]            # (158, 90, 1)
    affine = slice_affine(anat["img"].affine, plane)
    source = ("slice_index argument" if slice_index is not None
              else "funcSlice(3) in the anatomic sidecar")
    print(f"[extract_funcslice] plane {plane} of {n_planes} (1-based), "
          f"chosen from: {source}; output shape {data.shape}")

    out_path = out_dir / "slice_anatomic.nii.gz"
    if save:
        out_dir.mkdir(parents=True, exist_ok=True)
        img = save_nifti(data, affine, out_path)
        sidecar = {"attr": {
            "Field": "anatomic_slice",
            "plane_index_1based": plane,
            "source_anatomic": str(anatomic),
            "Direction": anat["direction"],
            "VoxelSize": anat["vox_um"].tolist(),   # um
            "Data_shape": list(data.shape),
            "parent_shape": list(anat["data"].shape),   # full grid, e.g. [158, 90, 19]
            "dtype": str(data.dtype),
            "origin": (f"Inherited from anatomic.nii.gz, shifted by (plane-1) * "
                       f"third affine column, plane={plane}"),
        }}
        print("  saved   :", out_path)
        print("  sidecar :", write_sidecar(out_path, sidecar))
    else:
        img = nib.Nifti1Image(np.ascontiguousarray(data), affine)
        img.set_sform(affine, code=1)
        img.set_qform(affine, code=1)
        img.header.set_xyzt_units("mm")

    return {"image": img, "path": out_path if save else None}
