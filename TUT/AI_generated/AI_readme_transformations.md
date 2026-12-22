# Moving between subject space and atlas space: a tutorial

This tutorial explains how the fUSI anatomic volume, the functional slice and the
Allen atlas are related through `Transformation.mat`, how the original MATLAB tools
(`individual2atlas.m`, `atlas2individual.m`, `interpolate3D.m`, `permuteScan.m`) work,
and how the Python port in `src/fonduta/transformations/` reproduces them on the
`nii.gz` files created in the first tutorial (`readme_import_from_matlab_to_nifti.md`).

Every statement about the code was read from the scripts in
`src/fonduta/transformations/`. Statements about what a run prints are labelled
**expected**: this document was written without executing anything.

> A notebook version with the code cells is
> `TUT/transformation_to_and_from_atlas.qmd`.

---

## 0. The acquisition pipeline, and what we want from it

1. A **multi-slice anatomic** volume is acquired (`anatomic.mat`).
2. A custom MATLAB tool registers it to the Allen atlas and returns
   `Transformation.mat`. **The registrations are done and cannot be repeated**, so
   the Python code must reproduce the MATLAB behaviour exactly.
3. **One** slice of the anatomic is chosen, and the functional run is acquired only
   from that slice. Its number is `funcSlice(3)` (stored in `anatomic.json`).

There are two directions of use:

| Direction | Input | Output | Purpose |
|---|---|---|---|
| **atlas -> individual** (main goal) | atlas volume (e.g. `Regions`) | the single functional slice, shape `(158, 90, 1)` | see which Allen regions fall on the slice we acquired |
| **individual -> atlas** | anatomic volume, or only the functional slice | a volume with the atlas shape `(160, 264, 228)` | see where our slice sits in the atlas, and which atlas planes it covers |

---

## 1. The ingredients

### 1.1 The two volumes, as nii.gz in MATLAB layout

| | anatomic | atlas |
|---|---|---|
| Shape | `(158, 90, 19)` | `(160, 264, 228)` |
| `Direction` | `DV.LR.AP` | `DV.AP.LR` |
| Voxel size (um) | `51.2, 100, 250` | `50, 50, 50` |

The arrays are **not transposed** with respect to MATLAB. Axis 1 is always the
dorsal-ventral one, but axes 2 and 3 are swapped between the two volumes (L-R and
A-P in the anatomic, A-P and L-R in the atlas). That is what `permuteScan` fixes.

Direction, voxel sizes and `funcSlice` are read from the json sidecars, so each
nii.gz needs its `.json` next to it.

### 1.2 `Transformation.mat`

```
Transf.M          4x4   the affine
Transf.size       [160 264 228]   shape of the atlas the registration was made on
Transf.VoxelSize  [50 50 50]      um
Transf.scale      [1.02 1.12 0.95]   (not used by the Python port)
```

```
M = [  0.9975  -0.1909   0.0827   0
       0.2342   1.0965  -0.0194   0
      -0.0723   0.0321   0.9467   0
     101.8549 -13.3002  24.8968   1 ]
```

Three properties of `M` explain most of the code:

1. **It is applied to row vectors:** `[x y z 1] * M`. The translation sits in the
   **last row**, not in the last column. This is the MATLAB `affine3d` convention
   and is the transpose of the column-vector affines used by NIfTI.
2. **It works in voxel indices, not in millimetres, and they are 1-based.** `M` does
   not know about the origin of the NIfTI header. This is why the choice of origin
   in the first tutorial does not affect the registration.
3. **It is individual -> atlas.** It maps points of the *anatomic resampled to the
   atlas voxel size and axis order* onto the atlas grid.

`Transf.size` is used as a safety check: the atlas nii.gz must have exactly this
shape, otherwise the code stops with a clear error.

### 1.3 The x / y / z naming of MATLAB

In `imwarp`, for an array indexed `(dim1, dim2, dim3)`:

```
x  <->  dim2  (columns)
y  <->  dim1  (rows)
z  <->  dim3  (planes)
```

So the first two components of `[x y z 1]` are *swapped* with respect to the array
indices. In `warp_volume` this shows up as `x_base` from `j`, `y_slab` from `i`, and
the source indices `(i_src, j_src, k_src)` taken from `(y, x, z)`.

---

## 2. The pipeline step by step

### 2.1 `permuteScan` and `interpolate3D`: put the anatomic on the atlas grid

`M` was computed for an anatomic that has **the atlas axis order and the atlas voxel
size**. So the anatomic is first prepared:

**Step 1, permute** (`permute_scan`). From `DV.LR.AP` to `DV.AP.LR`: axes 2 and 3
are exchanged, no flips are needed. The shape goes from `(158, 90, 19)` to
`(158, 19, 90)` and the voxel sizes from `(51.2, 100, 250)` to `(51.2, 250, 100)`.

