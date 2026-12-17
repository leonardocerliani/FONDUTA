
## venv
```bash
uv venv .venv_fonduta --python ">=3.14"
source .venv_fonduta/bin/activate
uv pip install -r requirements.txt
```

## dev
```bash
pip install -e .
```


## Import the MATLAB scripts
```matlab
addpath('/path/to/FONDUTA/MATLAB');
data = fonduta.io.load_raw('subject01.mat');
proc = fonduta.preprocessing.run(data);
rec  = fonduta.reconstruction.reconstruct(proc);
```

