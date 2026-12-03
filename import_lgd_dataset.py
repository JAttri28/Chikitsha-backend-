import argparse
import csv
import hashlib
import json
from collections import Counter
from datetime import date, datetime, time, timezone
from pathlib import Path

from sqlalchemy import or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.database.session import SessionLocal
from app.models.location import (
    LocationDatasetImport,
    LocationDistrict,
    LocationState,
    LocationSubdistrict,
    LocationVillage,
)


LGD_SOURCE = "https://lgdirectory.gov.in/"
BATCH_SIZE = 2000
UNKNOWN_STATUS_VALUES = {
    "",
    "unknown",
    "unknown_not_provided",
    "not provided",
    "null",
    "none",
    "n/a",
}


def _is_active(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().casefold()
    if normalized in UNKNOWN_STATUS_VALUES:
        return None
    if normalized in {"active", "yes", "true", "1"}:
        return True
    if normalized in {"inactive", "no", "false", "0"}:
        return False
    raise ValueError(f"Unrecognized LGD status value: {value!r}")


def _rows(
    path: Path,
    *,
    required: tuple[str, ...],
    parent_column: str | None = None,
):
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.DictReader(file)
        fields = set(reader.fieldnames or ())
        missing = set(required) - fields
        if missing:
            raise ValueError(
                f"{path.name} is missing required columns: "
                f"{', '.join(sorted(missing))}"
            )
        status_column = (
            "status"
            if "status" in fields
            else "is_active"
            if "is_active" in fields
            else None
        )

        for line_number, raw in enumerate(reader, start=2):
            if None in raw:
                raise ValueError(
                    f"{path.name}:{line_number} contains more fields than its header"
                )
            code = (raw.get("lgd_code") or "").strip()
            name = (raw.get("name") or "").strip()
            parent = (
                (raw.get(parent_column) or "").strip()
                if parent_column
                else None
            )
            if not code or len(code) > 20 or not name:
                raise ValueError(
                    f"{path.name}:{line_number} has an invalid code or name"
                )
            if parent_column and (not parent or len(parent) > 20):
                raise ValueError(
                    f"{path.name}:{line_number} has an invalid parent code"
                )

            row = {
                "lgd_code": code,
                "name": name,
                "is_active": (
                    _is_active(raw.get(status_column))
                    if status_column is not None
                    else None
                ),
            }
            if parent_column:
                row[parent_column] = parent
            if "replaced_by_lgd_code" in fields:
                replaced_by = (raw.get("replaced_by_lgd_code") or "").strip() or None
                if replaced_by is not None and len(replaced_by) > 20:
                    raise ValueError(
                        f"{path.name}:{line_number} has an invalid successor LGD code"
                    )
                row["replaced_by_lgd_code"] = replaced_by
            for source_column in ("source_village_status", "source_village_category"):
                if source_column in fields:
                    value = (raw.get(source_column) or "").strip() or None
                    if value is not None and len(value) > 50:
                        raise ValueError(
                            f"{path.name}:{line_number} has an invalid "
                            f"{source_column}"
                        )
                    row[
                        "source_status"
                        if source_column == "source_village_status"
                        else "source_category"
                    ] = value
            yield line_number, row


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _validate_files(
    files: dict[str, tuple[Path, str | None]],
    expected_rows: dict[str, int] | None = None,
) -> tuple[dict[str, int], dict[str, str]]:
    code_sets: dict[str, set[str]] = {}
    row_counts: dict[str, int] = {}
    checksums: dict[str, str] = {}

    parent_level = {
        "districts": "states",
        "subdistricts": "districts",
        "villages": "subdistricts",
    }
    for level in ("states", "districts", "subdistricts", "villages"):
        path, parent_column = files[level]
        required = ("lgd_code", "name")
        if parent_column:
            required += (parent_column,)

        codes: set[str] = set()
        count = 0
        for line_number, row in _rows(
            path, required=required, parent_column=parent_column
        ):
            code = row["lgd_code"]
            if code in codes:
                raise ValueError(
                    f"{path.name}:{line_number} duplicates LGD code {code!r}"
                )
            if parent_column:
                parent = row[parent_column]
                parent_codes = code_sets[parent_level[level]]
                if parent not in parent_codes:
                    raise ValueError(
                        f"{path.name}:{line_number} references missing "
                        f"{parent_level[level]} LGD code {parent!r}"
                    )
            codes.add(code)
            count += 1

        if expected_rows is not None and count != expected_rows[level]:
            raise ValueError(
                f"{path.name} has {count} rows; provenance records "
                f"{expected_rows[level]}"
            )
        code_sets[level] = codes
        row_counts[level] = count
        checksums[level] = _sha256(path)

    return row_counts, checksums


def _read_provenance(
    path: Path,
    files: dict[str, tuple[Path, str | None]],
) -> tuple[dict, dict[str, int], dict[str, str]]:
    provenance = json.loads(path.read_text(encoding="utf-8"))
    records = provenance.get("records")
    if not isinstance(records, dict):
        raise ValueError(f"{path.name} has no dataset records")

    expected_rows: dict[str, int] = {}
    expected_hashes: dict[str, str] = {}
    for level, (csv_path, _) in files.items():
        record = records.get(level, {})
        normalized = record.get("normalized_csv", {})
        if normalized.get("filename") != csv_path.name:
            raise ValueError(
                f"{path.name} does not describe the supplied {level} CSV"
            )
        expected_rows[level] = int(record["source_rows"])
        expected_hashes[level] = normalized["sha256"]

    provenance_hash = _sha256(path)
    return (
        provenance,
        expected_rows,
        {**expected_hashes, "__provenance__": provenance_hash},
    )


def _upsert(
    db: Session,
    model,
    path: Path,
    *,
    parent_column: str | None = None,
) -> dict[str, int]:
    required = ("lgd_code", "name") + ((parent_column,) if parent_column else ())
    counts: Counter[str] = Counter()
    batch: list[dict] = []
    seen_codes: set[str] = set()

    def write_batch(rows: list[dict]) -> None:
        if not rows:
            return
        codes = [row["lgd_code"] for row in rows]
        existing = {
            item.lgd_code: item
            for item in db.scalars(
                select(model).where(model.lgd_code.in_(codes))
            )
        }
        fields = tuple(key for key in rows[0] if key != "lgd_code")
        statement = insert(model.__table__)
        updates = {
            field: getattr(statement.excluded, field)
            for field in fields
        }
        changed = or_(
            *(
                getattr(model.__table__.c, field).is_distinct_from(
                    getattr(statement.excluded, field)
                )
                for field in fields
            )
        )
        statement = statement.on_conflict_do_update(
            index_elements=["lgd_code"],
            set_=updates,
            where=changed,
        )

        for row in rows:
            current = existing.get(row["lgd_code"])
            if current is None:
                counts["inserted"] += 1
            elif any(getattr(current, field) != row[field] for field in fields):
                counts["updated"] += 1
            else:
                counts["unchanged"] += 1
        db.execute(statement, rows)

    for line_number, row in _rows(
        path, required=required, parent_column=parent_column
    ):
        if row["lgd_code"] in seen_codes:
            raise ValueError(
                f"{path.name}:{line_number} duplicates LGD code "
                f"{row['lgd_code']!r}"
            )
        seen_codes.add(row["lgd_code"])
        batch.append(row)
        if len(batch) >= BATCH_SIZE:
            write_batch(batch)
            batch.clear()
    write_batch(batch)
    return {
        "inserted": counts["inserted"],
        "updated": counts["updated"],
        "unchanged": counts["unchanged"],
        "rejected": 0,
    }


def _append_import_run(
    existing_history: dict | None,
    *,
    imported_at: datetime | None,
    inserted_count: int,
    updated_count: int,
    unchanged_count: int,
    rejected_count: int,
    run: dict,
) -> dict:
    runs = list(existing_history.get("runs", [])) if existing_history else []
    if not runs and existing_history:
        runs.append(
            {
                "run_at": (
                    imported_at.isoformat()
                    if imported_at is not None
                    else None
                ),
                "totals": {
                    "inserted": inserted_count,
                    "updated": updated_count,
                    "unchanged": unchanged_count,
                    "rejected": rejected_count,
                },
                "by_dataset": existing_history,
            }
        )
    runs.append(run)
    return {"runs": runs}


def import_dataset(
    db: Session,
    *,
    version: str,
    downloaded_at: date,
    states: Path,
    districts: Path,
    subdistricts: Path,
    villages: Path,
    provenance_path: Path | None = None,
) -> LocationDatasetImport:
    files = {
        "states": (states, None),
        "districts": (districts, "state_code"),
        "subdistricts": (subdistricts, "district_code"),
        "villages": (villages, "subdistrict_code"),
    }
    provenance: dict | None = None
    expected_rows: dict[str, int] | None = None
    expected_hashes: dict[str, str] = {}
    provenance_hash: str | None = None
    if provenance_path is not None:
        provenance, expected_rows, provenance_hashes = _read_provenance(
            provenance_path, files
        )
        expected_hashes = {
            level: provenance_hashes[level]
            for level in files
        }
        provenance_hash = provenance_hashes["__provenance__"]

    row_counts, input_hashes = _validate_files(files, expected_rows)
    for level, expected in expected_hashes.items():
        actual = input_hashes[level]
        if actual != expected:
            raise ValueError(
                f"{files[level][0].name} SHA-256 mismatch: "
                f"expected {expected}, got {actual}"
            )

    source_metadata = (
        {
            "provenance": provenance,
            "provenance_sha256": provenance_hash,
            "normalized_csv_sha256": input_hashes,
        }
        if provenance is not None
        else None
    )
    source_url = (
        f"{provenance['repository'].rstrip('/')}/tree/master/lgd"
        if provenance is not None and provenance.get("repository")
        else LGD_SOURCE
    )

    try:
        change_counts = {
            "states": _upsert(db, LocationState, states),
            "districts": _upsert(
                db, LocationDistrict, districts, parent_column="state_code"
            ),
            "subdistricts": _upsert(
                db,
                LocationSubdistrict,
                subdistricts,
                parent_column="district_code",
            ),
            "villages": _upsert(
                db, LocationVillage, villages, parent_column="subdistrict_code"
            ),
        }
        totals = Counter()
        for result in change_counts.values():
            totals.update(result)

        imported = (
            db.query(LocationDatasetImport)
            .filter_by(version=version)
            .one_or_none()
        )
        is_new_import = imported is None
        if is_new_import:
            imported = LocationDatasetImport(
                version=version,
                source_url=source_url,
                downloaded_at=datetime.combine(
                    downloaded_at, time.min, tzinfo=timezone.utc
                ),
                state_count=row_counts["states"],
                district_count=row_counts["districts"],
                subdistrict_count=row_counts["subdistricts"],
                village_count=row_counts["villages"],
            )
            db.add(imported)
        run_at = datetime.now(timezone.utc)
        if is_new_import:
            imported.imported_at = run_at
            imported.inserted_count = totals["inserted"]
            imported.updated_count = totals["updated"]
            imported.unchanged_count = totals["unchanged"]
            imported.rejected_count = totals["rejected"]
            imported.source_metadata = source_metadata
        elif imported.source_metadata != source_metadata:
            raise ValueError(
                f"Dataset version {version!r} already exists with different "
                "source metadata; use a new version."
            )
        imported.change_counts_json = _append_import_run(
            imported.change_counts_json,
            imported_at=imported.imported_at,
            inserted_count=imported.inserted_count,
            updated_count=imported.updated_count,
            unchanged_count=imported.unchanged_count,
            rejected_count=imported.rejected_count,
            run={
                "run_at": run_at.isoformat(),
                "totals": {
                    "inserted": totals["inserted"],
                    "updated": totals["updated"],
                    "unchanged": totals["unchanged"],
                    "rejected": totals["rejected"],
                },
                "by_dataset": change_counts,
            },
        )

        if provenance_path is not None:
            if _sha256(provenance_path) != provenance_hash:
                raise ValueError("Provenance file changed during import")
        for level, expected in expected_hashes.items():
            if _sha256(files[level][0]) != expected:
                raise ValueError(
                    f"{files[level][0].name} changed during import"
                )

        db.commit()
        db.refresh(imported)
        return imported
    except Exception:
        db.rollback()
        raise


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Import a validated, versioned LGD CSV snapshot into PostgreSQL."
    )
    parser.add_argument("--version")
    parser.add_argument("--downloaded-at", type=date.fromisoformat)
    parser.add_argument("--states", required=True, type=Path)
    parser.add_argument("--districts", required=True, type=Path)
    parser.add_argument("--subdistricts", required=True, type=Path)
    parser.add_argument("--villages", required=True, type=Path)
    parser.add_argument("--provenance", type=Path)
    parser.add_argument(
        "--validate-only",
        action="store_true",
        help="Validate source hashes, row counts, statuses, and parent relationships without database access.",
    )
    args = parser.parse_args()

    if args.validate_only:
        if args.provenance is None:
            parser.error("--provenance is required with --validate-only")
        files = {
            "states": (args.states, None),
            "districts": (args.districts, "state_code"),
            "subdistricts": (args.subdistricts, "district_code"),
            "villages": (args.villages, "subdistrict_code"),
        }
        _, expected_rows, expected_hashes = _read_provenance(
            args.provenance, files
        )
        row_counts, input_hashes = _validate_files(files, expected_rows)
        for level in files:
            if input_hashes[level] != expected_hashes[level]:
                raise ValueError(
                    f"{files[level][0].name} SHA-256 mismatch: "
                    f"expected {expected_hashes[level]}, got {input_hashes[level]}"
                )
            print(
                f"{level}: rows={row_counts[level]} "
                f"sha256={input_hashes[level]}"
            )
        print(
            "Validation passed: all staged files match provenance; "
            "codes are unique and parent references resolve."
        )
        return
    if args.version is None or args.downloaded_at is None:
        parser.error("--version and --downloaded-at are required for an import")

    db = SessionLocal()
    try:
        result = import_dataset(
            db,
            version=args.version,
            downloaded_at=args.downloaded_at,
            states=args.states,
            districts=args.districts,
            subdistricts=args.subdistricts,
            villages=args.villages,
            provenance_path=args.provenance,
        )
        print(
            "LGD import complete: "
            f"{result.state_count} states, {result.district_count} districts, "
            f"{result.subdistrict_count} sub-districts, "
            f"{result.village_count} villages; "
            f"version={result.version}; latest_run="
            f"{result.change_counts_json['runs'][-1]['totals']}."
        )
    finally:
        db.close()


if __name__ == "__main__":
    main()