The matching rule: a letter pair is the same axis if it is equal (`LR` = `LR`),
and the same axis *flipped* if it is reversed (`LR` vs `RL`). A flip reverses that
array axis with `np.flip`.

**Step 2, resample** (`interpolate3d`) to 50 um. For each axis the new length is

```
n_new = round((n - 1) * voxel / target_voxel) + 1
```

so for the anatomic:

```
axis 1:  round(157 * 51.2 / 50) + 1 = 162
axis 2:  round( 18 * 250  / 50) + 1 =  91
axis 3:  round( 89 * 100  / 50) + 1 = 179
```

giving the intermediate grid **(162, 91, 179)**. The sample positions are
`arange(n_new) * (target / voxel)`, in voxel units from the first sample. Voxels
outside the data are 0.

### 2.2 Warping: `imwarp` becomes `warp_volume`

`warp_volume(source, M, out_shape, order)` creates an output grid and, **for every
output voxel**, looks up where it comes from in the source. For each output point
`p_out = [x y z 1]` it computes `p_src = p_out * inv(M)` and interpolates the source
there. It runs one slab at a time to limit memory.

Because it always uses the inverse internally, the argument is the *forward* affine
of the warp you want:

| Direction | Call | Source | Output grid |
|---|---|---|---|
| individual -> atlas | `warp_volume(anat_resampled, M, atlas_shape)` | anatomic at 50 um | `(160, 264, 228)` |
| atlas -> individual | `warp_volume(atlas, inv(M), interp_shape)` | atlas | `(162, 91, 179)` |

Integer inputs stay integer, which is what keeps `Regions` as labels.

### 2.3 Going back to the anatomic grid (atlas -> individual only)

After warping, the atlas lives on the intermediate grid `(162, 91, 179)`, in atlas
axis order and at 50 um. To reach the anatomic grid:

1. `permute_scan` from `DV.AP.LR` back to `DV.LR.AP` -> `(162, 179, 91)`.
2. `interpolate3d` to `(51.2, 100, 250)` um:
   `round(161*50/51.2)+1 = 158`, `round(178*50/100)+1 = 90`,
   `round(90*50/250)+1 = 19`, i.e. `(158, 90, 19)`.
3. `fit_to_shape` crops or zero-pads to the exact anatomic shape. This only absorbs a
   possible +-1 voxel rounding difference.

### 2.4 The complete recipes

**atlas -> individual** (as `atlas2individual.m`):

```
atlas  --warp_volume(inv(M))-->  intermediate grid (162, 91, 179)
       --permute_scan-->  --interpolate3d-->  --fit_to_shape-->  (158, 90, 19)
       --take plane funcSlice(3)-->  (158, 90, 1)          [mode="slice"]
```

**individual -> atlas** (as `individual2atlas.m`):

```
anatomic (158, 90, 19) --permute_scan--> --interpolate3d--> (162, 91, 179)
         --warp_volume(M)-->  atlas grid (160, 264, 228)
```

All the steps of the second recipe are the first one in reverse, and both use the
same `M`.

---

## 3. The functional slice

### 3.1 Which plane? `funcSlice(3)`

Both functions, in `mode="slice"`, take the plane from the sidecar:

```python
func = attr["funcSlice"]               # e.g. [[79.0, 45.0, 10.0]]
func_plane = int(round(_flat(func)[2]))   # 10, 1-based
```

- It is **1-based** (MATLAB). Plane 10 is `[:, :, 9]` in Python.
- `slice_index=` overrides it in both functions (also 1-based).
- If `funcSlice` is missing and `slice_index` is not given, the code raises an error.
  It never guesses.
- A value outside `1..19` raises an error when the anatomic is loaded.

In `mode="slice"` the terminal prints a block like this (**expected** format; the
numbers depend on your file):

```
  ============================================================
  SLICE MODE: plane 10 of 19 (1-based; index 9 in Python)
  chosen from: funcSlice(3) in the anatomic sidecar
  position   : 2.250 mm from the first plane along the third axis
  ============================================================
```

### 3.2 The geometry of a single slice: `slice_affine`

A slice cut from the anatomic is a **derived** volume. It must not be centred on its
own (that would put it in the wrong place); it inherits the anatomic affine and only
the translation changes, because voxel `k = 0` of the slice is voxel
`k = plane - 1` of the parent:

```python
affine[:3, 3] += (plane - 1) * affine[:3, 2]
```

For plane 10 this moves the origin by `9 * 0.25 = 2.25 mm` along the third affine
column (which points to `-y`). The in-plane axes are unchanged. The slice keeps the
orientation `('I', 'R', 'P')` and has shape `(158, 90, 1)`, with sform = qform and
code 1.

