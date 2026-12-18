import numpy as np

def matio_to_dict(x):
    if isinstance(x, np.ndarray) and x.dtype.names:        # MATLAB struct
        if x.size == 1:
            return {n: matio_to_dict(x[n].flat[0]) for n in x.dtype.names}
        flat = x.ravel()                                    # struct array -> list of dicts
        return [matio_to_dict(flat[i:i + 1]) for i in range(flat.size)]
    if isinstance(x, np.ndarray) and x.dtype == object:     # MATLAB cell array
        return [matio_to_dict(i) for i in x.ravel()]
    return x


def matio_show_dict(d, indent=0):
    for k, v in d.items():
        info = type(v).__name__
        if hasattr(v, "shape"):
            info += f" {v.shape}"
        print(" " * indent + f"{k}: {info}")
        if isinstance(v, dict):
            matio_show_dict(v, indent + 2)
