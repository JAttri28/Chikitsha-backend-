import csv
from datetime import datetime, timezone

import pytest

from import_lgd_dataset import (
    _append_import_run,
    _is_active,
    _rows,
    _validate_files,
)


def _write_csv(path, headers, rows):
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.DictWriter(file, fieldnames=headers)
        writer.writeheader()
        writer.writerows(rows)
    return path


def _valid_files(tmp_path):
    states = _write_csv(
        tmp_path / "states.csv",
        ["lgd_code", "name", "status"],
        [{"lgd_code": "08", "name": "Test State", "status": "UNKNOWN_NOT_PROVIDED"}],
    )
    districts = _write_csv(
        tmp_path / "districts.csv",
        ["lgd_code", "state_code", "name", "status"],
        [{"lgd_code": "001", "state_code": "08", "name": "Test District", "status": ""}],
    )
    subdistricts = _write_csv(
        tmp_path / "subdistricts.csv",
        ["lgd_code", "district_code", "name", "status"],
        [{"lgd_code": "0002", "district_code": "001", "name": "Test Block", "status": ""}],
    )
    villages = _write_csv(
        tmp_path / "villages.csv",
        [
            "lgd_code",
            "subdistrict_code",
            "name",
            "status",
            "source_village_status",
            "source_village_category",
        ],
        [
            {
                "lgd_code": "00003",
                "subdistrict_code": "0002",
                "name": "Test Village",
                "status": "UNKNOWN_NOT_PROVIDED",
                "source_village_status": "Un-Inhabitant",
                "source_village_category": "Rural",
            }
        ],
    )
    return {
        "states": (states, None),
        "districts": (districts, "state_code"),
        "subdistricts": (subdistricts, "district_code"),
        "villages": (villages, "subdistrict_code"),
    }


def test_unknown_and_blank_status_are_null_not_active():
    assert _is_active("UNKNOWN_NOT_PROVIDED") is None
    assert _is_active("") is None
    assert _is_active("Inactive") is False
    assert _is_active("Active") is True
    with pytest.raises(ValueError, match="Unrecognized LGD status"):
        _is_active("maybe")


def test_rows_keep_codes_as_strings_and_source_classifications(tmp_path):
    files = _valid_files(tmp_path)
    path, parent_column = files["villages"]
    line_number, row = next(
        _rows(
            path,
            required=("lgd_code", "name", "subdistrict_code"),
            parent_column=parent_column,
        )
    )

    assert line_number == 2
    assert row["lgd_code"] == "00003"
    assert row["subdistrict_code"] == "0002"
    assert row["is_active"] is None
    assert row["source_status"] == "Un-Inhabitant"
    assert row["source_category"] == "Rural"


def test_dataset_validation_checks_counts_uniqueness_and_parent_codes(tmp_path):
    files = _valid_files(tmp_path)

    counts, checksums = _validate_files(files)

    assert counts == {
        "states": 1,
        "districts": 1,
        "subdistricts": 1,
        "villages": 1,
    }
    assert set(checksums) == set(files)

    _write_csv(
        tmp_path / "districts.csv",
        ["lgd_code", "state_code", "name", "status"],
        [{"lgd_code": "001", "state_code": "99", "name": "Bad Parent", "status": ""}],
    )
    with pytest.raises(ValueError, match="missing states LGD code"):
        _validate_files(files)


def test_repeated_import_history_keeps_original_counts_and_records_rerun():
    first_imported_at = datetime(2026, 11, 27, tzinfo=timezone.utc)
    history = _append_import_run(
        {"states": {"inserted": 1, "updated": 0, "unchanged": 0, "rejected": 0}},
        imported_at=first_imported_at,
        inserted_count=1,
        updated_count=0,
        unchanged_count=0,
        rejected_count=0,
        run={
            "run_at": "2026-11-27T01:00:00+00:00",
            "totals": {
                "inserted": 0,
                "updated": 0,
                "unchanged": 1,
                "rejected": 0,
            },
            "by_dataset": {},
        },
    )

    assert history["runs"][0]["totals"]["inserted"] == 1
    assert history["runs"][1]["totals"]["unchanged"] == 1
