# From MATLAB `.mat` volumes to `nii.gz`: a tutorial

This tutorial explains how the fUSI anatomic volume (`anatomic.mat`) and the Allen
atlas template (`allen_brain_atlas.mat`) are converted to `nii.gz`, and **why each
decision was taken**. The aim is that you can reproduce, check and, if needed,
change the conversion without having to reverse-engineer the code.

It was written for someone who knows MATLAB arrays well but has not worked with the
NIfTI header before. Every statement about the code was read from the scripts in
`src/`; statements about what a run prints are labelled **expected**, because this
document was written without executing anything.

> A runnable version of this tutorial is the notebook
> `TUT/migration_from_mat_to_niigz_updated.qmd`. The follow-up tutorial,
> `readme_transformations.md`, explains how to move data between subject and atlas
> space.

---

## 0. Where the code lives

| File (in `src/`) | Role |
|---|---|
| `mat_2_nifti/anatomic_2_nifti.py` | `anatomic.mat` -> `anatomic.nii.gz` + `anatomic.json` |
| `mat_2_nifti/atlas_mat_2_nifti.py` | `allen_brain_atlas.mat` -> one nii.gz + json per volume |
| `mat_2_nifti/nifti_geometry.py` | Shared helpers: direction string -> affine, origin rule, sform/qform, sidecar |
| `mat_2_nifti/mat_utils.py` | Helpers to inspect `matio` structures |
| `setup_path.py` | Puts every subfolder of `src/` on `sys.path` |

Note that `nifti_geometry.py` exists both in `src/mat_2_nifti/` and in `src/atlas/`.
The two copies were identical when this was written. Keep them identical, or keep
only one (see section 9).

Set up a notebook like this:

```python
import sys
from pathlib import Path

root_dir = Path("/data00/leonardo/github/FONDUTA")
src_dir = root_dir / "src"

sys.path.append(str(src_dir))             # so that `setup_path` can be found
from setup_path import add_src_to_path
add_src_to_path()                          # now every script in src/ is importable
```

`sys.path.insert(0, src_dir)` alone is **not** enough: Python never looks into
subfolders, so `from anatomic_2_nifti import ...` would fail with
`ModuleNotFoundError`. `append` (and not `insert(0, ...)`) is used so that installed
packages keep priority over files in `src/`.

---

## 1. What a NIfTI file is, compared with a MATLAB array

A MATLAB array is only numbers. `A(i,j,k)` knows nothing about millimetres, about
which way is "up", or where the animal is. A NIfTI file is the same array **plus a
header** that says how to turn a voxel index `(i, j, k)` into a position
`(x, y, z)` in millimetres in a world coordinate system.

Two conventions matter throughout:

1. **0-based vs 1-based.** MATLAB counts from 1, Python from 0. Voxel `(1,1,1)` in
   MATLAB is `[0,0,0]` in NumPy. This is why `funcSlice(3) = 10` means index `9` in
   Python.
2. **The world is RAS+.** nibabel (like most tools) expresses world coordinates so
   that `+x` points to the **R**ight, `+y` to the **A**nterior and `+z` to the
   **S**uperior side of the subject.

The mapping from voxel to world is a single 4x4 matrix, the **affine**:

```
[x]   [ a11 a12 a13 tx ] [i]
[y] = [ a21 a22 a23 ty ] [j]
[z]   [ a31 a32 a33 tz ] [k]
[1]   [  0   0   0   1 ] [1]
```

- The 3x3 block says, for each array axis, *which world direction it follows and how
  long a voxel is* (direction and voxel size).
- The last column `(tx, ty, tz)` is where voxel `(0,0,0)` sits in the world: the
  **origin**.

---

## 2. qform and sform: two ways to store the same affine

The NIfTI-1 header can store the voxel-to-world mapping in two places.

