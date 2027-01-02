"""POST /api/data/backup/inspect — preview a backup file.

Two input paths:
  - JSON body containing `{"upload_id": "<uuid>"}` references a file
    previously staged via /api/data/uploads/*. The endpoint
    stream-parses the staged file with ijson so peak RAM stays bounded
    regardless of file size.
  - JSON body containing a backup document directly (small files, tests).

Multipart uploads here are no longer the canonical path — the SPA always
chunked-uploads via /uploads/* now — but they're kept as a fallback for
curl-style ad-hoc inspection.

The response carries per-section row counts, the duplicate-flagged
names, AND a per-section sample of up to PREVIEW_ROW_LIMIT row labels so
the SPA can render the tree without re-downloading the file. Sections
that overflow the limit set `truncated: true`.
"""
import logging
import os
import tempfile
from itertools import islice
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

import ijson
from flask import request
from dora_api.features.auth.admin_gate import require_admin
from dora_api.features.data.backup import schema_version_error
from dora_api.features.data._errors import DataError, invalid, respond_to, upload_missing
from dora_api.features.data.restore_shared import (
    SECTIONS,
    existing_duplicate_keys,
    existing_ids,
    link_targets,
)
from dora_api.features.data.uploads import is_valid_upload_id, staged_path
from dora_api.features.routers import DATA_ROUTER
from dora_api.infrastructure.api_response import bad_request, ok

_LOGGER = logging.getLogger(__name__)


# Per-section row-label preview cap. Keeps the inspect response small
# enough for the SPA to load without a second download even when the
# backup is huge.
PREVIEW_ROW_LIMIT = 500

# Direct-upload (non-staged) cap. The chunked path goes through
# /api/data/uploads/* and has its own (2 GB) cap.
DIRECT_UPLOAD_MAX_BYTES = 500 * 1024 * 1024
CHUNK_BYTES = 8 * 1024 * 1024


def _stream_upload_to_tempfile(upload) -> tuple[str | None, str | None]:
    """Drain a Werkzeug FileStorage into a temp file. Used by the
    multipart fallback path; the chunked-upload path stages directly to
    `data/uploads/` and skips this entirely.
    """
    fd, path = tempfile.mkstemp(prefix="dora-backup-", suffix=".json")
    written = 0
    try:
        with os.fdopen(fd, "wb") as out:
            while True:
                chunk = upload.stream.read(CHUNK_BYTES)
                if not chunk:
                    break
                written += len(chunk)
                if written > DIRECT_UPLOAD_MAX_BYTES:
                    return None, (
                        f"Backup file is larger than the "
                        f"{DIRECT_UPLOAD_MAX_BYTES // (1024 * 1024)} MB direct-upload limit. "
                        f"Use the chunked upload path for larger files."
                    )
                out.write(chunk)
        return path, None
    except Exception:
        try:
            os.unlink(path)
        except OSError:
            pass
        raise


def _resolve_file_path() -> tuple[Path | None, DataError | None, bool]:
    """Returns (path_on_disk, error, owns_path).

    `owns_path` indicates whether the caller should unlink the file
    after parsing (True for multipart temp files, False for staged
    uploads we leave around for /restore).

    If the request body is a backup document directly (no `upload_id`,
    no multipart), returns (None, None, False) — the inline-JSON path
    is handled separately below.
    """
    # Path 1: chunked-stage reference.
    body = request.get_json(silent=True)
    if isinstance(body, dict) and isinstance(body.get("upload_id"), str):
        upload_id = body["upload_id"]
        if not is_valid_upload_id(upload_id):
            return None, invalid("Malformed upload_id."), False
        path = staged_path(upload_id)
        if not path.exists():
            return None, upload_missing(upload_id), False
        return path, None, False

    # Path 2: multipart fallback.
    if request.files:
        upload = next(iter(request.files.values()), None)
        if upload is None:
            return None, invalid("No file in upload."), False
        tmp, err = _stream_upload_to_tempfile(upload)
        if err is not None:
            return None, invalid(err), False
        return Path(tmp), None, True

    # Path 3: inline JSON.
    return None, None, False


def _stream_metadata(path: Path) -> dict[str, Any]:
    """Pull schema_version, exported_at, exported_by, sections out of the
    file using ijson's prefix-targeted parse — never instantiates the
    whole document.
    """
    meta: dict[str, Any] = {}
    with open(path, "rb") as fh:
        for prefix, event, value in ijson.parse(fh):
            if prefix == "schema_version" and event == "number":
                meta["schema_version"] = value
            elif prefix == "exported_at" and event == "string":
                meta["exported_at"] = value
            elif prefix == "exported_by" and event == "string":
                meta["exported_by"] = value
            elif prefix == "sections.item" and event == "string":
                meta.setdefault("sections", []).append(value)
            elif prefix == "sections" and event == "end_array":
                # We have everything we need from the metadata block once
                # `sections` closes. Real data sections live after.
                break
    return meta


