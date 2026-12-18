#!/usr/bin/env bash
# One-off: move src/ into the fonduta package layout, install it in editable
# mode in .venv_fonduta, check the imports and regenerate the atlas NIfTIs.
# Run from anywhere:  bash /data00/leonardo/github/FONDUTA/reorganize.sh
# Delete this file once it has run successfully.
set -euo pipefail

ROOT=/data00/leonardo/github/FONDUTA
SRC="$ROOT/src"
PKG="$SRC/fonduta"
PY="$ROOT/.venv_fonduta/bin/python"

echo "== 1. move files into src/fonduta/"
# move SRC DST, only if SRC exists (so the script can be re-run safely)
move() { if [ -e "$1" ]; then mv "$1" "$2"; echo "  $1 -> $2"; fi; }

mkdir -p "$PKG/shared" "$PKG/mat_2_nifti" "$PKG/transformations"
move "$SRC/pqnii.py"                      "$PKG/pqnii.py"
move "$SRC/atlas/nifti_geometry.py"       "$PKG/shared/nifti_geometry.py"
move "$SRC/mat_2_nifti/anatomic_2_nifti.py"  "$PKG/mat_2_nifti/anatomic_mat_2_nifti.py"
move "$SRC/mat_2_nifti/atlas_mat_2_nifti.py" "$PKG/mat_2_nifti/atlas_mat_2_nifti.py"
move "$SRC/mat_2_nifti/mat_utils.py"         "$PKG/mat_2_nifti/mat_utils.py"
for f in atlas2individual.py individual2atlas.py fusi_transform.py load_atlas.py; do
    move "$SRC/atlas/$f" "$PKG/transformations/$f"
done
move "$SRC/atlas_data" "$PKG/atlas_data"

echo "== 2. remove what is no longer needed"
rm -f "$SRC/mat_2_nifti/nifti_geometry.py"   # duplicate of shared/nifti_geometry.py
rm -f "$SRC/setup_path.py"
rm -rf "$SRC/atlas" "$SRC/mat_2_nifti" "$SRC/__pycache__"
find "$PKG" -name __pycache__ -type d -prune -exec rm -rf {} +

echo "== 3. editable install in .venv_fonduta"
if command -v uv >/dev/null 2>&1; then
    uv pip install --python "$PY" -e "$ROOT"
else
    "$PY" -m pip install -e "$ROOT"
fi

echo "== 4. smoke test of the import styles"
"$PY" - <<'EOF'
import fonduta
from fonduta.mat_2_nifti import anatomic_mat_2_nifti, atlas_mat_2_nifti
from fonduta.transformations import atlas2individual, individual2atlas, load_atlas
from fonduta.pqnii import pqnii
from fonduta.shared.nifti_geometry import build_affine, slice_affine
from fonduta.mat_2_nifti.mat_utils import matio_to_dict, matio_show_dict
assert fonduta.mat_2_nifti.anatomic_mat_2_nifti is anatomic_mat_2_nifti
assert fonduta.transformations.atlas2individual is atlas2individual
assert fonduta.pqnii.pqnii is pqnii
print("fonduta imported from:", fonduta.__file__)
print("all import styles OK")
EOF

echo "== 5. allen.mat -> allen_{histology,regions,vascular}.nii.gz"
ATLAS="$PKG/atlas_data"
"$PY" -c "from fonduta.mat_2_nifti import atlas_mat_2_nifti; atlas_mat_2_nifti('$ATLAS/allen.mat')" > /dev/null
for f in histology regions vascular; do
    test -f "$ATLAS/allen_$f.nii.gz" && test -f "$ATLAS/allen_$f.json"
done
rm -f "$ATLAS"/allen_brain_atlas_*.nii.gz "$ATLAS"/allen_brain_atlas_*.json
"$PY" -c "from fonduta.transformations import load_atlas; a = load_atlas(); print('load_atlas OK:', a['histology_path'])"

echo "== done. Final layout:"
find "$SRC" \( -name __pycache__ -o -name '*.egg-info' \) -prune -o -print | sort