| | **qform** | **sform** |
|---|---|---|
| Stored as | Quaternion (`quatern_b/c/d`), offset (`qoffset_x/y/z`), voxel sizes (`pixdim`) and a handedness flag (`qfac`) | A full 3x4 matrix (`srow_x`, `srow_y`, `srow_z`) |
| Can represent | Rotation + translation + voxel scaling only | Any affine, including shear and oblique scaling |
| Code field | `qform_code` | `sform_code` |

The **code** says what the world space means. `0` = unknown (ignore this form),
`1` = scanner, `2` = aligned to another scan, `3` = Talairach, `4` = MNI.

How software chooses: most tools, including nibabel's `img.affine`, use the sform
when `sform_code > 0`, otherwise the qform, otherwise just `pixdim`. Because of this,
the safe practice is to **write both with the same affine**, so every viewer agrees.
That is what `save_nifti` does:

```python
img = nib.Nifti1Image(data, affine)
img.set_sform(affine, code=1)
img.set_qform(affine, code=1)
img.header.set_xyzt_units("mm")
```

Code `1` ("scanner") was chosen on purpose. It means "some local coordinate frame",
which is the honest description here. Codes `2`, `3` or `4` would claim that the
volume is already registered to an atlas, and it is not.

### The `qfac` flag and negative determinants

A quaternion can only describe a proper rotation (determinant +1). If the affine
flips handedness (determinant < 0), the qform stores that in `qfac` (`pixdim[0]`,
either `+1` or `-1`). Both forms still describe exactly the same affine. We will
meet one case with `qfac = +1` (the anatomic) and one with `qfac = -1` (the atlas).

---

## 3. What is inside the `.mat` files

### 3.1 `anatomic.mat`

Loaded with `matio`:

```python
anatomic = matio.load_from_mat(anatomic_mat_path)["anatomic"]
anatomic["Data"][0, 0].shape        # (158, 90, 19)
```

`matio` wraps each MATLAB field in a 1x1 object array, hence the `[0, 0]`. The helper
`_field(struct, name)` in `nifti_geometry.py` removes this wrapping.

| Field | Value (this dataset) | Used for |
|---|---|---|
| `Data` | `158 x 90 x 19` | The volume that is saved |
| `Direction` | `'DV.LR.AP'` | Orientation of the three array axes |
| `VoxelSize` | `[51.2 100 250]` (um) | Voxel sizes, converted to mm |
| `Planes` | `0, 0.1, ..., 1.8` | Not used for the affine, kept in the sidecar |
| `funcSlice` | `[79 45 10]` | `funcSlice(3)` is the plane used for the functional run |
| `oriData` | `158 x 90 x 528` | Raw data, only its shape is kept |
| `cropWin`, `cDim`, `Type`, `datapath`, `savepath` | | Kept in the sidecar only |

The acquisition pipeline explains why `funcSlice` matters: a multi-slice anatomic
volume is acquired, registered to the atlas, and then **one** of its slices is chosen
for the functional acquisition. Without `funcSlice(3)` we could not tell where that
slice sits in the anatomic volume.

### 3.2 `allen_brain_atlas.mat`

| Field | Value | Exported? |
|---|---|---|
| `Histology` | `160 x 264 x 228`, `uint8` | yes |
| `Regions` | `160 x 264 x 228`, `int16` (region ids) | yes |
| `Vascular` | `160 x 264 x 228`, `single` | yes |
| `VoxelSize` | `[50 50 50]` (um) | geometry |
| `Direction` | `'DV.AP.LR'` | geometry |
| `Lines`, `infoRegions` | structs | **not exported** (see section 9) |

---

## 4. The `Direction` string: from letters to an affine

`Direction = 'DV.LR.AP'` describes the three array axes, in order:

- axis 1 (rows, 158) runs **D -> V**,
- axis 2 (columns, 90) runs **L -> R**,
- axis 3 (planes, 19) runs **A -> P**.

The convention used by `_parse_direction` is: *the array index increases from the
first letter to the second letter of each pair.*

