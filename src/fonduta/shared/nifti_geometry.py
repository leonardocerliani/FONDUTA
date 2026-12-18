"""
Shared helpers to turn MATLAB fUSI and atlas arrays into nii.gz files with a
well-defined qform and sform.

They are used by `fonduta.mat_2_nifti` (`anatomic_mat_2_nifti`,
`atlas_mat_2_nifti`) and `fonduta.transformations` (`atlas2individual`,
`individual2atlas`, `fusi_transform`), so that all volumes follow the same
rules:

- Every root volume (a volume with no explicit origin information) has its
  centre, voxel index `(shape - 1) / 2`, placed at world `(0, 0, 0)` mm.
- A volume derived from a root volume (e.g. a functional slice) is not
  centred on its own. It inherits the affine of its parent.
- sform and qform are set to the same affine, with code 1 (scanner / local
  frame).
"""
import json
from pathlib import Path

import nibabel as nib
import numpy as np

# Letter -> (RAS axis index, sign). The array index INCREASES toward this letter.
_TOWARD = {"R": (0, +1), "L": (0, -1),
           "A": (1, +1), "P": (1, -1),
           "S": (2, +1), "I": (2, -1)}
_OPPOSITE = {"R": "L", "L": "R", "A": "P", "P": "A", "S": "I", "I": "S",
             "D": "V", "V": "D"}
# Dorsal/ventral mapped onto RAS (assumes D ~ S, V ~ I)
_DV_TO_RAS = {"D": "S", "V": "I"}

ORIGIN_NOTE = ("No origin information in the mat file. By default the volume "
               "centre, voxel index (shape-1)/2 (0-based), is placed at world "
               "(0, 0, 0) mm. Arbitrary local frame (sform/qform code 1).")


def _field(struct, name):
    """
    Get a field of a `matio` struct, unwrapping its 1x1 object arrays.

    **Parameters**

    - `struct` : `matio` struct (dict-like).
    - `name` : `str`. Field name.

    **Returns**

    The plain value of the field.
    """
    v = struct[name]
    while isinstance(v, np.ndarray) and v.dtype == object and v.size == 1:
        v = v.item()
    return v


def _json_safe(v):
    """
    Convert a value coming from `matio` into something json can serialise.

    Char arrays become strings, empty arrays (MATLAB `[]`) become `None`,
    1x1 arrays and NumPy scalars become Python scalars, and other arrays
    become (nested) lists.
    """
    if isinstance(v, np.ndarray):
        if v.dtype.kind in ("U", "S"):          # char array -> plain string
            return str(v.squeeze())
        if v.size == 0:                          # MATLAB [] -> null
            return None
        if v.size == 1:                          # 1x1 array -> scalar
            return _json_safe(v.reshape(-1)[0])
        return v.tolist()
    if isinstance(v, np.generic):
        return v.item()
    if isinstance(v, bytes):
        return v.decode()
    return v


def _parse_direction(direction):
    """
    Translate a direction string into RAS axes and signs.

    For example `"DV.LR.AP"` gives one `(ras_axis, sign)` pair for each of the
    array axes 0, 1, 2. The array index increases from the first to the second
    letter of each pair. Dorsal is mapped to S and ventral to I.
    """
    pairs = direction.split(".")
    assert len(pairs) == 3, f"Unexpected Direction: {direction!r}"
    out = []
    for p in pairs:
        start, end = p[0], p[1]
        assert _OPPOSITE[start] == end, f"Pair {p!r} is not a valid axis"
        end = _DV_TO_RAS.get(end, end)
        out.append(_TOWARD[end])
    assert sorted(a for a, _ in out) == [0, 1, 2], "Axes are not unique"
    return out


def centre_voxel(shape):
    """
    Index of the volume centre.

    **Parameters**

    - `shape` : tuple of `int`.

    **Returns**

    `np.ndarray (3,)`: `(shape - 1) / 2`, 0-based and possibly fractional.
    """
    return (np.array(shape, dtype=float) - 1) / 2.0