Consequence: the output of `atlas2individual(..., mode="slice")` overlays on
`anatomic.nii.gz` and on a one-plane copy of the anatomic **voxel for voxel**.

### 3.3 A note on `prepPDI_mean.nii.gz`

An image created outside these tools, such as `prepPDI_mean.nii.gz`, was saved with
shape `(90, 158, 1)`, i.e. **transposed** with respect to the anatomic plane
`(158, 90)`, and its header must not be trusted. The functions do not guess:
`individual2atlas(slice_data=...)` accepts only `(158, 90)` or `(158, 90, 1)` and
raises an error (with a hint) for `(90, 158)`. If you know the image is a pure
transpose of the anatomic plane, transpose it yourself:

```python
arr = np.asarray(nib.load(path).dataobj)[:, :, 0].T      # (90,158) -> (158,90)
```

and check the result by overlay. Whether there is a flip as well cannot be decided
from the file.

---

## 4. Atlas -> slice: use it

```python
from fonduta.transformations import atlas2individual

imgs = atlas2individual(
    atlas=atlas_dir / "allen_regions.nii.gz",
    anatomic=anatomic_dir / "anatomic.nii.gz",
    transf=anatomic_dir / "Transformation.mat",
    mode="slice",
)
regions = imgs["Regions"]["image"]   # nibabel image, shape (158, 90, 1)
regions_path = imgs["Regions"]["path"]  # saved nii.gz (None if save=False)
```

- `atlas` can be a list: `[regions_path, histology_path, vascular_path]`. The result
  is a dict keyed by field name (`"Regions"`, `"Histology"`, ...), each a dict
  with `"image"` and `"path"`.
- **Interpolation:** `"nearest"` by default. It keeps `Regions` as integer ids (a
  linear interpolation would invent labels that do not exist) and is what the MATLAB
  code does. With `"linear"` a warning is printed for integer inputs.
- **Output files**, in the folder of the anatomic (change with `out_dir=`):
  `slice_atlas_2_anatomic_<Field>.nii.gz` + `.json`.
  `mode="volume"` gives `vol_atlas_2_anatomic_<Field>.nii.gz`, shape `(158, 90, 19)`,
  with the anatomic affine.
- The sidecar records the source files, `plane_index_1based`, the interpolation and
  the origin rule.

**What the slice contains.** Our acquisition slice is 250 um thick, the atlas planes
are 50 um. The result is the atlas label **at the position of the slice**, taken by
nearest neighbour, as MATLAB does. It is not a vote over the 250 um. To see *all*
the atlas planes the slice covers, use the other direction (section 5), which
produces a slab.

---

## 5. Individual -> atlas: use it

```python
from fonduta.transformations import individual2atlas

res = individual2atlas(
    anatomic=anatomic_dir / "anatomic.nii.gz",
    template=atlas_dir / "allen_histology.nii.gz",
    transf=anatomic_dir / "Transformation.mat",
    mode="slice",
)
res["image"]    # slice in atlas space, shape (160, 264, 228), float32
res["mask"]     # atlas voxels covered by the slice, same shape, uint8
res["image_path"], res["mask_path"]   # saved files (None if save=False)
```

- In `mode="slice"` the plane is **embedded in a zero volume** at `funcSlice(3)` and
  then handled like a volume (as in the MATLAB code). Since the whole volume is
  warped, the one-plane slice becomes a **slab** in atlas space.
- **Slab thickness:** with the default `interpolation="nearest"`, 250 um at 50 um is
  about **5 atlas planes** (**expected**). Because `M` contains rotation and scaling,
  the slab can be slightly oblique. With `"linear"` (the MATLAB default) the slab is
  wider and its intensity fades toward the edges.
- **The mask** is made by warping a volume that is 1 on the slice and 0 elsewhere
  through the same steps. It shows the exact coverage, independently of the image
  intensity (an image can be 0 *inside* the slab). The function prints the number of
  covered voxels and their extent along each atlas axis.
- `template` is any atlas nii.gz. It defines the output grid, the affine, the
  direction and the voxel size. The output has the **affine of the template**, so
  it overlays on the atlas volumes directly.
- `slice_data=` lets you push another image defined on the slice (e.g. a functional
  mean) instead of the anatomic plane. It changes the pixel values, not the plane
  position. If the functional acquisition was not made on the plane given by
  `funcSlice(3)`, the placement would be wrong without any warning; check
  `plane_index_1based` in the output sidecar.
- Output files: `slice_anatomic_2_atlas.nii.gz`, `slice_anatomic_2_atlas_mask.nii.gz`
  (slice mode) or `vol_anatomic_2_atlas.nii.gz` (volume mode), with sidecars.
  `mode="volume"` uses linear interpolation by default.

