"""
Warp the subject's anatomic volume, or only the functional slice, into the
Allen atlas space.

Python port of `individual2atlas.m`. It works on the nii.gz files created by
`atlas_mat_2_nifti` and `anatomic_mat_2_nifti` (MATLAB array layout, json
sidecars).

In slice mode the slice is embedded in a zero volume at plane `funcSlice(3)`
(as in the MATLAB code) and warped like a volume.
"""
from pathlib import Path

import nibabel as nib
import numpy as np

from .fusi_transform import (
    load_attr, load_transf, load_anatomic_nii, load_atlas_nii,
    permute_scan, interpolate3d, warp_volume,
)
from ..shared.nifti_geometry import print_check, save_nifti, write_sidecar


def _load_slice_data(slice_data, anat_shape):
    """
    Read an image defined on the anatomic plane and check its shape.

    **Parameters**

    - `slice_data` : `str`, `Path` or `np.ndarray`.
      A nii.gz path or an array of shape `(158, 90)` or `(158, 90, 1)`.
    - `anat_shape` : tuple of `int`.
      Shape of the anatomic volume.

    **Returns**

    `np.ndarray (158, 90)` of `float64`.

    **Raises**

    `ValueError` if the shape does not match. A transposed `(90, 158)` input
    is not fixed silently.
    """
    if isinstance(slice_data, (str, Path)):
        arr = np.asarray(nib.load(str(slice_data)).dataobj)
    else:
        arr = np.asarray(slice_data)
    while arr.ndim > 2 and arr.shape[-1] == 1:
        arr = arr[..., 0]
    if arr.shape != tuple(anat_shape[:2]):
        hint = (" It looks transposed: the anatomic layout is (158, 90). "
                "Transpose it explicitly if you know it is a pure transpose."
                if arr.shape == tuple(anat_shape[:2][::-1]) else "")
        raise ValueError(f"slice_data has shape {arr.shape}, expected "
                         f"{tuple(anat_shape[:2])}." + hint)
    return arr.astype(np.float64)


def _to_atlas(volume, anat, atl, M, order):
    """
    Bring a volume from the anatomic grid onto the atlas grid.

    1. Permute the axes to the atlas direction and resample to the atlas voxel
       size (`interpolate3D.m`).
    2. Warp with the forward affine `M` (`imwarp`).

    **Parameters**

    - `volume` : `np.ndarray (158, 90, 19)`. Volume on the anatomic grid.
    - `anat` : `dict` from `load_anatomic_nii`.
    - `atl` : `dict` from `load_atlas_nii`.
    - `M` : `np.ndarray (4, 4)`. Individual -> atlas affine.
    - `order` : `int`. `0` = nearest, `1` = linear (resampling step).

    **Returns**

    `np.ndarray (160, 264, 228)` of `float32`.
    """
    perm, vox_perm, _ = permute_scan(
        volume, anat["vox_um"], anat["direction"], atl["direction"])
    resampled = interpolate3d(perm, vox_perm, atl["vox_um"], order=order)
    warped = warp_volume(resampled, M, atl["data"].shape, order=0)
    return warped.astype(np.float32)


def _extent(mask):
    """
    Voxel index range of the `True` voxels along each axis.

    **Parameters**

    - `mask` : `np.ndarray` of `bool`, 3-D.

    **Returns**

    `list` of 3 `(first, last)` tuples (0-based, inclusive), or `None` for an
    axis without any `True` voxel.
    """
    out = []
    for ax in range(3):
        other = tuple(a for a in range(3) if a != ax)
        idx = np.where(mask.any(axis=other))[0]
        out.append((int(idx.min()), int(idx.max())) if idx.size else None)
    return out


