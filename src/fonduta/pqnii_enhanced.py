import base64
import json
from pathlib import Path
import uuid
import zlib
from IPython.display import HTML
import nibabel as nib
import numpy as np


def _encode_volume(arr):
    """Encodes volume data losslessly for integers or falls back to normalized uint8 quantization for floats."""
    arr_min = float(np.nanmin(arr))
    arr_max = float(np.nanmax(arr))

    is_int = np.issubdtype(arr.dtype, np.integer) or np.all(arr == np.floor(arr))

    if is_int:
        if arr_min >= 0 and arr_max <= 255:
            dtype_str = "uint8"
            byte_data = arr.astype(np.uint8).tobytes(order="C")
        elif arr_min >= -32768 and arr_max <= 32767:
            dtype_str = "int16"
            byte_data = arr.astype(np.int16).tobytes(order="C")
        elif arr_min >= 0 and arr_max <= 65535:
            dtype_str = "uint16"
            byte_data = arr.astype(np.uint16).tobytes(order="C")
        else:
            dtype_str = "float32"
            byte_data = arr.astype(np.float32).tobytes(order="C")

        b64 = base64.b64encode(zlib.compress(byte_data, level=6)).decode("ascii")
        return b64, arr_min, arr_max, dtype_str, True

    dtype_str = "uint8_norm"
    norm_data = (
        ((arr - arr_min) / (arr_max - arr_min) * 255)
        if arr_max > arr_min
        else np.zeros_like(arr)
    )
    uint8_data = np.clip(norm_data, 0, 255).astype(np.uint8)
    b64 = base64.b64encode(zlib.compress(uint8_data.tobytes(order="C"), level=6)).decode("ascii")
    return b64, arr_min, arr_max, dtype_str, False


def _parse_label_file(label_path):
    """Parses JSON label file mapping string keys to dict(name, acronym), converting keys to integers."""
    labels = {}
    path = Path(label_path)
    if not path.exists():
        return labels

    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
            labels = {int(k): v for k, v in data.items()}
    except (json.JSONDecodeError, ValueError) as e:
        print(f"Warning: Could not parse labels file {path}: {e}")

    return labels


def _labels_from_sidecar(nii_path):
    """Reads `attr["labels"]` (`{"id": {"name", "acronym"}}`) from the json sidecar of a nii.gz.

    Returns `{}` if there is no sidecar or no `labels` in it. A malformed block prints a warning.
    """
    name = Path(nii_path).name
    stem = name[:-7] if name.endswith(".nii.gz") else Path(nii_path).stem
    json_path = Path(nii_path).with_name(stem + ".json")
    if not json_path.exists():
        return {}
    try:
        with open(json_path, "r", encoding="utf-8") as f:
            labels = json.load(f).get("attr", {}).get("labels")
        return {} if labels is None else {int(k): v for k, v in labels.items()}
    except (json.JSONDecodeError, ValueError, AttributeError) as e:
        print(f"Warning: Could not read the labels in the sidecar {json_path}: {e}")
        return {}