Dorsal/ventral are not RAS letters, so they are mapped with `D -> S` and `V -> I`
(assumption: the animal is held horizontally, dorsal side up). The resulting table
for the anatomic volume:

| Array axis | Increases toward | World axis | Voxel size (mm) |
|---|---|---|---|
| i (158) | V (= I) | `-z` | 0.0512 |
| j (90) | R | `+x` | 0.1 |
| k (19) | P | `-y` | 0.25 |

So the linear part of the affine, with one column per array axis, is:

```
        i        j       k
x  [  0       0.1      0     ]
y  [  0       0       -0.25  ]
z  [ -0.0512  0        0     ]
```

Its determinant is positive: a proper rotation, no mirroring.

For the atlas, `DV.AP.LR` gives:

| Array axis | Increases toward | World axis | Voxel size (mm) |
|---|---|---|---|
| i (160) | V (= I) | `-z` | 0.05 |
| j (264) | P | `-y` | 0.05 |
| k (228) | R | `+x` | 0.05 |

Here the determinant is **negative** (the third axis flips handedness), so the qform
needs `qfac = -1`. This is not a bug, it follows from the `DV.AP.LR` order stored in
the `.mat`. Some viewers warn about left-handed grids.

You can check the logic yourself, with no file at all:

```python
from nifti_geometry import build_affine
import nibabel as nib, numpy as np

aff, origin = build_affine("DV.LR.AP", [0.0512, 0.1, 0.25], (158, 90, 19))
print(nib.aff2axcodes(aff))            # expected: ('I', 'R', 'P')
print(np.linalg.det(aff[:3, :3]))      # expected: > 0

aff_a, _ = build_affine("DV.AP.LR", [0.05, 0.05, 0.05], (160, 264, 228))
print(nib.aff2axcodes(aff_a))          # expected: ('I', 'P', 'R')
print(np.linalg.det(aff_a[:3, :3]))    # expected: < 0
```

`nib.aff2axcodes` reports, for each array axis, the world direction the index
increases toward. It is the fastest sanity check you have.

### Voxel sizes: micrometres to millimetres

`VoxelSize` is in um, NIfTI viewers expect mm, so the code divides by 1000. The
third anatomic voxel size is `250 um = 0.25 mm`. See section 8 for why this is
(still) an open question.

---

## 5. The origin

Neither `.mat` file says where the origin is (bregma, the probe, a corner of the
Allen CCF...). The rule used for every **root volume** (a volume with no origin
information) is:

> The centre of the volume, voxel index `(shape - 1) / 2` (0-based), is placed at
> world `(0, 0, 0)` mm.

In `build_affine` this is two lines:

```python
origin = centre_voxel(shape)                       # (shape - 1) / 2
affine[:3, 3] = -affine[:3, :3] @ origin           # so that origin -> (0, 0, 0)
```

For even sizes the centre falls between two voxels, which gives half-voxel offsets.
For the anatomic, `origin = [78.5, 44.5, 9]`:

```
tx = -0.1    * 44.5 = -4.45
ty = +0.25   *  9   =  2.25
tz = +0.0512 * 78.5 =  4.0192
```

These are exactly the numbers shown in the ITK-SNAP header view of
`anatomic.nii.gz` (`srow_x = 0 0.1 0 -4.45`, `srow_y = 0 0 -0.25 2.25`,
`srow_z = -0.0512 0 0 4.0192`), which confirms that the code does what is described.

For the atlas, `origin = [79.5, 131.5, 113.5]`. **Expected** offsets:
`tx = -5.675`, `ty = +6.575`, `tz = +3.975`.

Three things to remember:

1. **Two centred volumes are not aligned with each other.** The anatomic centre and
   the atlas centre are different anatomical points. Loading both in a viewer and
   seeing them overlap is a coincidence. The real link between them is
   `Transformation.mat` (see `readme_transformations.md`).
2. **Derived volumes must not be centred on their own.** A single functional slice
   cut from the anatomic inherits the anatomic affine, shifted along the third axis
   (`slice_affine`). Centring it separately would put it in the wrong place.
