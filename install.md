## venv
```bash
uv venv .venv_fonduta --python ">=3.14"
source .venv_fonduta/bin/activate
uv pip install -r requirements.txt
```

## dev
Install the `fonduta` package in editable mode (once). Edits to `src/fonduta/` are
picked up without reinstalling (restart the Python kernel to reload them).
```bash
uv pip install -e .
```

Then, in Python:
```python
import fonduta
img = fonduta.mat_2_nifti.anatomic_mat_2_nifti("anatomic.mat")

# or
from fonduta.mat_2_nifti import anatomic_mat_2_nifti
from fonduta.pqnii import pqnii
```

To add a function to the package: put it in the right subpackage
(`mat_2_nifti`, `transformations`, `shared`) and add one import line to that
subpackage's `__init__.py`.


## Import the MATLAB scripts
```matlab
addpath('/path/to/FONDUTA/MATLAB');
data = fonduta.io.load_raw('subject01.mat');
proc = fonduta.preprocessing.run(data);
rec  = fonduta.reconstruction.reconstruct(proc);
```