def _iter_section_rows(path: Path, section: str) -> Iterator[dict[str, Any]]:
    """Yield each row dict of a section without buffering the whole list."""
    with open(path, "rb") as fh:
        yield from ijson.items(fh, f"{section}.item")


def _chunked(rows: Iterable[dict[str, Any]]) -> Iterator[list[dict[str, Any]]]:
    iterator = iter(rows)
    while chunk := list(islice(iterator, PREVIEW_ROW_LIMIT)):
        yield chunk


def _row_label(row: dict[str, Any]) -> str | None:
    return row.get("name") or row.get("username")


def _summarise(
    meta: dict[str, Any], rows_for: Callable[[str], Iterable[dict[str, Any]] | None],
) -> tuple[dict | None, str | None]:
    """Counts, duplicate names and a sample per section, from whichever
    reader the caller has: a streamed file or an inline document (FU-948 (1)
    — they were two copies of this). `rows_for` returns None for a section
    that isn't a list."""
    version_error = schema_version_error(meta.get("schema_version"))
    if version_error is not None:
        return None, version_error

    entity_counts: dict[str, int] = {}
    duplicates: dict[str, list[str]] = {}
    samples: dict[str, dict[str, Any]] = {}

    # File id to existing id, so a product at a store this install knows under
    # another id still reads as a duplicate.
    matched: dict[str, dict[str, str | None]] = {}

    for section in SECTIONS:
        backup_key = section.backup_key
        rows = rows_for(backup_key)
        if rows is None:
            return None, f"Section '{backup_key}' must be a list."
        existing_keys = existing_duplicate_keys(backup_key) if section.pickable else {}
        links = link_targets(backup_key)
        matched[backup_key] = {}

        count = 0
        dup_names: list[str] = []
        sample_rows: list[dict[str, Any]] = []
        for chunk in _chunked(rows):
            here = existing_ids(
                backup_key, [str(r["id"]) for r in chunk if r.get("id")],
            ) if section.pickable else set()
            for row in chunk:
                count += 1
                row_id = str(row["id"]) if row.get("id") is not None else f"row-{count}"
                duplicate = row_id in here
                if section.pickable and not duplicate:
                    key = section.duplicate_key_fn({
                        **row,
                        **{c: matched[t].get(str(row.get(c))) or row.get(c)
                           for c, t in links.items() if t in matched},
                    })
                    if key is not None and key in existing_keys:
                        duplicate = True
                        matched[backup_key][row_id] = existing_keys[key]
                label = _row_label(row)
                if duplicate:
                    dup_names.append(label or row_id)
                if len(sample_rows) < PREVIEW_ROW_LIMIT:
                    sample_rows.append({
                        "id": row_id,
                        "name": label,
                        # What tells unnamed rows apart.
                        "date": row.get("start_date") or row.get("created_at"),
                        "duplicate": duplicate,
                    })

        entity_counts[backup_key] = count
        if dup_names:
            duplicates[backup_key] = dup_names
        samples[backup_key] = {
            "rows": sample_rows,
            "truncated": count > PREVIEW_ROW_LIMIT,
        }

    return {
        "schema_version": meta.get("schema_version"),
        "exported_at": meta.get("exported_at"),
        "exported_by": meta.get("exported_by"),
        "sections": meta.get("sections", []),
        "entity_counts": entity_counts,
        "duplicates": duplicates,
        "samples": samples,
    }, None


def _inspect_streamed(path: Path) -> tuple[dict | None, str | None]:
    return _summarise(_stream_metadata(path), lambda key: _iter_section_rows(path, key))


def _inspect_inline(payload: dict) -> tuple[dict | None, str | None]:
    """Fallback path for callers that POSTed the doc directly. Memory-bound
    by definition — kept for tests and curl-style inspection."""
    def rows_for(backup_key: str) -> list[dict[str, Any]] | None:
        rows = payload.get(backup_key, [])
        return rows if isinstance(rows, list) else None
    return _summarise(payload, rows_for)


@DATA_ROUTER.route("/backup/inspect", methods=["POST"])
def inspect_backup():
    # inspect reads uploaded backup contents,
    # including any user rows the file would carry into a restore.
    # Same admin gate as the restore endpoint itself.
    _, admin_err = require_admin()
    if admin_err is not None:
        return admin_err
    path, err, owns_path = _resolve_file_path()
    if err is not None:
        _LOGGER.warning("inspect_backup rejected upload: %s", err.detail)
        return respond_to(err)

    try:
        if path is not None:
            result, err = _inspect_streamed(path)
        else:
            body = request.get_json(silent=True)
            if not isinstance(body, dict):
                return bad_request(
                    "Body must be {\"upload_id\": ...}, a backup document, or a "
                    "multipart upload."
                )
            result, err = _inspect_inline(body)

        if err is not None:
            return bad_request(err)
        return ok(result)
    except ValueError as exc:
        # An id or date in the file that isn't one.
        _LOGGER.warning("inspect_backup could not read the file: %s", exc)
        return bad_request("Couldn't read that backup file.")
    finally:
        if owns_path and path is not None:
            try:
                os.unlink(path)
            except OSError:
                pass