3. **The origin can be changed later.** Both converters accept `origin_vox=(i, j, k)`
   (0-based). For the atlas, `origin_vox=(0, 0, 0)` gives the dorsal-anterior-left
   corner, which is the native origin of the Allen CCF *if* this atlas is the
   uncropped CCF (the 160x264x228 grid at 50 um looks like it, but this was not
   verified). A bregma voxel would be given the same way once known.

---

## 6. The array layout is kept as in MATLAB

The data are written **without any transpose**: the anatomic stays `(158, 90, 19)`
and the atlas `(160, 264, 228)`. The affine absorbs the axis order, which is the
point of having one. This keeps the Python arrays identical to the MATLAB ones,
index by index (apart from 0 vs 1-based), and makes every later step easier to
check.

> **Warning for older code.** An earlier version of the transformation scripts
> assumed the colleague's layout: anatomic `(90, 158, 19)` and atlas
> `(228, 160, 264)`. Files in the new layout are not compatible with that code. The
> scripts in `src/atlas/` were rewritten for the new layout. If you ever meet an old
> nii.gz in the old layout, convert it from the `.mat` again instead of transposing
> by hand.

Data types are preserved: `uint8` Histology, `int16` Regions, `float32` Vascular. The
anatomic is saved as `float32`.

---

## 7. Converting: the two functions

### 7.1 Anatomic

```python
from anatomic_2_nifti import anatomic_2_nifti

anatomic_img = anatomic_2_nifti(anatomic_path / "anatomic.mat")
```

- **Output location**: same folder and name as the `.mat`, i.e. `anatomic.nii.gz`
  and `anatomic.json` next to `anatomic.mat`. `out_path=` overrides it.
- `slice_step_mm=` overrides the voxel size of the third axis (default 0.25 mm).
- `origin_vox=` overrides the origin (default: the centre).
- `anatomic_2_nifti` is an alias of `anatomic_mat_to_nifti`.

**Expected printout** (the exact formatting may differ):

```
Data shape        : (158, 90, 19)
Direction string  : DV.LR.AP
Origin voxel (0b) : [78.5 44.5  9. ]
Axis codes        : ('I', 'R', 'P')
Zooms (mm)        : (0.0512, 0.1, 0.25)
det(affine[:3,:3]): > 0
qfac (pixdim[0])  : 1.0
qform == sform    : True
```

### 7.2 Atlas

```python
from atlas_mat_2_nifti import atlas_mat_2_nifti

atlas_imgs = atlas_mat_2_nifti(atlas_data_path / "allen_brain_atlas.mat")
atlas_imgs["Regions"].shape       # (160, 264, 228)
```

It writes three files next to the `.mat`, each with a sidecar:

```
allen_brain_atlas_histology.nii.gz / .json
allen_brain_atlas_regions.nii.gz   / .json
allen_brain_atlas_vascular.nii.gz  / .json
```

Options: `out_dir=`, `fields=("Histology", "Regions")` to export only some, and
`origin_vox=`.

**Expected printout for each volume:** axis codes `('I', 'P', 'R')`, negative
determinant, `qfac = -1.0`, `qform == sform: True`.

---

## 8. The json sidecar: keep what the header cannot hold

NIfTI has no place for most MATLAB fields, and some of them are essential later.
Each nii.gz gets a json of the same name with a single top-level key, `attr`.

For the anatomic (values from the dataset used here):

```json
{
  "attr": {
    "VoxelSize": [[51.2, 100.0, 250.0]],     // um, original values
    "oriData_shape": [158, 90, 528],
    "Type": "volume",
    "Direction": "DV.LR.AP",
    "datapath": "...", "savepath": "...",
    "Data_shape": [158, 90, 19],
    "Planes": [[0.0, 0.1, ..., 1.8]],
    "cDim": 3.0,
    "cropWin": [[1.0, 1.0], [90.0, 158.0]],
    "funcSlice": [[79.0, 45.0, 10.0]],       // MATLAB, 1-based
    "origin": "...",
    "origin_vox_at_world_zero": [78.5, 44.5, 9.0]
  }
}
```