---

## 6. Checking the results

Run these checks after any new subject.

1. **Shapes.** Atlas input `(160, 264, 228)` (an error is raised if it differs from
   `Transf.size`). `atlas2individual` slice output `(158, 90, 1)`;
   `individual2atlas` output `(160, 264, 228)`.
2. **Axis codes.** `nib.aff2axcodes(img.affine)` is `('I', 'R', 'P')` for the
   slice and `('I', 'P', 'R')` for outputs in atlas space. `qform == sform` is
   `True` in the printed check.
3. **The plane message** shows the expected plane (10 for this dataset).
4. **Labels.** The values in the `Regions` slice must be a subset of the values in
   the atlas `Regions` volume (no new numbers):
   ```python
   set(np.unique(regions.get_fdata())) <= set(np.unique(atlas_regions))
   ```
5. **Visual overlay.** Load the one-plane copy of the anatomic
   (`anatomic_func_slice.nii.gz`, see below) as the image and
   `slice_atlas_2_anatomic_Regions.nii.gz` as overlay (ITK-SNAP as a segmentation, or
   `pqnii(image_path=..., overlay_path=...)`). The region outlines must follow the
   anatomy of the slice.
6. **Reverse check.** In atlas space, `slice_anatomic_2_atlas_mask.nii.gz` must be
   non-zero, and the slab must sit where the atlas slice of step 5 comes from.
7. **Round trip.** Take `mode="volume"` in both directions; the labels of `Regions`
   should be roughly preserved apart from the boundary voxels.

To get the one-plane copy of the anatomic for the visual check:

```python
def extract_func_slice(anatomic_path, out_path=None, slice_index=None):
    anatomic_path = Path(anatomic_path)
    img = nib.load(str(anatomic_path))
    if slice_index is None:
        sidecar = anatomic_path.with_name(anatomic_path.name.replace(".nii.gz", ".json"))
        func = np.asarray(json.load(open(sidecar))["attr"]["funcSlice"]).ravel()
        slice_index = int(round(func[2]))
    data = np.asarray(img.dataobj)[:, :, slice_index - 1:slice_index]
    affine = img.affine.copy()
    affine[:3, 3] += (slice_index - 1) * affine[:3, 2]     # same as slice_affine
    out = nib.Nifti1Image(data, affine)
    out.set_sform(affine, code=1); out.set_qform(affine, code=1)
    if out_path is not None:
        nib.save(out, str(out_path))
    return out
```

---

## 7. Pitfalls and what to keep in mind

1. **Old layouts.** The previous scripts assumed the nii in a transposed layout
   (anatomic `(90, 158, 19)`, atlas `(228, 160, 264)`). The current scripts need the
   files from the converters of the first tutorial (MATLAB layout, sidecars). Do not
   mix them.
2. **Sidecars are mandatory.** `Direction`, `VoxelSize`, `Data_shape`, `funcSlice` and
   `Field` come from them.
3. **`M` is for the 3rd axis voxel size of 250 um.** The registration was computed
   with `250 um` along the plane axis, hard-coded in the MATLAB code. The header uses
   0.25 mm for the same reason. Do not change the third voxel size without
   reconsidering `M` (see the open issue in the first tutorial).
4. **Dorsal = superior** is an assumption for the nii header only. It does not enter
   the transformation, which works on the `Direction` letters.
5. **`fonduta.transformations.load_atlas`** loads `allen_histology.nii.gz`,
   `allen_regions.nii.gz` and `allen_vascular.nii.gz` from `src/fonduta/atlas_data/`
   through ConfUSIus. They are the files made by `atlas_mat_2_nifti` from `allen.mat`.
6. **Memory and time.** `warp_volume` loops over the first axis of the output
   grid; it is slow for large volumes but uses little memory.
7. **Not run.** None of the code in these tutorials was run while writing them. The
   numbers marked **expected** are derived from the code, and the first run should
   confirm them.

---

## 8. Summary

1. `M` maps the anatomic, *resampled to 50 um and permuted to the atlas axis order*,
   onto the atlas grid. It uses row vectors and 1-based voxel indices.
2. `permute_scan` + `interpolate3d` prepare the anatomic; `warp_volume` applies `M`
   (individual -> atlas) or `inv(M)` (atlas -> individual).
3. The functional plane is `funcSlice(3)` from the sidecar (1-based). The slice affine
   is the anatomic affine shifted by `(plane - 1)` times the third column.
4. atlas -> slice returns **one** plane with integer labels (nearest neighbour).
   slice -> atlas returns a **slab** (about 5 atlas planes) and a coverage mask.
5. Verify by shapes, axis codes, label sets and overlays.