def build_affine(direction, vox_mm, shape, origin_vox=None):
    """
    Build the affine that maps voxel `(i, j, k)` to world `(x, y, z)` in mm
    (RAS+).

    **Parameters**

    - `direction` : `str`.
      E.g. `"DV.LR.AP"`. The index increases from the first to the second
      letter of each pair.
    - `vox_mm` : array-like of 3 `float`.
      Voxel size along each array axis, in mm.
    - `shape` : tuple of 3 `int`.
      Shape of the volume.
    - `origin_vox` : `(i, j, k)`, optional.
      0-based voxel index placed at world `(0, 0, 0)`.
      Default: the volume centre.

    **Returns**

    A tuple `(affine, origin)`: the `4 x 4` affine and the origin voxel that
    was actually used.
    """
    axes = _parse_direction(direction)
    affine = np.zeros((4, 4))
    affine[3, 3] = 1.0
    # Column n of the linear part = world direction of array axis n * voxel size
    for n, (ras_axis, sign) in enumerate(axes):
        affine[ras_axis, n] = sign * vox_mm[n]

    origin = centre_voxel(shape) if origin_vox is None else np.asarray(origin_vox, float)
    affine[:3, 3] = -affine[:3, :3] @ origin
    return affine, origin


def slice_affine(parent_affine, plane_index):
    """
    Affine of a single plane cut out of a parent volume along the third axis.

    A derived volume is not centred on its own: it inherits the affine of its
    parent. Voxel `k = 0` of the slice is voxel `k = plane_index - 1` of the
    parent, so the translation moves by `(plane_index - 1) * (third column)`.

    **Parameters**

    - `parent_affine` : `np.ndarray (4, 4)`.
      Affine of the full volume (e.g. `anatomic.nii.gz`).
    - `plane_index` : `int`.
      1-based plane number (MATLAB convention, as in `funcSlice(3)`).

    **Returns**

    `np.ndarray (4, 4)`: the affine of the slice.
    """
    affine = np.array(parent_affine, dtype=float, copy=True)
    affine[:3, 3] += (int(plane_index) - 1) * affine[:3, 2]
    return affine


def save_nifti(data, affine, out_path, code=1):
    """
    Save an array as nii.gz with sform and qform set to the same affine.

    **Parameters**

    - `data` : `np.ndarray`.
    - `affine` : `np.ndarray (4, 4)`.
    - `out_path` : `str` or `Path`.
    - `code` : `int`, default `1`.
      Code of both forms (`1` = scanner / local frame).

    **Returns**

    The saved `nibabel.Nifti1Image`. Spatial units are mm.
    """
    img = nib.Nifti1Image(data, affine)
    img.set_sform(affine, code=code)   # 1 = scanner / local frame
    img.set_qform(affine, code=code)
    img.header.set_xyzt_units("mm")
    nib.save(img, str(out_path))
    return img


def sidecar_path(out_path):
    """
    Path of the json sidecar of a nii.gz (`x.nii.gz` -> `x.json`).

    **Parameters**

    - `out_path` : `str` or `Path`.

    **Returns**

    `Path`.
    """
    out_path = Path(out_path)
    name = out_path.name
    stem = name[:-len(".nii.gz")] if name.endswith(".nii.gz") else out_path.stem
    return out_path.with_name(stem + ".json")


def write_sidecar(out_path, content):
    """
    Write a dict as json next to a nii.gz.

    **Parameters**

    - `out_path` : `str` or `Path`. The nii.gz the sidecar belongs to.
    - `content` : `dict`. Must be json serialisable.

    **Returns**

    `Path` of the json file.
    """
    json_path = sidecar_path(out_path)
    with open(json_path, "w") as f:
        json.dump(content, f, indent=2)
    return json_path


def print_check(img, affine):
    """
    Print the header information that matters for qform and sform.

    It shows the axis codes, zooms, the determinant of the affine, `qfac`
    (`-1` when the determinant is negative), the coded sform and qform, and
    whether the two agree.

    **Parameters**

    - `img` : `nibabel.Nifti1Image`.
    - `affine` : `np.ndarray (4, 4)`. The affine used to save `img`.
    """
    print("Axis codes        :", nib.aff2axcodes(img.affine))
    print("Zooms (mm)        :", img.header.get_zooms())
    print("det(affine[:3,:3]):", np.linalg.det(affine[:3, :3]))  # < 0 -> qfac = -1
    print("qfac (pixdim[0])  :", img.header["pixdim"][0])
    print("sform (code)      :\n", img.header.get_sform(coded=True))
    print("qform (code)      :\n", img.header.get_qform(coded=True))
    print("qform == sform    :", np.allclose(img.header.get_qform(),
                                             img.header.get_sform()))
