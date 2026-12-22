"""Tests for fonduta.fUSI_data_load, using small synthetic csv files and folders."""
import pytest

from fonduta.fUSI_data_load import check_fusi_data, load_fusi_data

HEADER = "func_root,project,condition,subject_id,session_id,func_run_id,pdi_path,anatomical_path"


@pytest.fixture
def layout(tmp_path):
    """Three csv rows (PDI in Functional/, PDI in run folder, no PDI) on a fake disk.

    `func_root` is relative to `/`, so the fake disk root is passed as an absolute
    path stripped of its leading slash, which gives `/tmp/.../disk/...`.
    """
    disk = tmp_path / "disk"
    root = str(disk).lstrip("/")
    anat = disk / "P" / "Data_analysis" / "sub-01" / "ses-01" / "run-anat"
    anat.mkdir(parents=True)
    (anat / "anatomic.mat").touch()
    (anat / "Transformation.mat").touch()

    run = disk / "P" / "Data_analysis" / "sub-01" / "ses-01"
    (run / "run-A" / "Functional").mkdir(parents=True)
    (run / "run-A" / "Functional" / "PDI.mat").touch()
    (run / "run-B").mkdir()
    (run / "run-B" / "PDI.mat").touch()

    rows = [
        (root, "P", "C1", "sub-01", "ses-01", "run-A", "Functional/PDI.mat", f"{anat}/"),
        (root, "P", "C1", "sub-01", "ses-01", "run-B", "PDI.mat", f"{anat}/"),
        (root, "Q", "C2", "sub-01", "ses-01", "run-C", "", f"{anat}/"),
    ]
    csv = tmp_path / "locations.csv"
    csv.write_text(HEADER + "\n" + "\n".join(",".join(r) for r in rows) + "\n")
    return csv, disk, anat


def test_load_columns_and_functional_paths(layout):
    csv, disk, _ = layout
    df = load_fusi_data(csv_path=csv, check=False)

    assert list(df.columns) == [
        "project", "condition", "anatomical_path", "functional_path", "PDI_mat"
    ]
    run = disk / "P" / "Data_analysis" / "sub-01" / "ses-01"
    assert df["functional_path"].tolist() == [str(run / "run-A" / "Functional"), str(run / "run-B"), ""]
    assert df["PDI_mat"].tolist() == [
        str(run / "run-A" / "Functional" / "PDI.mat"), str(run / "run-B" / "PDI.mat"), ""
    ]


def test_load_project_filter(layout):
    csv, _, _ = layout
    assert load_fusi_data(project="P", csv_path=csv, check=False)["project"].tolist() == ["P", "P"]
    with pytest.raises(ValueError, match="Unknown project"):
        load_fusi_data(project="nope", csv_path=csv, check=False)


def test_check_reports_yes_no_and_no_prepPDI(layout):
    csv, _, _ = layout
    report = check_fusi_data(csv_path=csv, show_problems=False)

    assert "prepPDI_mat" not in report.columns
    assert report["anatomic_mat"].tolist() == ["YES"] * 3
    assert report["Transformation_mat"].tolist() == ["YES"] * 3
    assert report["functional_path_exists"].tolist() == ["YES", "YES", "NO"]
    assert report["PDI_mat_exists"].tolist() == ["YES", "YES", "NO"]


def test_check_missing_file_is_flagged(layout):
    csv, _, anat = layout
    (anat / "Transformation.mat").unlink()
    report = check_fusi_data(csv_path=csv, show_problems=False)
    assert report["anatomic_mat"].tolist() == ["YES"] * 3
    assert report["Transformation_mat"].tolist() == ["NO"] * 3


def test_load_prints_missing_summary(layout, capsys):
    csv, _, _ = layout
    load_fusi_data(csv_path=csv)
    out = capsys.readouterr().out
    assert "anatomic.mat: 0" in out
    assert "Transformation.mat: 0" in out
    assert "PDI.mat: 1" in out

    load_fusi_data(csv_path=csv, check=False)
    assert capsys.readouterr().out == ""


def test_load_displays_csv_rows_with_missing_files(layout, capsys):
    csv, _, _ = layout
    load_fusi_data(csv_path=csv)
    out = capsys.readouterr().out
    # only the third csv row (line 4: header + 2 rows before it + itself) lacks PDI.mat
    assert "run-C" in out
    assert "run-A" not in out
    assert "PDI.mat" in out
