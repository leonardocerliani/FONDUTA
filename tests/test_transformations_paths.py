"""Tests for the returned paths of individual2atlas and atlas2individual.

Everything is synthetic: the readers of `Transformation.mat`, anatomic and atlas
are replaced by small in-memory volumes, with the identity registration and the
same direction and voxel size on both sides (no resampling).
"""
import importlib

import nibabel as nib
import numpy as np
import pytest

from fonduta.transformations import atlas2individual, individual2atlas

a2i_mod = importlib.import_module("fonduta.transformations.atlas2individual")
i2a_mod = importlib.import_module("fonduta.transformations.individual2atlas")

SHAPE = (6, 4, 3)
DIRECTION = "DV.LR.AP"
VOX_UM = np.array([100.0, 100.0, 100.0])


def _fake_loaders(monkeypatch):
    affine = np.diag([0.1, 0.1, 0.1, 1.0])
    anat = {
        "data": np.ones(SHAPE, dtype=np.float32),
        "img": nib.Nifti1Image(np.ones(SHAPE, dtype=np.float32), affine),
        "direction": DIRECTION,
        "vox_um": VOX_UM,
        "func_plane": 2,
    }
    atl_data = np.arange(np.prod(SHAPE), dtype=np.int16).reshape(SHAPE)
    atl = {
        "data": atl_data,
        "img": nib.Nifti1Image(atl_data, affine),
        "direction": DIRECTION,
        "vox_um": VOX_UM,
    }
    for mod in (a2i_mod, i2a_mod):
        monkeypatch.setattr(mod, "load_transf", lambda p: (np.eye(4), np.array(SHAPE), VOX_UM))
        monkeypatch.setattr(mod, "load_anatomic_nii", lambda p: anat)
        monkeypatch.setattr(mod, "load_atlas_nii", lambda p, expected_size=None: atl)


@pytest.fixture
def fake(monkeypatch, tmp_path):
    _fake_loaders(monkeypatch)
    return tmp_path


def test_individual2atlas_slice_returns_saved_paths(fake):
    res = individual2atlas(
        anatomic=fake / "anatomic.nii.gz", template=fake / "atlas.nii.gz",
        transf=fake / "T.mat", mode="slice", out_dir=fake / "out",
    )
    assert res["image_path"] == fake / "out" / "slice_anatomic_2_atlas.nii.gz"
    assert res["mask_path"] == fake / "out" / "slice_anatomic_2_atlas_mask.nii.gz"
    assert res["image_path"].exists() and res["mask_path"].exists()
    assert nib.load(res["image_path"]).shape == SHAPE


def test_individual2atlas_volume_has_no_mask_path(fake):
    res = individual2atlas(
        anatomic=fake / "anatomic.nii.gz", template=fake / "atlas.nii.gz",
        transf=fake / "T.mat", mode="volume", out_dir=fake / "out",
    )
    assert res["image_path"] == fake / "out" / "vol_anatomic_2_atlas.nii.gz"
    assert res["image_path"].exists()
    assert res["mask"] is None and res["mask_path"] is None


def test_individual2atlas_save_false_gives_none_paths(fake):
    res = individual2atlas(
        anatomic=fake / "anatomic.nii.gz", template=fake / "atlas.nii.gz",
        transf=fake / "T.mat", mode="slice", save=False, out_dir=fake / "out",
    )
    assert res["image_path"] is None and res["mask_path"] is None
    assert res["image"] is not None and res["mask"] is not None
    assert not (fake / "out").exists()


def test_atlas2individual_returns_image_and_path(fake):
    res = atlas2individual(
        atlas=fake / "allen_regions.nii.gz", anatomic=fake / "anatomic.nii.gz",
        transf=fake / "T.mat", mode="slice", out_dir=fake / "out",
    )
    assert set(res) == {"image", "path"}
    assert res["path"] == fake / "out" / "slice_atlas_2_anatomic_Regions.nii.gz"
    assert res["path"].exists()
    assert res["image"].shape == (SHAPE[0], SHAPE[1], 1)


def test_atlas2individual_rejects_a_list(fake):
    with pytest.raises(TypeError, match="once per atlas"):
        atlas2individual(
            atlas=[fake / "a.nii.gz", fake / "b.nii.gz"], anatomic=fake / "anatomic.nii.gz",
            transf=fake / "T.mat", out_dir=fake / "out",
        )


def test_atlas2individual_save_false_gives_none_path(fake):
    res = atlas2individual(
        atlas=fake / "allen_regions.nii.gz", anatomic=fake / "anatomic.nii.gz",
        transf=fake / "T.mat", mode="volume", save=False, out_dir=fake / "out",
    )
    assert res["path"] is None
    assert res["image"].shape == SHAPE