def individual2atlas(
    anatomic,
    template,
    transf,
    mode="slice",
    slice_data=None,
    slice_index=None,
    out_dir=None,
    save=True,
    interpolation=None,
    verbose=False,
):
    """
    Warp subject-space data (the anatomic volume or the functional slice) into
    atlas space.

    The data is resampled onto the atlas grid using the registration in
    `Transformation.mat`. The output always has the atlas shape, so it can be
    overlaid directly on the atlas volumes.

    In `"slice"` mode the plane is embedded in a zero volume and warped like a
    volume. With `interpolation="nearest"` the result is a slab as thick as the
    acquisition slice (250 um, i.e. 5 atlas planes at 50 um). The returned
    `mask` marks the covered atlas voxels, independently of the image
    intensity. With `"linear"` the slab is wider and its intensity fades
    towards the edges (MATLAB default).

    **Parameters**

    - `anatomic` : `str` or `Path`.
      `anatomic.nii.gz`, or a one-plane `slice_anatomic.nii.gz` made by
      `extract_funcslice`. Its json sidecar must be in the same folder.
      A slice file only works with `mode="slice"`: the plane and the shape of
      the full grid are read from its sidecar (`plane_index_1based`,
      `parent_shape`), and the result equals the one from the full anatomic.
    - `template` : `str` or `Path`.
      Any atlas nii.gz (e.g. `allen_histology.nii.gz`). It gives
      the output grid, affine, direction and voxel size.
    - `transf` : `str` or `Path`.
      `Transformation.mat` (the registration atlas <-> anatomic).
    - `mode` : `"slice"` (default) or `"volume"`.
        - `"slice"`: only plane `funcSlice(3)` of the anatomic.
        - `"volume"`: the whole anatomic volume.
    - `slice_data` : path or `np.ndarray`, optional.
      Only for `"slice"` mode. An image defined on the slice, with shape
      `(158, 90)` or `(158, 90, 1)` in the same layout as the anatomic plane.
      Default: the plane itself. It changes the pixel values, not the plane
      position.
    - `slice_index` : `int`, optional.
      1-based plane. Default: `funcSlice(3)` from the anatomic sidecar.
    - `out_dir` : `str` or `Path`, optional.
      Output folder. Default: the folder of `anatomic`.
    - `save` : `bool`, default `True`.
      Save the nii.gz and its json sidecar.
    - `interpolation` : `"nearest"` or `"linear"`, optional.
      Resampling from the anatomic to the atlas voxel size.
      Default: `"nearest"` in `"slice"` mode, `"linear"` in `"volume"` mode.
    - `verbose` : `bool`, default `False`.
      Print the progress and the geometry checks.

    **Returns**

    `dict` with four keys. The images have the atlas shape `(160, 264, 228)`:

    - `"image"` : `nibabel.Nifti1Image` (`float32`).
    - `"mask"` : `nibabel.Nifti1Image` (`uint8`) with the atlas voxels covered
      by the slice. `None` in `"volume"` mode.
    - `"image_path"` : `Path` of the saved image, `None` if `save=False`.
    - `"mask_path"` : `Path` of the saved mask, `None` if `save=False` or in
      `"volume"` mode.

    **Output files**

    `slice_anatomic_2_atlas.nii.gz` and `slice_anatomic_2_atlas_mask.nii.gz`
    (slice mode) or `vol_anatomic_2_atlas.nii.gz` (volume mode), plus a json
    sidecar each.

    **Geometry**

    The affine is the one of `template`, with sform = qform and code 1.

    **Example**

    ```python
    from fonduta.transformations import individual2atlas

    res = individual2atlas(
        anatomic=anatomic_path,
        template=histology_path,
        transf=transf_path,
        mode="slice",
    )
    res["image"]   # slice as a slab in atlas space
    res["mask"]    # atlas voxels covered by the slice
    res["image_path"], res["mask_path"]   # e.g. for pqnii
    ```
    """
    log = print if verbose else (lambda *args, **kwargs: None)

    if mode not in ("slice", "volume"):
        raise ValueError("mode must be 'slice' or 'volume'.")
    if interpolation is None:
        interpolation = "nearest" if mode == "slice" else "linear"
    if interpolation not in ("nearest", "linear"):
        raise ValueError("interpolation must be 'nearest' or 'linear'.")
    order = 0 if interpolation == "nearest" else 1
    if mode == "volume" and slice_data is not None:
        raise ValueError("slice_data can only be used with mode='slice'.")

    anatomic = Path(anatomic)
    out_dir = anatomic.parent if out_dir is None else Path(out_dir)

    log("[individual2atlas] loading transformation, anatomic and template ...")
    M, atlas_size, _ = load_transf(transf)
    anat = load_anatomic_nii(anatomic)
    atl = load_atlas_nii(template, expected_size=atlas_size)
    anat_shape = anat["data"].shape
    file_plane = None
    if anat_shape[2] == 1:
        # One-plane input made by extract_funcslice: the registration refers to
        # the full grid, so rebuild its shape and the plane from the sidecar.
        attr = load_attr(anatomic)
        if "plane_index_1based" not in attr or "parent_shape" not in attr:
            raise ValueError(
                f"{anatomic} has a single plane but its sidecar has no "
                "plane_index_1based / parent_shape: make it again with "
                "extract_funcslice.")
        if mode == "volume":
            raise ValueError("A one-plane anatomic can only be used with mode='slice'.")
        file_plane = int(attr["plane_index_1based"])
        anat_shape = tuple(int(n) for n in attr["parent_shape"])
        log(f"  one-plane input: plane {file_plane} of the full grid {anat_shape}")
    log(f"  anatomic {anat_shape} {anat['direction']}  ->  "
          f"atlas {atl['data'].shape} {atl['direction']}")

    plane = None
    mask = None
    if mode == "volume":
        volume = anat["data"].astype(np.float64)
    else:
        default_plane = file_plane if file_plane is not None else anat["func_plane"]
        plane = default_plane if slice_index is None else int(slice_index)
        if plane is None:
            raise ValueError("funcSlice is missing in the sidecar: pass slice_index=.")
        if not 1 <= plane <= anat_shape[2]:
            raise ValueError(f"slice_index={plane} outside 1..{anat_shape[2]}.")
        if file_plane is not None and plane != file_plane:
            raise ValueError(f"slice_index={plane} differs from the plane of the "
                             f"slice file ({file_plane}).")
        if slice_data is not None:
            plane_data = _load_slice_data(slice_data, anat_shape)
        elif file_plane is not None:
            plane_data = anat["data"][:, :, 0].astype(np.float64)
        else:
            plane_data = anat["data"][:, :, plane - 1].astype(np.float64)
        # Embed the plane in a zero volume (as individual2atlas.m)
        volume = np.zeros(anat_shape, dtype=np.float64)
        volume[:, :, plane - 1] = plane_data
        source = ("slice_index argument" if slice_index is not None
                  else "plane of the slice file" if file_plane is not None
                  else "funcSlice(3) in the anatomic sidecar")
        step_mm = float(np.linalg.norm(anat["img"].affine[:3, 2]))
        log("  " + "=" * 60)
        log(f"  SLICE MODE: plane {plane} of {anat_shape[2]} "
              f"(1-based; index {plane - 1} in Python)")
        log(f"  chosen from: {source}")
        log(f"  position   : {(plane - 1) * step_mm:.3f} mm from the first plane "
              f"along the third axis")
        log(f"  interpolation: {interpolation}")
        log("  " + "=" * 60)

    log("[individual2atlas] resampling and warping ...")
    result = _to_atlas(volume, anat, atl, M, order)

    if mode == "slice":
        # Coverage: warp a volume that is 1 on the slice and 0 elsewhere
        ones = np.zeros(anat_shape, dtype=np.float64)
        ones[:, :, plane - 1] = 1.0
        mask = (_to_atlas(ones, anat, atl, M, order) > 0.5).astype(np.uint8)
        ext = _extent(mask.astype(bool))
        log(f"  covered atlas voxels: {int(mask.sum())}")
        log(f"  extent per atlas axis (0-based, inclusive): {ext}")

    # --- Save, with the affine of the template ---
    atlas_affine = atl["img"].affine
    prefix = "slice_anatomic_2_atlas" if mode == "slice" else "vol_anatomic_2_atlas"
    out_path = out_dir / f"{prefix}.nii.gz"

    def make(data, path, name):
        if save:
            out_dir.mkdir(parents=True, exist_ok=True)
            img = save_nifti(data, atlas_affine, path)
            sidecar = {"attr": {
                "Field": name,
                "mode": mode,
                "plane_index_1based": plane,
                "interpolation": interpolation,
                "source_anatomic": str(anatomic),
                "source_template": str(template),
                "source_transf": str(transf),
                "Direction": atl["direction"],
                "VoxelSize": atl["vox_um"].tolist(),   # um
                "Data_shape": list(data.shape),
                "dtype": str(data.dtype),
                "origin": "Inherited from the atlas template nii.gz",
            }}
            log("  saved   :", path)
            log("  sidecar :", write_sidecar(path, sidecar))
            return img
        img = nib.Nifti1Image(data, atlas_affine)
        img.set_sform(atlas_affine, code=1)
        img.set_qform(atlas_affine, code=1)
        return img

    img = make(result, out_path, "image")
    mask_img = None
    mask_path = None
    if mask is not None:
        mask_path = out_path.with_name(f"{prefix}_mask.nii.gz")
        mask_img = make(mask, mask_path, "mask")
    if save and verbose:
        print_check(img, atlas_affine)

    log("[individual2atlas] done.")
    return {
        "image": img,
        "mask": mask_img,
        "image_path": out_path if save else None,
        "mask_path": mask_path if save else None,
    }
