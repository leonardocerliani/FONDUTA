"""
Shared library for the transformations between subject (individual) space and
atlas space of fUSI data.

It works on the nii.gz files created by `anatomic_2_nifti` and
`atlas_mat_2_nifti`:

- The arrays keep the MATLAB layout (no transposes), e.g. anatomic
  `(158, 90, 19)` with direction `DV.LR.AP` and atlas `(160, 264, 228)` with
  direction `DV.AP.LR`.
- Direction, voxel sizes and `funcSlice(3)` are read from the json sidecars.
- Shapes are validated against the sidecars and `Transformation.mat`.

The numerical core (`permute_scan`, `interpolate3d`, `warp_volume`) follows
`permuteScan.m`, `interpolate3D.m` and `imwarp`.

Coordinate convention (identical to MATLAB `imwarp` / `affine3d`):

- Arrays are addressed as `(dim1, dim2, dim3)` = (row, col, slice).
- MATLAB x/y/z: x is dim2 (col), y is dim1 (row), z is dim3 (slice).
- The affine acts on row vectors: `[x y z 1] * M`.
- MATLAB is 1-based: subtract 1 for 0-based NumPy indices.
"""
import json
import sys
from pathlib import Path

import nibabel as nib
import numpy as np
from scipy.ndimage import map_coordinates

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nifti_geometry import sidecar_path  # noqa: E402


# ---------------------------------------------------------------------------
# Loading helpers
# ---------------------------------------------------------------------------

def _flat(x):
    """Flatten the nested lists stored in the sidecars ([[a, b, c]] -> [a, b, c])."""
    return np.asarray(x, dtype=float).ravel()


def load_attr(nii_path):
    """
    Read the json sidecar of a nii.gz.

    **Parameters**

    - `nii_path` : `str` or `Path`.
      The nii.gz file. The sidecar must have the same name with extension
      `.json`.

    **Returns**

    `dict`: the `"attr"` block of the sidecar.

    **Raises**

    `FileNotFoundError` if the sidecar does not exist.
    """
    jp = sidecar_path(nii_path)
    if not jp.exists():
        raise FileNotFoundError(f"Sidecar not found: {jp}")
    with open(jp) as f:
        return json.load(f)["attr"]


def _check_shape(name, got, expected):
    if tuple(int(s) for s in got) != tuple(int(s) for s in expected):
        raise ValueError(f"{name}: shape {tuple(got)} does not match the "
                         f"expected {tuple(expected)}.")


def load_transf(path):
    """
    Load `Transformation.mat` (struct `Transf`) with `matio`.

    **Parameters**

    - `path` : `str` or `Path`.
      The `Transformation.mat` file.

    **Returns**

    A tuple `(M, atlas_size, atlas_vox_um)`:

    - `M` : `np.ndarray (4, 4)`.
      Individual -> atlas affine, row-vector convention, 1-based voxel indices.
    - `atlas_size` : `np.ndarray (3,)`.
      Expected atlas shape, in MATLAB order.
    - `atlas_vox_um` : `np.ndarray (3,)`.
      Atlas voxel size in micrometres.
    """
    try:
        import matio
        raw = matio.load_from_mat(str(path))
        t = raw["Transf"]
        M = np.array(t["M"][0, 0], dtype=np.float64)
        atlas_size = np.array(t["size"][0, 0], dtype=np.float64).ravel()
        atlas_vox_um = np.array(t["VoxelSize"][0, 0], dtype=np.float64).ravel()
    except Exception as exc:
        raise RuntimeError(
            f"Could not read {path} with matio: {exc}\n"
            "Make sure matio is installed in the venv."
        ) from exc
    return M, atlas_size, atlas_vox_um


def load_anatomic_nii(path):
    """
    Load `anatomic.nii.gz` (MATLAB layout) together with its json sidecar.

    The data shape is checked against `Data_shape` in the sidecar, and
    `funcSlice(3)` against the number of planes.

    **Parameters**

    - `path` : `str` or `Path`.
      The anatomic nii.gz. Its sidecar must be in the same folder.

    **Returns**

    `dict` with keys:

    - `data` : `np.ndarray (158, 90, 19)`.
    - `img` : the `nibabel` image.
    - `direction` : `str`, e.g. `"DV.LR.AP"`.
    - `vox_um` : `np.ndarray (3,)`, voxel size in micrometres.
    - `func_plane` : `int` or `None`.
      `funcSlice(3)`, the plane used for the functional acquisition (1-based).
    """
    img = nib.load(str(path))
    data = np.asarray(img.dataobj)
    attr = load_attr(path)
    if data.ndim != 3:
        raise ValueError(f"{path}: expected a 3-D volume, got {data.shape}.")
    _check_shape(f"{path} vs sidecar Data_shape", data.shape, attr["Data_shape"])

    func = attr.get("funcSlice")
    func_plane = None if func is None else int(round(_flat(func)[2]))
    if func_plane is not None and not 1 <= func_plane <= data.shape[2]:
        raise ValueError(f"funcSlice(3)={func_plane} is outside 1..{data.shape[2]}.")

    return {
        "data": data,
        "img": img,
        "direction": str(attr["Direction"]),
        "vox_um": _flat(attr["VoxelSize"])[:3],
        "func_plane": func_plane,
    }