Things to know when you read it back:

- Values are nested (`[[...]]`) and floats (`10.0`), because of how `matio` returns
  MATLAB matrices. The loaders in `src/atlas/fusi_transform.py` flatten them and cast
  `funcSlice(3)` to an integer.
- `funcSlice` keeps the **MATLAB 1-based** values. The third number, `10`, is
  `[:, :, 9]` in Python.
- `Data_shape` is used later to **validate** that the nii.gz has the layout the code
  expects.

The atlas sidecars hold `Field`, `VoxelSize`, `Direction`, `Data_shape`, `dtype` and
the origin note. `Direction` and `VoxelSize` are read from the sidecar by the
transformation scripts, so **never delete the json files**.

---

## 9. Checking the result, and open issues

### How to check a conversion

1. `nib.aff2axcodes(img.affine)`: `('I','R','P')` for the anatomic, `('I','P','R')`
   for the atlas.
2. `img.header.get_zooms()`: `(0.0512, 0.1, 0.25)` and `(0.05, 0.05, 0.05)`.
3. `qform == sform` is `True`; `qfac` is `+1` (anatomic) and `-1` (atlas).
4. Open the file in ITK-SNAP (Image Layer Inspector, "Metadata" tab) and compare
   `srow_*`, `qoffset_*` and the codes with the numbers above. In ITK-SNAP the
   labels at the borders of the views must read **S** at the top and **I** at the
   bottom of the coronal and sagittal views. ITK-SNAP draws R on the left of the
   screen (radiological convention); that is not a flip.
5. In the notebook, `pqnii(...)` shows a quick interactive viewer.

### Open issues (none is a bug in the files)

1. **Third-axis spacing: 0.25 mm or 0.1 mm?** `VoxelSize(3) = 250 um`, but `Planes`
   steps by 0.1 mm. The most plausible reading is that 250 um is the slice
   thickness (elevation beam width) and 0.1 mm the centre-to-centre step, which
   would mean overlapping slices and a true extent of 1.8 mm rather than 4.5 mm.
   The header currently uses 0.25 mm because **the registration in
   `Transformation.mat` was done with 250 um** (the MATLAB code hard-codes it), so
   this choice is consistent with the existing registrations. To settle it you need
   to know how the planes were acquired (motor step) and what the 250 um refers to.
   `slice_step_mm=0.1` changes only the header, and the original values stay in the
   sidecar either way.
2. **D -> S.** The mapping of dorsal to superior is an assumption that cannot be
   checked from the file.
3. **Arbitrary origin**, discussed in section 5.
4. **`infoRegions` and `Lines`** of the atlas are not exported. `infoRegions`
   probably holds the names of the region ids, which a viewer needs to label
   `Regions`. Not checked.
5. **Duplicate `nifti_geometry.py`** in `src/atlas/` and `src/mat_2_nifti/`. Whichever
   folder comes first on `sys.path` wins, silently. Keep one copy.
6. **`src/atlas/load_atlas.py`** loads `allen_histology.nii.gz`, `allen_vascular.nii.gz`
   and `allen_regions.nii.gz` (older names, via ConfUSIus). The converter writes
   `allen_brain_atlas_*.nii.gz`. They are different files, do not mix them up.

---

## 10. Summary

1. A NIfTI file = array + affine. The affine is stored twice (qform and sform);
   write both, identical.
2. The orientation comes from the `Direction` string, the voxel size from
   `VoxelSize` (um -> mm), and the origin is a documented choice: the volume centre.
3. The array keeps the MATLAB layout, and the affine absorbs the axis order.
4. A json sidecar keeps everything the header cannot hold, especially `funcSlice`.
5. Check with `aff2axcodes`, the zooms, `qform == sform`, and ITK-SNAP.