def pqnii(
    image_path,
    overlay_path=None,
    atlas_path=None,
    labels_path=None,
    width=400,
    height=400,
    colormap="red",
    max_dim=128,
):
    """Display NIfTI volume(s) interactively in a notebook or Quarto session.

        **Parameters**

        * **image_path** (`str | Path`): Path to the base NIfTI image volume (e.g., `.nii.gz`).
        * **overlay_path** (`str | Path | None`, default `None`): Path to a secondary NIfTI volume overlaid on `image_path`.
        * **atlas_path** (`str | Path | None`, default `None`): Path to an atlas segmentation/label NIfTI volume.
        * **labels_path** (`str | Path | None`, default `None`): Path to a region labels file paired with `atlas_path` (e.g., `allen_regions.labels`).
          Without it, the labels are read from `attr["labels"]` in the json sidecar of `atlas_path`, then from `<atlas name>.labels` next to it.
          A `labels_path` that does not exist prints a warning and is ignored.
        * **width** (`int`, default `400`): Viewer width in pixels.
        * **height** (`int`, default `400`): Viewer height in pixels.
        * **colormap** (`str`, default `"red"`): Colormap name used for the overlay volume.
        The toolbar has a `Show` menu (toggle crosshair and atlas borders) and a `Save PNG` button
        that saves the image as currently displayed, on the computer running the browser (also with a remote kernel).

        * **max_dim** (`int`, default `128`): Maximum slice or volume dimension used for display downsampling.

        **Example**

        ```python
        from fonduta.transformations import load_atlas
        from fonduta.pqnii import pqnii

        atlas = load_atlas()
        pqnii(
            image_path=atlas["histology_path"],
            overlay_path=atlas["vasculature_path"],
            atlas_path=atlas["structures_path"],
        )
        ```
        """
    img_path = Path(image_path).resolve()

    # 1. Load Base Image & Validate Dimensions
    try:
        if not img_path.exists():
            raise FileNotFoundError(f"Image file not found: {img_path.name}")

        img = nib.load(img_path)
        img = nib.as_closest_canonical(img)
        data = np.asarray(img.get_fdata(dtype=np.float32))
        if data.ndim > 3:
            data = data[..., 0]

        base_shape = data.shape[:3]
        base_zooms = np.round(img.header.get_zooms()[:3], 4)

        # 2. Validate and Load Overlay
        has_overlay = overlay_path is not None
        ov_data = None
        overlay_filename = ""

        if has_overlay:
            ov_path = Path(overlay_path).resolve()
            if not ov_path.exists():
                raise FileNotFoundError(f"Overlay file not found: {ov_path.name}")
            overlay_filename = ov_path.name

            ov_img = nib.load(ov_path)
            ov_img = nib.as_closest_canonical(ov_img)
            ov_data = np.asarray(ov_img.get_fdata(dtype=np.float32))
            if ov_data.ndim > 3:
                ov_data = ov_data[..., 0]

            ov_shape = ov_data.shape[:3]
            ov_zooms = np.round(ov_img.header.get_zooms()[:3], 4)

            if base_shape != ov_shape or not np.array_equal(base_zooms, ov_zooms):
                raise ValueError(
                    f"<b>Overlay Dimension Mismatch</b><br><br>"
                    f"<b>Base Image ({img_path.name}):</b><br>"
                    f"• Shape: {base_shape}<br>• Voxel Sizes: {base_zooms.tolist()} mm<br><br>"
                    f"<b>Overlay ({overlay_filename}):</b><br>"
                    f"• Shape: {ov_shape}<br>• Voxel Sizes: {ov_zooms.tolist()} mm"
                )

        # 3. Validate and Load Atlas
        has_atlas = atlas_path is not None
        atl_data = None
        atlas_filename = ""
        atlas_labels = {}

        if has_atlas:
            atl_path = Path(atlas_path).resolve()
            if not atl_path.exists():
                raise FileNotFoundError(f"Atlas file not found: {atl_path.name}")
            atlas_filename = atl_path.name

            atl_img = nib.load(atl_path)
            atl_img = nib.as_closest_canonical(atl_img)
            atl_data = np.asarray(atl_img.get_fdata(dtype=np.float32))
            if atl_data.ndim > 3:
                atl_data = atl_data[..., 0]

            atl_shape = atl_data.shape[:3]
            atl_zooms = np.round(atl_img.header.get_zooms()[:3], 4)

            if base_shape != atl_shape or not np.array_equal(base_zooms, atl_zooms):
                raise ValueError(
                    f"<b>Atlas Dimension Mismatch</b><br><br>"
                    f"<b>Base Image ({img_path.name}):</b><br>"
                    f"• Shape: {base_shape}<br>• Voxel Sizes: {base_zooms.tolist()} mm<br><br>"
                    f"<b>Atlas ({atlas_filename}):</b><br>"
                    f"• Shape: {atl_shape}<br>• Voxel Sizes: {atl_zooms.tolist()} mm"
                )

            # Labels: explicit labels_path > json sidecar > legacy <name>.labels file
            if labels_path is not None:
                if Path(labels_path).exists():
                    atlas_labels = _parse_label_file(labels_path)
                else:
                    print(f"Warning: labels_path not found, it is ignored: {labels_path}")

            if not atlas_labels:
                atlas_labels = _labels_from_sidecar(atl_path)

            if not atlas_labels:
                if atl_path.name.endswith(".nii.gz"):
                    base_name = atl_path.name[:-7]
                elif atl_path.name.endswith(".nii"):
                    base_name = atl_path.name[:-4]
                else:
                    base_name = atl_path.stem
                atlas_labels = _parse_label_file(atl_path.parent / f"{base_name}.labels")

    except (ValueError, FileNotFoundError) as err:
        return HTML(f"""
        <div style="
            width: {width + 200}px;
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif;
            background: #1c1012;
            border: 1px solid #f85149;
            border-radius: 8px;
            padding: 16px;
            color: #f85149;
            box-sizing: border-box;
            font-size: 13px;
            line-height: 1.5;
            box-shadow: 0 4px 12px rgba(0,0,0,0.3);
        ">
            <div style="font-weight: 700; font-size: 14px; margin-bottom: 8px; display: flex; align-items: center; gap: 6px;">
                ⚠️ Cannot Load Volumes
            </div>
            <div style="color: #e1e4e8;">
                {str(err)}
            </div>
        </div>
        """)

    # 4. Prepare Subsampling and Encoding
    strides = [max(1, int(np.ceil(s / max_dim))) for s in base_shape]
    data_sub = data[:: strides[0], :: strides[1], :: strides[2]]
    shape = [int(s) for s in data_sub.shape[:3]]
    effective_zooms = [float(base_zooms[i] * strides[i]) for i in range(3)]

    base_b64, d_min, d_max, base_dtype, base_is_int = _encode_volume(data_sub)

    overlay_b64 = ""
    ov_min, ov_max = 0.0, 1.0
    p5, p95 = 0.0, 1.0
    ov_dtype, ov_is_int = "uint8_norm", False

    if has_overlay and ov_data is not None:
        ov_data_sub = ov_data[:: strides[0], :: strides[1], :: strides[2]]
        overlay_b64, ov_min, ov_max, ov_dtype, ov_is_int = _encode_volume(ov_data_sub)

        nz_mask = ov_data_sub > 0
        if np.any(nz_mask):
            p5 = float(np.percentile(ov_data_sub[nz_mask], 5))
            p95 = float(np.percentile(ov_data_sub[nz_mask], 95))
        else:
            p5, p95 = ov_min, ov_max

    atlas_b64 = ""
    atlas_min, atlas_max = 0.0, 0.0
    atlas_dtype, atlas_is_int = "uint8", True

    if has_atlas and atl_data is not None:
        atl_data_sub = atl_data[:: strides[0], :: strides[1], :: strides[2]]
        atlas_b64, atlas_min, atlas_max, atlas_dtype, atlas_is_int = _encode_volume(atl_data_sub)

    uid = uuid.uuid4().hex
    canvas_id, info_id = f"cv_{uid}", f"info_{uid}"
    btn_view_id, btn_color_id = f"btn_v_{uid}", f"btn_c_{uid}"
    dropdown_view_id, dropdown_color_id = f"dd_v_{uid}", f"dd_c_{uid}"
    btn_show_id, dropdown_show_id = f"btn_s_{uid}", f"dd_s_{uid}"
    btn_save_id = f"btn_save_{uid}"
    op_slider_id, op_val_id = f"sl_op_{uid}", f"op_val_{uid}"
    min_slider_id, min_val_id = f"sl_min_{uid}", f"min_val_{uid}"
    max_slider_id, max_val_id = f"sl_max_{uid}", f"max_val_{uid}"

    shape_js = json.dumps(shape)
    zooms_js = json.dumps(effective_zooms)
    labels_js = json.dumps(atlas_labels)
    bg_filename = img_path.name
    bg_stem_js = json.dumps(bg_filename[:-7] if bg_filename.endswith(".nii.gz") else img_path.stem)

    return HTML(f"""
    <style>
        .nv-container {{
            width: {width + 200}px;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
            background: #0f1115;
            color: #e1e4e8;
            border-radius: 10px;
            overflow: hidden;
            box-sizing: border-box;
            border: 1px solid rgba(255, 255, 255, 0.08);
            box-shadow: 0 12px 28px rgba(0, 0, 0, 0.45);
        }}
        .nv-toolbar {{
            background: rgba(22, 25, 32, 0.95);
            display: flex;
            align-items: center;
            padding: 0 10px;
            height: 38px;
            border-bottom: 1px solid rgba(255, 255, 255, 0.06);
            gap: 8px;
        }}
        .nv-btn {{
            background: transparent;
            color: #c9d1d9;
            border: 1px solid transparent;
            padding: 4px 10px;
            font-size: 12px;
            font-weight: 500;
            border-radius: 6px;
            cursor: pointer;
            transition: all 0.15s ease;
        }}
        .nv-btn:hover {{
            background: rgba(255, 255, 255, 0.08);
            color: #ffffff;
        }}
        .nv-dropdown {{
            display: none;
            position: absolute;
            top: 100%;
            left: 0;
            background: #161920;
            min-width: 120px;
            box-shadow: 0 8px 20px rgba(0, 0, 0, 0.6);
            z-index: 1000;
            border: 1px solid rgba(255, 255, 255, 0.1);
            border-radius: 8px;
            padding: 4px;
            margin-top: 4px;
        }}
        .nv-menu-item {{
            padding: 6px 10px;
            cursor: pointer;
            font-size: 12px;
            border-radius: 4px;
            color: #8b949e;
            transition: background 0.12s ease;
        }}
        .nv-menu-item:hover {{
            background: rgba(255, 255, 255, 0.08);
            color: #ffffff;
        }}
        .nv-menu-item.active {{
            color: #58a6ff;
            font-weight: 600;
        }}
        .nv-menu-item.nv-toggle::before {{ content: "\\2610  "; }}
        .nv-menu-item.nv-toggle.active::before {{ content: "\\2611  "; }}
        .nv-main-layout {{
            display: flex;
            width: 100%;
        }}
        .nv-canvas-wrap {{
            width: {width}px;
            height: {height}px;
            background: #000000;
            display: flex;
            align-items: center;
            justify-content: center;
            position: relative;
        }}
        .nv-sidebar {{
            width: 200px;
            background: #161920;
            border-left: 1px solid rgba(255, 255, 255, 0.06);
            padding: 12px;
            box-sizing: border-box;
            display: flex;
            flex-direction: column;
            gap: 14px;
            font-size: 11px;
            color: #8b949e;
        }}
        .nv-sidebar-section {{
            display: flex;
            flex-direction: column;
            gap: 6px;
        }}
        .nv-section-title {{
            font-size: 10px;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            color: #484f58;
            font-weight: 700;
            margin-bottom: 2px;
        }}
        .nv-slider-row {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            gap: 6px;
        }}
        .nv-slider {{
            -webkit-appearance: none;
            width: 80px;
            height: 4px;
            border-radius: 2px;
            background: #30363d;
            outline: none;
        }}
        .nv-slider::-webkit-slider-thumb {{
            -webkit-appearance: none;
            width: 10px;
            height: 10px;
            border-radius: 50%;
            background: #58a6ff;
            cursor: pointer;
        }}
        .nv-val-highlight {{
            color: #58a6ff;
            font-weight: 600;
            font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
        }}
        .nv-file-info {{
            font-family: ui-monospace, SFMono-Regular, "SF Mono", Menlo, Consolas, monospace;
            font-size: 10px;
            color: #58a6ff;
            white-space: nowrap;
            overflow: hidden;
            text-overflow: ellipsis;
            background: rgba(0, 0, 0, 0.2);
            padding: 2px 5px;
            border-radius: 4px;
            border: 1px solid rgba(255, 255, 255, 0.04);
        }}
    </style>

    <div class="nv-container">
        <div class="nv-toolbar">
            <div style="position:relative;">
                <button type="button" class="nv-btn" id="{btn_view_id}">View ▾</button>
                <div class="nv-dropdown" id="{dropdown_view_id}">
                    <div class="nv-menu-item active" data-mode="coronal">Coronal</div>
                    <div class="nv-menu-item" data-mode="axial">Axial</div>
                    <div class="nv-menu-item" data-mode="sagittal">Sagittal</div>
                </div>
            </div>

            <div style="position:relative; {'display:none;' if not has_overlay else ''}">
                <button type="button" class="nv-btn" id="{btn_color_id}">Color ▾</button>
                <div class="nv-dropdown" id="{dropdown_color_id}">
                    <div class="nv-menu-item active" data-cmap="red">Red</div>
                    <div class="nv-menu-item" data-cmap="green">Green</div>
                    <div class="nv-menu-item" data-cmap="blue">Blue</div>
                    <div class="nv-menu-item" data-cmap="hot">Hot</div>
                    <div class="nv-menu-item" data-cmap="cool">Cool</div>
                    <div class="nv-menu-item" data-cmap="rainbow">Rainbow</div>
                </div>
            </div>

            <div style="position:relative;">
                <button type="button" class="nv-btn" id="{btn_show_id}">Show ▾</button>
                <div class="nv-dropdown" id="{dropdown_show_id}">
                    <div class="nv-menu-item nv-toggle active" data-show="crosshair">Crosshair</div>
                    <div class="nv-menu-item nv-toggle active" data-show="atlas" style="{'display:none;' if not has_atlas else ''}">Atlas borders</div>
                </div>
            </div>

            <button type="button" class="nv-btn" id="{btn_save_id}" style="margin-left:auto;" title="Save the current view as a PNG on this computer">Save PNG</button>
        </div>

        <div class="nv-main-layout">
            <div class="nv-canvas-wrap">
                <canvas id="{canvas_id}" width="{width}" height="{height}" style="cursor:crosshair;"></canvas>
            </div>

            <div class="nv-sidebar">
                <div class="nv-sidebar-section" style="{'display:none;' if not has_overlay else ''}">
                    <div class="nv-section-title">Overlay Controls</div>
                    <div class="nv-slider-row">
                        <span>Opacity</span>
                        <input type="range" class="nv-slider" id="{op_slider_id}" min="0" max="1" step="0.05" value="0.5">
                        <span id="{op_val_id}" class="nv-val-highlight" style="width:28px;">0.50</span>
                    </div>
                    <div class="nv-slider-row">
                        <span>Min</span>
                        <input type="range" class="nv-slider" id="{min_slider_id}" min="{ov_min}" max="{ov_max}" step="{(ov_max - ov_min) / 100 or 0.01}" value="{p5}">
                        <span id="{min_val_id}" class="nv-val-highlight" style="width:28px;">{p5:.1f}</span>
                    </div>
                    <div class="nv-slider-row">
                        <span>Max</span>
                        <input type="range" class="nv-slider" id="{max_slider_id}" min="{ov_min}" max="{ov_max}" step="{(ov_max - ov_min) / 100 or 0.01}" value="{p95}">
                        <span id="{max_val_id}" class="nv-val-highlight" style="width:28px;">{p95:.1f}</span>
                    </div>
                </div>

                <div class="nv-sidebar-section">
                    <div class="nv-section-title">Cursor Info</div>
                    <div id="{info_id}" style="display:flex; flex-direction:column; gap:4px;">
                        <div>Voxel: <span class="nv-val-highlight">[-, -, -]</span></div>
                        <div>BG Int: <span class="nv-val-highlight">-</span></div>
                    </div>
                </div>

                <div class="nv-sidebar-section" style="margin-top:auto;">
                    <div class="nv-section-title">Loaded Files</div>
                    <div style="display:flex; flex-direction:column; gap:2px;">
                        <div style="display:flex; align-items:center; gap:6px;">
                            <span style="width:22px; font-weight:600;">BG:</span>
                            <div class="nv-file-info" style="flex:1;" title="{bg_filename}">{bg_filename}</div>
                        </div>
                        <div style="display:flex; align-items:center; gap:6px; {'display:none;' if not has_overlay else ''}">
                            <span style="width:22px; font-weight:600;">OV:</span>
                            <div class="nv-file-info" style="flex:1;" title="{overlay_filename}">{overlay_filename}</div>
                        </div>
                        <div style="display:flex; align-items:center; gap:6px; {'display:none;' if not has_atlas else ''}">
                            <span style="width:22px; font-weight:600;">AT:</span>
                            <div class="nv-file-info" style="flex:1;" title="{atlas_filename}">{atlas_filename}</div>
                        </div>
                    </div>
                </div>
            </div>
        </div>
    </div>

    <script>
    (async function() {{
        const shape = {shape_js};
        const zooms = {zooms_js};
        const labelsMap = {labels_js};
        const nx = shape[0], ny = shape[1], nz = shape[2];
        const baseMin = {d_min}, baseMax = {d_max};
        const ovAbsMin = {ov_min}, ovAbsMax = {ov_max};
        const atlasMin = {atlas_min}, atlasMax = {atlas_max};

        const baseDtype = "{base_dtype}";
        const ovDtype = "{ov_dtype}";
        const atlasDtype = "{atlas_dtype}";

        const baseIsInt = {str(base_is_int).lower()};
        const ovIsInt = {str(ov_is_int).lower()};
        const atlasIsInt = {str(atlas_is_int).lower()};

        async function decompressZlib(b64, dtype) {{
            const bin = atob(b64);
            const bytes = new Uint8Array(bin.length);
            for (let i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);

            const cs = new DecompressionStream("deflate");
            const writer = cs.writable.getWriter();
            writer.write(bytes);
            writer.close();

            const buffer = await new Response(cs.readable).arrayBuffer();

            if (dtype === "uint8" || dtype === "uint8_norm") return new Uint8Array(buffer);
            if (dtype === "int16") return new Int16Array(buffer);
            if (dtype === "uint16") return new Uint16Array(buffer);
            if (dtype === "float32") return new Float32Array(buffer);
            return new Uint8Array(buffer);
        }}

        function getActualValue(rawVal, minVal, maxVal, dtype) {{
            if (dtype === "uint8_norm") {{
                return minVal + (rawVal / 255.0) * (maxVal - minVal);
            }}
            return rawVal;
        }}

        function getDisplayIntensity(rawVal, minVal, maxVal, dtype) {{
            const val = getActualValue(rawVal, minVal, maxVal, dtype);
            if (maxVal === minVal) return 0;
            return Math.min(255, Math.max(0, Math.floor(((val - minVal) / (maxVal - minVal)) * 255)));
        }}

        const baseVol = await decompressZlib("{base_b64}", baseDtype);
        const hasOverlay = {str(has_overlay).lower()};
        const overlayVol = hasOverlay ? await decompressZlib("{overlay_b64}", ovDtype) : null;

        const hasAtlas = {str(has_atlas).lower()};
        const atlasVol = hasAtlas ? await decompressZlib("{atlas_b64}", atlasDtype) : null;

        let viewMode = "coronal";
        let showCrosshair = true, showAtlas = true;
        let activeCmap = "{colormap.lower()}";
        let overlayOpacity = 0.5;
        let ovThreshMin = {p5};
        let ovThreshMax = {p95};
        let currentVox = [Math.floor(nx / 2), Math.floor(ny / 2), Math.floor(nz / 2)];

        const canvas = document.getElementById("{canvas_id}");
        const ctx = canvas.getContext("2d");
        const infoEl = document.getElementById("{info_id}");

        let offsetX = 0, offsetY = 0, renderW = canvas.width, renderH = canvas.height;
        let isDragging = false;

        function getVoxelIdx(i, j, k) {{
            return (i * ny * nz) + (j * nz) + k;
        }}

        function getColormapRGB(val, cmap) {{
            const v = Math.min(1.0, Math.max(0.0, val));
            const c8 = Math.floor(v * 255);
            if (cmap === "green") return [0, c8, 0];
            if (cmap === "blue") return [0, 0, c8];
            if (cmap === "hot") {{
                return [
                    Math.min(255, Math.floor(v * 3 * 255)),
                    Math.min(255, Math.max(0, Math.floor((v - 0.33) * 3 * 255))),
                    Math.min(255, Math.max(0, Math.floor((v - 0.66) * 3 * 255)))
                ];
            }}
            if (cmap === "cool") return [Math.floor((1 - v) * 255), Math.floor(v * 255), 255];
            if (cmap === "rainbow") {{
                const h = (1 - v) * 240;
                const f = (h / 60) % 1;
                const q = Math.floor(255 * (1 - f)), t = Math.floor(255 * f);
                if (h < 60) return [255, t, 0];
                if (h < 120) return [q, 255, 0];
                if (h < 180) return [0, 255, t];
                return [0, q, 255];
            }}
            return [c8, 0, 0];
        }}

        // Atlas borders as vector lines at canvas resolution: one thin segment on every
        // voxel edge that separates two different labels (not blended into the pixels).
        function drawAtlasBorders(sw, sh) {{
            const cellW = renderW / sw, cellH = renderH / sh;
            const idxOf = (col, row) => {{
                if (viewMode === "axial") return getVoxelIdx(col, row, currentVox[2]);
                if (viewMode === "coronal") return getVoxelIdx(col, currentVox[1], row);
                return getVoxelIdx(currentVox[0], col, row);
            }};
            ctx.save();
            ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
            ctx.lineWidth = 1;
            ctx.lineCap = "square";
            ctx.beginPath();
            for (let row = 0; row < sh; row++) {{
                const yTop = offsetY + (sh - 1 - row) * cellH;   // data row 0 is the bottom row
                for (let col = 0; col < sw; col++) {{
                    const a = atlasVol[idxOf(col, row)];
                    if (col < sw - 1) {{
                        const b = atlasVol[idxOf(col + 1, row)];
                        if (a !== b && (a > 0 || b > 0)) {{
                            const x = offsetX + (col + 1) * cellW;
                            ctx.moveTo(x, yTop); ctx.lineTo(x, yTop + cellH);
                        }}
                    }}
                    if (row < sh - 1) {{
                        const b = atlasVol[idxOf(col, row + 1)];
                        if (a !== b && (a > 0 || b > 0)) {{
                            const x0 = offsetX + col * cellW;
                            ctx.moveTo(x0, yTop); ctx.lineTo(x0 + cellW, yTop);
                        }}
                    }}
                }}
            }}
            ctx.stroke();
            ctx.restore();
        }}

        // ---- Smooth atlas borders -------------------------------------------------------
        // Boundaries between different labels are traced on the voxel grid as chains of unit
        // edges. Chains end at junctions (3 or 4 boundary edges meet) or at the image border;
        // those end points stay fixed. Each chain is drawn as a quadratic B-spline (a sequence
        // of quadratic Bezier curves through the midpoints of the chain), which rounds the
        // staircase. The chains are computed once per slice and cached.
        // BORDER-CHAINS-BEGIN
        // Laplacian smoothing of the chain vertices before the spline: flattens the staircase.
        // Open chains keep their end points; closed chains are smoothed cyclically.
        function smoothPoints(flat, closed, iters) {{
            const n = flat.length / 2, m = closed ? n - 1 : n;
            if (iters <= 0 || m < 3) return flat;
            let cur = flat.slice(0, 2 * m), nxt = new Float32Array(2 * m);
            for (let it = 0; it < iters; it++) {{
                for (let i = 0; i < m; i++) {{
                    const fixed = !closed && (i === 0 || i === m - 1);
                    const a = closed ? (i + m - 1) % m : Math.max(i - 1, 0);
                    const b = closed ? (i + 1) % m : Math.min(i + 1, m - 1);
                    for (let d = 0; d < 2; d++) {{
                        nxt[2 * i + d] = fixed ? cur[2 * i + d]
                            : 0.5 * cur[2 * i + d] + 0.25 * (cur[2 * a + d] + cur[2 * b + d]);
                    }}
                }}
                [cur, nxt] = [nxt, cur];
            }}
            if (!closed) return cur;
            const out = new Float32Array(2 * n);
            out.set(cur); out[2 * m] = cur[0]; out[2 * m + 1] = cur[1];
            return out;
        }}

        function buildBorderChains(labelAt, sw, sh, maxEdges, smoothIters) {{
            const W = sw + 1, nV = W * (sh + 1);
            const lab = new Float64Array(sw * sh);
            for (let r = 0; r < sh; r++) for (let c = 0; c < sw; c++) lab[r * sw + c] = labelAt(c, r);

            const eA = [], eB = [];
            for (let r = 0; r < sh; r++) {{
                for (let c = 0; c < sw; c++) {{
                    const a = lab[r * sw + c];
                    if (c < sw - 1) {{
                        const b = lab[r * sw + c + 1];
                        if (a !== b && (a > 0 || b > 0)) {{ eA.push(r * W + c + 1); eB.push((r + 1) * W + c + 1); }}
                    }}
                    if (r < sh - 1) {{
                        const b = lab[(r + 1) * sw + c];
                        if (a !== b && (a > 0 || b > 0)) {{ eA.push((r + 1) * W + c); eB.push((r + 1) * W + c + 1); }}
                    }}
                }}
            }}
            const nE = eA.length;
            if (nE > maxEdges) return null;

            const deg = new Uint8Array(nV), adj = new Int32Array(nV * 4), used = new Uint8Array(nE);
            for (let e = 0; e < nE; e++) {{
                adj[eA[e] * 4 + deg[eA[e]]++] = e;
                adj[eB[e] * 4 + deg[eB[e]]++] = e;
            }}

            const chains = [];
            const walk = (start, e0) => {{
                const pts = [start];
                let v = start, e = e0;
                for (;;) {{
                    used[e] = 1;
                    v = (eA[e] === v) ? eB[e] : eA[e];
                    pts.push(v);
                    if (deg[v] !== 2) break;
                    let next = -1;
                    for (let t = 0; t < 2; t++) {{ const ee = adj[v * 4 + t]; if (!used[ee]) {{ next = ee; break; }} }}
                    if (next < 0) break;
                    e = next;
                }}
                const flat = new Float32Array(pts.length * 2);
                for (let i = 0; i < pts.length; i++) {{ flat[2 * i] = pts[i] % W; flat[2 * i + 1] = Math.floor(pts[i] / W); }}
                const closed = pts.length > 2 && pts[0] === pts[pts.length - 1] && deg[pts[0]] === 2;
                chains.push({{ pts: smoothPoints(flat, closed, smoothIters), closed }});
            }};

            for (let v = 0; v < nV; v++) {{            // open chains, starting at junctions / ends
                if (deg[v] === 0 || deg[v] === 2) continue;
                for (let t = 0; t < deg[v]; t++) {{ const e = adj[v * 4 + t]; if (!used[e]) walk(v, e); }}
            }}
            for (let e = 0; e < nE; e++) if (!used[e]) walk(eA[e], e);   // closed loops
            return chains;
        }}

        // Adds one chain to the current path. `mx`, `my` map grid coordinates to the canvas.
        function addChainPath(ch, mx, my) {{
            const p = ch.pts, n = p.length / 2;
            const X = (i) => mx(p[2 * i]), Y = (i) => my(p[2 * i + 1]);
            if (ch.closed) {{
                const m = n - 1;                      // unique points (the last one repeats the first)
                if (m < 3) return;
                ctx.moveTo((X(m - 1) + X(0)) / 2, (Y(m - 1) + Y(0)) / 2);
                for (let i = 0; i < m; i++) {{
                    const j = (i + 1) % m;
                    ctx.quadraticCurveTo(X(i), Y(i), (X(i) + X(j)) / 2, (Y(i) + Y(j)) / 2);
                }}
            }} else {{
                ctx.moveTo(X(0), Y(0));
                if (n === 2) {{ ctx.lineTo(X(1), Y(1)); return; }}
                ctx.lineTo((X(0) + X(1)) / 2, (Y(0) + Y(1)) / 2);
                for (let i = 1; i < n - 1; i++) {{
                    ctx.quadraticCurveTo(X(i), Y(i), (X(i) + X(i + 1)) / 2, (Y(i) + Y(i + 1)) / 2);
                }}
                ctx.lineTo(X(n - 1), Y(n - 1));
            }}
        }}
        // BORDER-CHAINS-END

        let borderCache = {{ key: null, chains: null }};

        function drawSmoothBorders(sw, sh) {{
            const sliceIdx = viewMode === "axial" ? currentVox[2] : (viewMode === "coronal" ? currentVox[1] : currentVox[0]);
            const key = viewMode + "|" + sliceIdx;
            if (borderCache.key !== key) {{
                const idxOf = (col, row) => {{
                    if (viewMode === "axial") return getVoxelIdx(col, row, currentVox[2]);
                    if (viewMode === "coronal") return getVoxelIdx(col, currentVox[1], row);
                    return getVoxelIdx(currentVox[0], col, row);
                }};
                // labelAt(col, drow): drow counts from the top of the displayed image
                borderCache = {{ key, chains: buildBorderChains((c, dr) => atlasVol[idxOf(c, sh - 1 - dr)], sw, sh, 400000, 3) }};
            }}
            if (!borderCache.chains) {{ drawAtlasBorders(sw, sh); return; }}   // too many edges: plain edges
            const cellW = renderW / sw, cellH = renderH / sh;
            ctx.save();
            ctx.strokeStyle = "rgba(255, 255, 255, 0.85)";
            ctx.lineWidth = 1.5;
            ctx.lineJoin = "round";
            ctx.lineCap = "round";
            ctx.beginPath();
            const mx = (x) => offsetX + x * cellW, my = (y) => offsetY + y * cellH;
            for (const ch of borderCache.chains) addChainPath(ch, mx, my);
            ctx.stroke();
            ctx.restore();
        }}

        function drawSlice() {{
            const cw = canvas.width;
            const ch = canvas.height;
            ctx.fillStyle = "#000";
            ctx.fillRect(0, 0, cw, ch);

            let sw, sh, swIdx, shIdx, pX, pY;
            if (viewMode === "axial") {{
                sw = nx; sh = ny;
                pX = zooms[0]; pY = zooms[1];
                swIdx = currentVox[0]; shIdx = currentVox[1];
            }} else if (viewMode === "coronal") {{
                sw = nx; sh = nz;
                pX = zooms[0]; pY = zooms[2];
                swIdx = currentVox[0]; shIdx = currentVox[2];
            }} else {{
                sw = ny; sh = nz;
                pX = zooms[1]; pY = zooms[2];
                swIdx = currentVox[1]; shIdx = currentVox[2];
            }}

            const imgData = ctx.createImageData(sw, sh);
            const data = imgData.data;

            let pxIdx = 0;
            for (let row = sh - 1; row >= 0; row--) {{
                for (let col = 0; col < sw; col++) {{
                    let i, j, k;
                    if (viewMode === "axial") {{ i = col; j = row; k = currentVox[2]; }}
                    else if (viewMode === "coronal") {{ i = col; j = currentVox[1]; k = row; }}
                    else {{ i = currentVox[0]; j = col; k = row; }}

                    const vIdx = getVoxelIdx(i, j, k);
                    const baseByte = getDisplayIntensity(baseVol[vIdx], baseMin, baseMax, baseDtype);

                    let r = baseByte, g = baseByte, b = baseByte;

                    if (hasOverlay && overlayVol) {{
                        const ovVal = getActualValue(overlayVol[vIdx], ovAbsMin, ovAbsMax, ovDtype);

                        if (ovVal >= ovThreshMin && ovThreshMax > ovThreshMin) {{
                            const normOv = (ovVal - ovThreshMin) / (ovThreshMax - ovThreshMin);
                            const [or, og, ob] = getColormapRGB(normOv, activeCmap);
                            const a = overlayOpacity;
                            r = Math.floor(r * (1 - a) + or * a);
                            g = Math.floor(g * (1 - a) + og * a);
                            b = Math.floor(b * (1 - a) + ob * a);
                        }}
                    }}

                    data[pxIdx] = r;
                    data[pxIdx + 1] = g;
                    data[pxIdx + 2] = b;
                    data[pxIdx + 3] = 255;

                    pxIdx += 4;
                }}
            }}

            const offscreen = document.createElement("canvas");
            offscreen.width = sw;
            offscreen.height = sh;
            offscreen.getContext("2d").putImageData(imgData, 0, 0);

            const physW = sw * pX;
            const physH = sh * pY;
            const scale = Math.min(cw / physW, ch / physH);

            renderW = physW * scale;
            renderH = physH * scale;
            offsetX = (cw - renderW) / 2;
            offsetY = (ch - renderH) / 2;

            ctx.imageSmoothingEnabled = false;
            ctx.drawImage(offscreen, offsetX, offsetY, renderW, renderH);

            if (showAtlas && hasAtlas && atlasVol) {{
                try {{ drawSmoothBorders(sw, sh); }}
                catch (err) {{ ctx.restore(); drawAtlasBorders(sw, sh); }}   // never break the viewer
            }}

            ctx.strokeStyle = "rgba(88, 166, 255, 0.85)";
            ctx.lineWidth = 1;

            const cx = offsetX + ((swIdx + 0.5) / sw) * renderW;
            const cy = offsetY + ((sh - 1 - shIdx + 0.5) / sh) * renderH;

            if (showCrosshair) {{
                ctx.beginPath();
                ctx.moveTo(cx, 0); ctx.lineTo(cx, ch);
                ctx.moveTo(0, cy); ctx.lineTo(cw, cy);
                ctx.stroke();
            }}

            updateInfo();
        }}

        function updateInfo() {{
            const [i, j, k] = currentVox;
            const idx = getVoxelIdx(i, j, k);
            const val = getActualValue(baseVol[idx], baseMin, baseMax, baseDtype);
            const valStr = baseIsInt ? val.toFixed(0) : val.toFixed(2);

            let ovHtml = "";
            if (hasOverlay && overlayVol) {{
                const ovVal = getActualValue(overlayVol[idx], ovAbsMin, ovAbsMax, ovDtype);
                const ovStr = ovIsInt ? ovVal.toFixed(0) : ovVal.toFixed(2);
                ovHtml = `<div>OV Int: <span class="nv-val-highlight">${{ovStr}}</span></div>`;
            }}

            let atlasHtml = "";
            if (hasAtlas && atlasVol) {{
                const rawAtVal = atlasVol[idx];
                const atVal = Math.round(getActualValue(rawAtVal, atlasMin, atlasMax, atlasDtype));

                let labelText = `Region ${{atVal}}`;
                if (labelsMap[atVal]) {{
                    const lObj = labelsMap[atVal];
                    labelText = lObj.acronym ? `${{lObj.name}} (${{lObj.acronym}})` : lObj.name;
                }} else if (atVal === 0) {{
                    labelText = "Background";
                }}

                atlasHtml = `
                    <div style="margin-top:12px;">Atlas ID: <span class="nv-val-highlight">${{atVal}}</span></div>
                    <div style="font-size:10px; word-break:break-word;">Label: <span class="nv-val-highlight">${{labelText}}</span></div>
                `;
            }}

            infoEl.innerHTML = `
                <div>Voxel: <span class="nv-val-highlight">[${{i}}, ${{j}}, ${{k}}]</span></div>
                <div>BG Int: <span class="nv-val-highlight">${{valStr}}</span></div>
                ${{ovHtml}}
                ${{atlasHtml}}
            `;
        }}

        function updateCrosshairFromMouse(e) {{
            const rect = canvas.getBoundingClientRect();
            const clickX = (e.clientX - rect.left - offsetX) / renderW;
            const clickY = (e.clientY - rect.top - offsetY) / renderH;

            if (clickX < 0 || clickX > 1 || clickY < 0 || clickY > 1) return;

            if (viewMode === "axial") {{
                currentVox[0] = Math.min(nx - 1, Math.max(0, Math.floor(clickX * nx)));
                currentVox[1] = Math.min(ny - 1, Math.max(0, Math.floor((1 - clickY) * ny)));
            }} else if (viewMode === "coronal") {{
                currentVox[0] = Math.min(nx - 1, Math.max(0, Math.floor(clickX * nx)));
                currentVox[2] = Math.min(nz - 1, Math.max(0, Math.floor((1 - clickY) * nz)));
            }} else {{
                currentVox[1] = Math.min(ny - 1, Math.max(0, Math.floor(clickX * ny)));
                currentVox[2] = Math.min(nz - 1, Math.max(0, Math.floor((1 - clickY) * nz)));
            }}
            drawSlice();
        }}

        canvas.addEventListener("mousedown", (e) => {{
            if (e.button === 0) {{
                isDragging = true;
                updateCrosshairFromMouse(e);
            }}
        }});

        window.addEventListener("mousemove", (e) => {{
            if (isDragging) {{
                updateCrosshairFromMouse(e);
            }}
        }});

        window.addEventListener("mouseup", () => {{
            isDragging = false;
        }});

        canvas.addEventListener("wheel", (e) => {{
            e.preventDefault();
            const delta = e.deltaY > 0 ? -1 : 1;

            if (viewMode === "axial") {{
                currentVox[2] = Math.min(nz - 1, Math.max(0, currentVox[2] + delta));
            }} else if (viewMode === "coronal") {{
                currentVox[1] = Math.min(ny - 1, Math.max(0, currentVox[1] + delta));
            }} else {{
                currentVox[0] = Math.min(nx - 1, Math.max(0, currentVox[0] + delta));
            }}
            drawSlice();
        }}, {{ passive: false }});

        const btnView = document.getElementById("{btn_view_id}");
        const ddView = document.getElementById("{dropdown_view_id}");
        const btnShow = document.getElementById("{btn_show_id}");
        const ddShow = document.getElementById("{dropdown_show_id}");

        btnShow.addEventListener("click", (e) => {{
            e.stopPropagation();
            ddShow.style.display = ddShow.style.display === "block" ? "none" : "block";
            ddView.style.display = "none";
            if (hasOverlay) document.getElementById("{dropdown_color_id}").style.display = "none";
        }});

        ddShow.querySelectorAll(".nv-menu-item").forEach(item => {{
            item.addEventListener("click", (e) => {{
                e.stopPropagation();   // keep the menu open to toggle several items
                item.classList.toggle("active");
                const on = item.classList.contains("active");
                if (item.getAttribute("data-show") === "crosshair") showCrosshair = on;
                else showAtlas = on;
                drawSlice();
            }});
        }});

        const btnSave = document.getElementById("{btn_save_id}");
        btnSave.addEventListener("click", async (e) => {{
            e.stopPropagation();
            const flash = (msg) => {{
                btnSave.textContent = msg;
                setTimeout(() => {{ btnSave.textContent = "Save PNG"; }}, 2000);
            }};
            drawSlice();   // make sure the canvas shows the current state
            const blob = await new Promise(resolve => canvas.toBlob(resolve, "image/png"));
            if (!blob) {{ flash("Save failed"); return; }}
            const name = "pqnii_" + {bg_stem_js} + "_" + viewMode + "_" + currentVox.join("-") + ".png";
            try {{
                if (window.showSaveFilePicker) {{
                    const handle = await window.showSaveFilePicker({{
                        suggestedName: name,
                        types: [{{ description: "PNG image", accept: {{ "image/png": [".png"] }} }}],
                    }});
                    const writable = await handle.createWritable();
                    await writable.write(blob);
                    await writable.close();
                    flash("Saved");
                    return;
                }}
            }} catch (err) {{
                if (err && err.name === "AbortError") return;   // cancelled by the user
                // otherwise (e.g. blocked in a sandboxed frame): fall back to a download
            }}
            try {{
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url; a.download = name;
                document.body.appendChild(a); a.click(); a.remove();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
                flash("Downloaded");
            }} catch (err) {{
                flash("Save blocked");
            }}
        }});

        btnView.addEventListener("click", (e) => {{
            e.stopPropagation();
            ddShow.style.display = "none";
            ddView.style.display = ddView.style.display === "block" ? "none" : "block";
            if (hasOverlay) document.getElementById("{dropdown_color_id}").style.display = "none";
        }});

        ddView.querySelectorAll(".nv-menu-item").forEach(item => {{
            item.addEventListener("click", () => {{
                viewMode = item.getAttribute("data-mode");
                ddView.querySelectorAll(".nv-menu-item").forEach(i => i.classList.remove("active"));
                item.classList.add("active");
                ddView.style.display = "none";
                drawSlice();
            }});
        }});

        if (hasOverlay) {{
            const btnColor = document.getElementById("{btn_color_id}");
            const ddColor = document.getElementById("{dropdown_color_id}");

            btnColor.addEventListener("click", (e) => {{
                e.stopPropagation();
                ddColor.style.display = ddColor.style.display === "block" ? "none" : "block";
                ddView.style.display = "none";
                ddShow.style.display = "none";
            }});

            ddColor.querySelectorAll(".nv-menu-item").forEach(item => {{
                item.addEventListener("click", () => {{
                    activeCmap = item.getAttribute("data-cmap");
                    ddColor.querySelectorAll(".nv-menu-item").forEach(i => i.classList.remove("active"));
                    item.classList.add("active");
                    ddColor.style.display = "none";
                    drawSlice();
                }});
            }});

            document.getElementById("{op_slider_id}").addEventListener("input", (e) => {{
                overlayOpacity = parseFloat(e.target.value);
                document.getElementById("{op_val_id}").innerText = overlayOpacity.toFixed(2);
                drawSlice();
            }});

            document.getElementById("{min_slider_id}").addEventListener("input", (e) => {{
                ovThreshMin = parseFloat(e.target.value);
                document.getElementById("{min_val_id}").innerText = ovThreshMin.toFixed(1);
                drawSlice();
            }});

            document.getElementById("{max_slider_id}").addEventListener("input", (e) => {{
                ovThreshMax = parseFloat(e.target.value);
                document.getElementById("{max_val_id}").innerText = ovThreshMax.toFixed(1);
                drawSlice();
            }});
        }}

        document.addEventListener("click", () => {{
            ddView.style.display = "none";
            ddShow.style.display = "none";
            if (hasOverlay) document.getElementById("{dropdown_color_id}").style.display = "none";
        }});

        drawSlice();
    }})();
    </script>
    """)