def load_atlas_nii(path, expected_size=None):
    """
    Load one atlas nii.gz (Histology, Regions or Vascular) with its sidecar.

    **Parameters**

    - `path` : `str` or `Path`.
      The atlas nii.gz. Its sidecar must be in the same folder.
    - `expected_size` : array-like of 3 `int`, optional.
      If given, the data shape must match it (use the `size` field of
      `Transformation.mat`).

    **Returns**

    `dict` with keys:

    - `data` : `np.ndarray (160, 264, 228)`.
    - `img` : the `nibabel` image.
    - `direction` : `str`, e.g. `"DV.AP.LR"`.
    - `vox_um` : `np.ndarray (3,)`, voxel size in micrometres.
    """
    img = nib.load(str(path))
    data = np.asarray(img.dataobj)
    attr = load_attr(path)
    if data.ndim != 3:
        raise ValueError(f"{path}: expected a 3-D volume, got {data.shape}.")
    _check_shape(f"{path} vs sidecar Data_shape", data.shape, attr["Data_shape"])
    if expected_size is not None:
        _check_shape(f"{path} vs Transformation.mat size", data.shape,
                     np.asarray(expected_size).astype(int))
    return {
        "data": data,
        "img": img,
        "direction": str(attr["Direction"]),
        "vox_um": _flat(attr["VoxelSize"])[:3],
    }


# ---------------------------------------------------------------------------
# Axis-permutation helpers (port of permuteScan.m)
# ---------------------------------------------------------------------------

def _parse_direction(s):
    parts = s.upper().split('.')
    if len(parts) != 3:
        raise ValueError(f"Direction must have 3 axes separated by '.', got: {s!r}")
    return parts


def permute_scan(data, voxel_um, direction, target_direction):
    """
    Reorder (and flip if needed) the axes of a volume to a target direction.

    Port of `permuteScan.m`.

    **Parameters**

    - `data` : `np.ndarray`, 3-D.
    - `voxel_um` : array-like of 3 `float`.
      Voxel size along each axis of `data`, in micrometres.
    - `direction` : `str`.
      Current direction, e.g. `"DV.LR.AP"`.
    - `target_direction` : `str`.
      Wanted direction, e.g. `"DV.AP.LR"`.

    **Returns**

    A tuple `(data_perm, voxel_perm, out_direction)` with the permuted
    volume, the permuted voxel sizes and the target direction.

    **Raises**

    `ValueError` if the axes of the two directions cannot be matched.
    """
    orig = _parse_direction(direction)
    target = _parse_direction(target_direction)

    perm = np.zeros(3, dtype=int)
    flip = np.zeros(3, dtype=bool)
    found = np.zeros(3, dtype=bool)

    for i, oc in enumerate(orig):
        for j, tc in enumerate(target):
            if oc == tc:
                perm[j] = i
                found[j] = True
            elif oc[::-1] == tc:
                perm[j] = i
                flip[i] = True
                found[j] = True

    if not np.all(found):
        raise ValueError(
            f"Cannot map {direction!r} -> {target_direction!r}: "
            f"axis match failed (found={found})."
        )

    tmp = data
    for i in range(3):
        if flip[i]:
            tmp = np.flip(tmp, axis=i)

    data_perm = np.transpose(tmp, perm)
    voxel_perm = np.asarray(voxel_um, dtype=np.float64)[perm]
    return data_perm, voxel_perm, target_direction


def direction_permutation(direction, target_direction):
    """
    Axis permutation that maps `direction` onto `target_direction`.

    Same matching as `permute_scan`, but without touching any data. Useful to
    compute output shapes cheaply.

    **Parameters**

    - `direction` : `str`, e.g. `"DV.LR.AP"`.
    - `target_direction` : `str`, e.g. `"DV.AP.LR"`.

    **Returns**

    `np.ndarray (3,)` of `int`: `perm[j]` is the source axis of target axis `j`.
    """
    orig = _parse_direction(direction)
    target = _parse_direction(target_direction)

    perm = np.zeros(3, dtype=int)
    found = np.zeros(3, dtype=bool)

    for i, oc in enumerate(orig):
        for j, tc in enumerate(target):
            if oc == tc or oc[::-1] == tc:
                perm[j] = i
                found[j] = True

    if not np.all(found):
        raise ValueError(
            f"Cannot map {direction!r} -> {target_direction!r}: axis match failed."
        )
    return perm


# ---------------------------------------------------------------------------
# Resampling helper (port of interpolate3D.m)
# ---------------------------------------------------------------------------

