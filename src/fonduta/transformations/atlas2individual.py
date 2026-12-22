"""
Warp Allen atlas volumes (Histology, Regions, Vascular) into subject space.

Python port of `atlas2individual.m`. It works on the nii.gz files created by
`atlas_mat_2_nifti` and `anatomic_mat_2_nifti` (MATLAB array layout, json
sidecars).

The target space is either the whole anatomic grid or the single functional
slice (plane `funcSlice(3)` of the anatomic).
"""
from pathlib import Path

import nibabel as nib
import numpy as np

from .fusi_transform import (
    load_attr, load_transf, load_anatomic_nii, load_atlas_nii,
    permute_scan, direction_permutation, interpolate3d, resampled_shape,
    warp_volume, fit_to_shape,
)
from ..shared.nifti_geometry import (
    print_check, save_nifti, slice_affine, write_sidecar,
)


def atlas2individual(
    atlas,
    anatomic,
    transf,
    mode="slice",
    slice_index=None,
    out_dir=None,
    save=True,
    interpolation="nearest",
):
    """
    Warp one or more atlas nii.gz volumes into subject space.

    The atlas is resampled onto the anatomic grid using the registration in
    `Transformation.mat`. The result is either the whole anatomic grid or only
    the single plane that was used for the functional acquisition.

    **Parameters**

    - `atlas` : `str`, `Path` or list of them.
      Atlas nii.gz file(s), e.g. `allen_regions.nii.gz`.
    - `anatomic` : `str` or `Path`.
      `anatomic.nii.gz`. Its json sidecar must be in the same folder.
      The full anatomic, not a one-plane `slice_anatomic.nii.gz`.
    - `transf` : `str` or `Path`.
      `Transformation.mat` (the registration atlas <-> anatomic).
    - `mode` : `"slice"` (default) or `"volume"`.
        - `"slice"`: only plane `funcSlice(3)`, output shape `(158, 90, 1)`.
        - `"volume"`: the whole anatomic grid, output shape `(158, 90, 19)`.
    - `slice_index` : `int`, optional.
      1-based plane to extract in `"slice"` mode.
      Default: `funcSlice(3)` from the anatomic sidecar.
    - `out_dir` : `str` or `Path`, optional.
      Output folder. Default: the folder of `anatomic`.
    - `save` : `bool`, default `True`.
      Save the nii.gz and its json sidecar.
    - `interpolation` : `"nearest"` (default) or `"linear"`.
      `"nearest"` keeps integer labels (needed for Regions) and is what the
      MATLAB code uses. `"linear"` blends label values.

    **Returns**

    `dict` mapping the field name (e.g. `"Regions"`) to a `dict` with:

    - `"image"` : `nibabel.Nifti1Image`.
    - `"path"` : `Path` of the saved nii.gz, `None` if `save=False`.

    **Output files**

    `slice_atlas_2_anatomic_<Field>.nii.gz` (slice mode) or
    `vol_atlas_2_anatomic_<Field>.nii.gz` (volume mode), plus a json sidecar.

    **Geometry**

    - `"volume"`: same affine as `anatomic.nii.gz`.
    - `"slice"`: the anatomic affine with the origin shifted by
      `(plane - 1) * (third affine column)`, see `nifti_geometry.slice_affine`.
      The slice is not centred on its own.
    - In both cases sform = qform, with code 1.

    **Example**

    ```python
    from fonduta.transformations import atlas2individual

    imgs = atlas2individual(
        atlas=[regions_path, histology_path],
        anatomic=anatomic_path,
        transf=transf_path,
        mode="slice",
    )
    imgs["Regions"]["image"]   # one slice, integer labels
    imgs["Regions"]["path"]    # e.g. for pqnii
    ```
    """
    if mode not in ("slice", "volume"):
        raise ValueError("mode must be 'slice' or 'volume'.")
    if interpolation not in ("nearest", "linear"):
        raise ValueError("interpolation must be 'nearest' or 'linear'.")
    order = 0 if interpolation == "nearest" else 1

    atlas_list = [atlas] if isinstance(atlas, (str, Path)) else list(atlas)
    anatomic = Path(anatomic)
    out_dir = anatomic.parent if out_dir is None else Path(out_dir)

    # --- 1. Transformation and anatomic reference ---
    print("[atlas2individual] loading transformation and anatomic ...")
    M, atlas_size, _ = load_transf(transf)
    anat = load_anatomic_nii(anatomic)
    anat_shape = anat["data"].shape
    anat_affine = anat["img"].affine
    print(f"  anatomic shape {anat_shape}, direction {anat['direction']}, "
          f"voxel (um) {anat['vox_um']}")

    plane = None
    if mode == "slice":
        plane = anat["func_plane"] if slice_index is None else int(slice_index)
        if plane is None:
            raise ValueError("funcSlice is missing in the sidecar: pass slice_index=.")
        if not 1 <= plane <= anat_shape[2]:
            raise ValueError(f"slice_index={plane} outside 1..{anat_shape[2]}.")
        source = ("slice_index argument" if slice_index is not None
                  else "funcSlice(3) in the anatomic sidecar")
        step_mm = float(np.linalg.norm(anat_affine[:3, 2]))
        print("  " + "=" * 60)
        print(f"  SLICE MODE: plane {plane} of {anat_shape[2]} "
              f"(1-based; index {plane - 1} in Python)")
        print(f"  chosen from: {source}")
        print(f"  position   : {(plane - 1) * step_mm:.3f} mm from the first plane "
              f"along the third axis")
        print("  " + "=" * 60)

    prefix = "slice_atlas_2_anatomic" if mode == "slice" else "vol_atlas_2_anatomic"
    results = {}

    for atlas_path in atlas_list:
        print(f"\n[atlas2individual] processing: {atlas_path}")
        atl = load_atlas_nii(atlas_path, expected_size=atlas_size)
        atl_data = atl["data"]
        field = _field_name(atlas_path)
        print(f"  field {field}, shape {atl_data.shape}, dtype {atl_data.dtype}, "
              f"direction {atl['direction']}")
        if interpolation == "linear" and np.issubdtype(atl_data.dtype, np.integer):
            print("  WARNING: linear interpolation blends integer labels.")

        # --- 2. Intermediate grid: anatomic axes permuted to the atlas
        #        direction and resampled to the atlas voxel size.
        perm = direction_permutation(anat["direction"], atl["direction"])
        anat_perm_shape = tuple(anat_shape[p] for p in perm)
        anat_perm_vox = anat["vox_um"][perm]
        interp_shape = resampled_shape(anat_perm_shape, anat_perm_vox, atl["vox_um"])
        print(f"  intermediate grid (atlas voxel size): {interp_shape}")

        # --- 3. Warp the atlas onto that grid with inv(M)  (MATLAB: T.invert)
        print(f"  warping with inv(M) ({interpolation}) ...")
        warped = warp_volume(atl_data, np.linalg.inv(M), interp_shape, order=order)

        # --- 4. Back to anatomic direction and voxel size
        warped_perm, vox_perm, _ = permute_scan(
            warped, atl["vox_um"], atl["direction"], anat["direction"])
        result = interpolate3d(warped_perm, vox_perm, anat["vox_um"], order=order)
        result = fit_to_shape(result, anat_shape)

        # --- 5. Dtype
        if np.issubdtype(atl_data.dtype, np.integer):
            result = np.round(result).astype(atl_data.dtype)
        else:
            result = result.astype(np.float32)

        # --- 6. Slice or volume, with the matching affine
        if mode == "slice":
            result = result[:, :, plane - 1:plane]           # (158, 90, 1)
            affine = slice_affine(anat_affine, plane)
        else:
            affine = anat_affine
        print(f"  output shape: {result.shape}"
              + (f"  (plane {plane})" if mode == "slice" else ""))

        # --- 7. Save
        out_path = out_dir / f"{prefix}_{field}.nii.gz"
        out_dir.mkdir(parents=True, exist_ok=True)
        if save:
            img = save_nifti(result, affine, out_path)
            sidecar = {"attr": {
                "Field": field,
                "mode": mode,
                "plane_index_1based": plane,
                "interpolation": interpolation,
                "source_atlas": str(atlas_path),
                "source_anatomic": str(anatomic),
                "source_transf": str(transf),
                "Direction": anat["direction"],
                "VoxelSize": anat["vox_um"].tolist(),   # um
                "Data_shape": list(result.shape),
                "dtype": str(result.dtype),
                "origin": ("Inherited from anatomic.nii.gz"
                           + (f"; origin shifted by (plane-1) * third affine column, "
                              f"plane={plane}" if mode == "slice" else "")),
            }}
            json_path = write_sidecar(out_path, sidecar)
            print("  saved   :", out_path)
            print("  sidecar :", json_path)
            print_check(img, affine)
        else:
            img = nib.Nifti1Image(result, affine)
            img.set_sform(affine, code=1)
            img.set_qform(affine, code=1)
        results[field] = {"image": img, "path": out_path if save else None}

    print("\n[atlas2individual] done.")
    return results


def _field_name(atlas_path):
    """
    Name of the atlas field stored in a nii.gz.

    It is read from the json sidecar. Without a sidecar it is derived from the
    file name (`allen_regions.nii.gz` gives `Regions`).
    """
    try:
        return str(load_attr(atlas_path)["Field"])
    except (FileNotFoundError, KeyError):
        name = Path(atlas_path).name.replace(".nii.gz", "")
        return name.split("_")[-1].capitalize()