def interpolate3d(data, voxel_um, target_voxel_um, order=1):
    """
    Resample a volume from one voxel size to another.

    Port of `interpolate3D.m`. The axes of `data` must already match the
    target orientation (call `permute_scan` first if needed).

    **Parameters**

    - `data` : `np.ndarray`, 3-D.
    - `voxel_um` : array-like of 3 `float`.
      Current voxel size in micrometres.
    - `target_voxel_um` : array-like of 3 `float`.
      Wanted voxel size in micrometres.
    - `order` : `int`, default `1`.
      `1` = linear (MATLAB default), `0` = nearest neighbour.

    **Returns**

    `np.ndarray` (`float64`) with shape
    `round((n - 1) * voxel / target_voxel) + 1` along each axis.
    """
    vox = np.asarray(voxel_um, dtype=np.float64)
    tvox = np.asarray(target_voxel_um, dtype=np.float64)
    nz, nx, ny = data.shape

    n1z = int(round((nz - 1) * vox[0] / tvox[0])) + 1
    n1x = int(round((nx - 1) * vox[1] / tvox[1])) + 1
    n1y = int(round((ny - 1) * vox[2] / tvox[2])) + 1

    cz = np.arange(n1z) * (tvox[0] / vox[0])
    cx = np.arange(n1x) * (tvox[1] / vox[1])
    cy = np.arange(n1y) * (tvox[2] / vox[2])

    gz, gx, gy = np.meshgrid(cz, cx, cy, indexing='ij')
    coords = np.array([gz.ravel(), gx.ravel(), gy.ravel()])

    out_flat = map_coordinates(
        data.astype(np.float64), coords,
        order=order, mode='constant', cval=0.0
    )
    return out_flat.reshape(n1z, n1x, n1y)


def resampled_shape(shape, voxel_um, target_voxel_um):
    """
    Shape that `interpolate3d` would produce, without touching any data.

    **Parameters**

    - `shape` : tuple of 3 `int`. Shape of the input volume.
    - `voxel_um` : array-like of 3 `float`. Current voxel size (um).
    - `target_voxel_um` : array-like of 3 `float`. Wanted voxel size (um).

    **Returns**

    `tuple` of 3 `int`.
    """
    vox = np.asarray(voxel_um, dtype=np.float64)
    tvox = np.asarray(target_voxel_um, dtype=np.float64)
    return tuple(int(round((shape[ax] - 1) * vox[ax] / tvox[ax])) + 1
                 for ax in range(3))


# ---------------------------------------------------------------------------
# Affine warp (port of imwarp / affine3d), slab-wise to limit memory
# ---------------------------------------------------------------------------

def warp_volume(source, M, out_shape, order=0):
    """
    Warp a volume onto a grid of a given shape with a forward affine.

    Equivalent to the MATLAB call
    `imwarp(source, affine3d(M), 'nearest', 'OutputView', imref3d(out_shape))`.
    It is processed one slab at a time to limit memory use.

    **Parameters**

    - `source` : `np.ndarray`, 3-D.
    - `M` : `np.ndarray (4, 4)`.
      Forward affine, row-vector convention, 1-based. `M` from
      `Transformation.mat` goes individual -> atlas. For atlas -> individual
      pass `np.linalg.inv(M)`.
    - `out_shape` : tuple of 3 `int`.
      Shape of the output grid.
    - `order` : `int`, default `0`.
      `0` = nearest neighbour, `1` = linear.

    **Returns**

    `np.ndarray` with shape `out_shape` and the same dtype as `source`.
    Integer inputs stay integer.
    """
    M_to_src = np.linalg.inv(M)

    ni, nj, nk = out_shape
    src_f64 = source.astype(np.float64)
    warped = np.zeros(out_shape, dtype=np.float64)

    gj, gk = np.meshgrid(
        np.arange(nj, dtype=np.float64),
        np.arange(nk, dtype=np.float64),
        indexing='ij'
    )
    x_base = gj.ravel() + 1.0   # x = col   = dim2(j), 1-based
    z_base = gk.ravel() + 1.0   # z = slice = dim3(k), 1-based
    ones = np.ones(nj * nk, dtype=np.float64)

    for i in range(ni):
        y_slab = np.full(nj * nk, i + 1.0)   # y = row = dim1(i), 1-based

        # [x y z 1] * M_to_src
        pts_dst = np.stack([x_base, y_slab, z_base, ones], axis=1)
        pts_src = pts_dst @ M_to_src

        j_src = pts_src[:, 0] - 1.0
        i_src = pts_src[:, 1] - 1.0
        k_src = pts_src[:, 2] - 1.0

        slab = map_coordinates(
            src_f64, np.array([i_src, j_src, k_src]),
            order=order, mode='constant', cval=0.0
        )
        warped[i] = slab.reshape(nj, nk)

    if np.issubdtype(source.dtype, np.integer):
        warped = np.round(warped).astype(source.dtype)
    else:
        warped = warped.astype(source.dtype)

    return warped


def fit_to_shape(arr, target_shape):
    """
    Crop or zero-pad an array to a target shape.

    This absorbs the +-1 voxel rounding difference produced by
    `interpolate3d` when going back and forth between voxel sizes.

    **Parameters**

    - `arr` : `np.ndarray`.
    - `target_shape` : tuple of `int`.

    **Returns**

    `np.ndarray` with shape `target_shape` and the same dtype as `arr`.
    """
    result = np.zeros(target_shape, dtype=arr.dtype)
    sl = tuple(slice(0, min(a, t)) for a, t in zip(arr.shape, target_shape))
    result[sl] = arr[sl]
    return result
