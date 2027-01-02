"""POST /api/data/backup/restore — apply a (possibly partial) backup.

Round 2 of N2. Wraps the whole apply in a single SQLAlchemy transaction;
any error rolls back. Returns a structured summary of what landed, what
was skipped, and any FK-resolution warnings.

Two modes:
  - "all_skip_duplicates": import every row that isn't here already.
  - "partial": import only the rows the user picked, plus what travels with
    them (`CHILD_LINKS`) and what they need (`PULL_IN`).

A row that is already here, by id or by its duplicate key, is never
overwritten. Anything in the file that pointed at it points at the row that
stayed. A recipe, list, template or plan that is already here also keeps its
own contents (`ChildLink.is_content`).
"""
import json
import logging
import os
from collections import Counter
from dataclasses import asdict, fields
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import insert, select

from dora_api.app import db
from dora_api.features.auth.admin_gate import require_admin
from dora_api.features.data.backup import schema_version_error
from dora_api.features.data.uploads import staged_path
from dora_api.features.data._errors import DataError, invalid, respond_to, rolled_back, upload_missing
from dora_api.features.data.restore_shared import (
    CHILD_LINKS,
    CONTENT_LINKS,
    PULL_IN,
    SECTION_BY_BACKUP_KEY,
    SECTIONS,
    Section,
    decode_value,
    existing_duplicate_keys,
    existing_ids,
    is_link_table,
    link_targets,
    number_ingredients,
    parents_first,
    row_id,
    table_for,
    unique_column_sets,
)
from dora_api.features.routers import DATA_ROUTER
from dora_api.features.substitutes.canonical import canonical_pair
from dora_api.features.substitutes.metadata import SubstituteMetadata, build_metadata
from dora_api.infrastructure.api_response import ok
from dora_api.infrastructure.decorators import has_request_body
from dora_api.infrastructure.utils import get_request_body

_LOGGER = logging.getLogger(__name__)


MODE_ALL_SKIP_DUPLICATES = "all_skip_duplicates"
MODE_PARTIAL = "partial"
ALLOWED_MODES = (MODE_ALL_SKIP_DUPLICATES, MODE_PARTIAL)


class RestoreBackupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Exactly one of these must be set. `backup` carries the document
    # inline (small files, tests). `upload_id` references a file staged
    # via /api/data/uploads/* — the canonical path for the SPA now that
    # chunked-resumable uploads are the default.
    backup: dict[str, Any] | None = None
    # A UUID, validated here: `staged_path` joins it into a filesystem path.
    upload_id: UUID | None = None
    # Per-section list of picked row ids, in the form `row_id` gives them.
    # Only consulted in "partial".
    selection: dict[str, list[str]] = Field(default_factory=dict)
    mode: str = MODE_ALL_SKIP_DUPLICATES


class RestoreSummary(BaseModel):
    created: dict[str, int]
    skipped: dict[str, int]
    warnings: list[str]


class _Restore:
    """One restore in progress: the file's rows, what is already here, and
    what has been written so far."""

    def __init__(self, backup: dict[str, Any]) -> None:
        self.rows: dict[str, list[dict[str, Any]]] = {
            s.backup_key: parents_first(s.backup_key, backup.get(s.backup_key, []))
            for s in SECTIONS
        }
        self.rows["recipe_ingredients"] = number_ingredients(self.rows["recipe_ingredients"])
        self.links = {s.backup_key: link_targets(s.backup_key) for s in SECTIONS}
        self.present = self._ids_already_here()
        self.added: dict[str, set[str]] = {s.backup_key: set() for s in SECTIONS}
        # File id to existing id, for rows matched by duplicate key. None when
        # several existing rows match, so there is no one row to point at.
        self.matched: dict[str, dict[str, str | None]] = {s.backup_key: {} for s in SECTIONS}
        # Rows left out because they belong to something already here.
        self.kept_out: dict[str, set[str]] = {s.backup_key: set() for s in SECTIONS}
        self.cleared_links: Counter = Counter()
        self.dropped_rows: Counter = Counter()
        self.unmatched_rows: Counter = Counter()

    def _ids_already_here(self) -> dict[str, set[str]]:
        wanted: dict[str, set[str]] = {
            s.backup_key: {
                str(row["id"]) for row in self.rows[s.backup_key] if row.get("id") is not None
            }
            for s in SECTIONS
        }
        for backup_key, rows in self.rows.items():
            for column, target in self.links[backup_key].items():
                wanted[target].update(str(row[column]) for row in rows if row.get(column) is not None)
        return {
            key: set() if is_link_table(key) else existing_ids(key, ids)
            for key, ids in wanted.items()
        }

    # ── Partial mode ────────────────────────────────────────────────────

    def keep_only(self, selection: dict[str, list[str]]) -> None:
        """Narrow the file to the picked rows, their children and the rows
        they need, repeating until nothing more comes in."""
        picked = {key: set(selection.get(key, [])) for key in self.rows}
        by_id = {
            key: {row_id(key, row): row for row in rows} for key, rows in self.rows.items()
        }
        changed = True
        while changed:
            before = sum(len(ids) for ids in picked.values())
            for link in CHILD_LINKS:
                picked[link.child].update(
                    child_id for child_id, row in by_id[link.child].items()
                    if str(row.get(link.column)) in picked[link.parent]
                )
            for backup_key, column in PULL_IN:
                target = self.links[backup_key][column]
                for picked_id in list(picked[backup_key]):
                    wanted = str(by_id[backup_key].get(picked_id, {}).get(column))
                    if wanted in by_id[target] and wanted not in self.present[target]:
                        picked[target].add(wanted)
            changed = sum(len(ids) for ids in picked.values()) != before

        # A link between two rows comes along when both ends will be here.
        for backup_key in self.rows:
            if not is_link_table(backup_key) or backup_key in CONTENT_LINKS:
                continue
            picked[backup_key].update(
                link_id for link_id, row in by_id[backup_key].items()
                if all(
                    str(row.get(column)) in self.present[target] | picked[target]
                    for column, target in self.links[backup_key].items()
                )
            )

        self.rows = {
            key: [row for row in rows if row_id(key, row) in picked[key]]
            for key, rows in self.rows.items()
        }

    # ── Writing ─────────────────────────────────────────────────────────

    def apply(self) -> RestoreSummary:
        created: dict[str, int] = {}
        skipped: dict[str, int] = {}
        for section in SECTIONS:
            key = section.backup_key
            created[key] = self._restore_section(section)
            skipped[key] = len(self.rows[key]) - created[key]
        return RestoreSummary(created=created, skipped=skipped, warnings=self._warnings())

    def _restore_section(self, section: Section) -> int:
        rows = self.rows[section.backup_key]
        if not rows:
            return 0
        existing_keys: dict[Any, str | None] = {}
        if section.duplicate_key_fn is not None:
            existing_keys = existing_duplicate_keys(
                section.backup_key,
                [row.get(section.match_column) for row in rows] if section.match_column else (),
            )
        unique_sets = unique_column_sets(section.backup_key)
        return sum(self._restore_row(section, row, existing_keys, unique_sets) for row in rows)

    def _restore_row(
        self, section: Section, row: dict[str, Any],
        existing_keys: dict[Any, str | None], unique_sets: list[tuple[str, ...]],
    ) -> bool:
        key = section.backup_key
        table = table_for(key)
        file_id = row_id(key, row)
        if file_id in self.present[key]:
            return False

        # A column the file doesn't have (an older backup) stays out of the
        # INSERT, so its default applies rather than an explicit NULL.
        values = {
            c.name: decode_value(row[c.name], c.type) for c in table.columns
            if c.name in row and c.name not in section.excluded_columns
        }
        for column, target in self.links[key].items():
            existing = self.matched[target].get(str(values.get(column)))
            if existing is not None:
                values[column] = UUID(existing)

        if section.duplicate_key_fn is not None:
            duplicate_key = section.duplicate_key_fn(values)
            if duplicate_key is not None and duplicate_key in existing_keys:
                existing = existing_keys[duplicate_key]
                self.matched[key][file_id] = existing
                if existing is not None:
                    self.present[key].add(existing)
                return False
        if section.match_only:
            self.unmatched_rows[key] += 1
            return False

        if self._belongs_to_something_kept(key, row):
            self.kept_out[key].add(file_id)
            return False
        if not self._settle_missing_links(section, table, values):
            return False
        if key == "stock_item_substitutes" and not _order_substitute_pair(values):
            return False
        if self._already_taken(table, values, unique_sets):
            return False

        db.session.execute(insert(table).values(**values))
        self.added[key].add(file_id)
        self.present[key].add(file_id)
        return True

    def _belongs_to_something_kept(self, key: str, row: dict[str, Any]) -> bool:
        link = CONTENT_LINKS.get(key)
        if link is not None:
            parent = str(row.get(link.column))
            if parent in self.matched[link.parent] or (
                parent in self.present[link.parent] and parent not in self.added[link.parent]
            ):
                return True
        return any(
            str(row.get(column)) in self.kept_out[target]
            for column, target in self.links[key].items()
            if not table_for(key).columns[column].nullable
        )

    def _settle_missing_links(self, section: Section, table, values: dict[str, Any]) -> bool:
        """Clear the optional links that lead nowhere. False when the row
        can't stand without one."""
        missing = {
            column: target for column, target in self.links[section.backup_key].items()
            if values.get(column) is not None and str(values[column]) not in self.present[target]
        }
        required = next((c for c in missing if not table.columns[c].nullable), None)
        if required is None and section.needs_one_of and missing:
            if all(values.get(c) is None or c in missing for c in section.needs_one_of):
                required = next(c for c in section.needs_one_of if c in missing)
        if required is not None:
            self.dropped_rows[(section.backup_key, missing[required])] += 1
            return False
        for column, target in missing.items():
            values[column] = None
            self.cleared_links[(section.backup_key, target)] += 1
        return True

    @staticmethod
    def _already_taken(table, values: dict[str, Any], unique_sets: list[tuple[str, ...]]) -> bool:
        """Whether a unique column set (a barcode, a product's one pantry
        item, a user's one setting per provider) is already in use."""
        for columns in unique_sets:
            if any(values.get(c) is None for c in columns):
                continue
            taken = db.session.execute(
                select(table.c[columns[0]]).where(*[table.c[c] == values[c] for c in columns]).limit(1)
            ).first()
            if taken is not None:
                return True
        return False

    def _warnings(self) -> list[str]:
        def label(key: str) -> str:
            return SECTION_BY_BACKUP_KEY[key].label

        def rows(count: int) -> str:
            return f"{count} row{'' if count == 1 else 's'}"

        return [
            f"{label(key)}: {rows(count)} skipped. {label(target)} not on this install."
            for (key, target), count in self.dropped_rows.items()
        ] + [
            f"{label(key)}: {rows(count)} restored with a link removed. {label(target)} not on this install."
            for (key, target), count in self.cleared_links.items()
        ] + [
            f"{label(key)}: {rows(count)} skipped. Create a key with the same name, then restore again."
            for key, count in self.unmatched_rows.items()
        ]


def _order_substitute_pair(values: dict[str, Any]) -> bool:
    """Put a re-pointed pair back in stored order, turning its ratio round with
    it. False when both ends are now the same item."""
    first, second = values["stock_item_a_id"], values["stock_item_b_id"]
    if first == second:
        return False
    a_id, b_id = canonical_pair(first, second)
    if a_id == first:
        return True
    ratio = build_metadata(
        SubstituteMetadata(**{f.name: values.get(f.name) for f in fields(SubstituteMetadata)}),
        from_id=first, canonical_a_id=a_id,
    )
    values.update(asdict(ratio), stock_item_a_id=a_id, stock_item_b_id=b_id)
    return True


class RestoreBackupHandler:
    def handle(self, request: RestoreBackupRequest) -> RestoreSummary | DataError:
        if request.backup is not None and request.upload_id is not None:
            return invalid("Provide exactly one of 'backup' or 'upload_id'.")
        if request.backup is not None:
            return self._restore(request, request.backup)
        if request.upload_id is None:
            return invalid("Either 'backup' or 'upload_id' is required.")

        # FU-981 (5): the staged file is claimed by an atomic rename before it
        # is read, so a double-clicked Restore finds it gone and gets "upload
        # missing" instead of running the restore twice. Released back under
        # its own name when the restore doesn't commit, so it can be retried
        # with the same id (FU-977 (2)); deleted once it has.
        staged = staged_path(str(request.upload_id))
        claimed = staged.with_suffix(".restoring")
        try:
            os.rename(staged, claimed)
        except FileNotFoundError:
            return upload_missing(str(request.upload_id))
        committed = False
        try:
            backup, err = self._read_staged(claimed)
            if err is not None:
                return err
            result = self._restore(request, backup)
            committed = isinstance(result, RestoreSummary)
            return result
        finally:
            self._release_claim(claimed, staged, committed)

    def _restore(self, request: RestoreBackupRequest, backup: dict) -> RestoreSummary | DataError:
        version_error = schema_version_error(backup.get("schema_version"))
        if version_error is not None:
            return invalid(version_error)
        if request.mode not in ALLOWED_MODES:
            return invalid(f"Unknown mode '{request.mode}'.")
        for section in SECTIONS:
            if not isinstance(backup.get(section.backup_key, []), list):
                return invalid(f"Section '{section.backup_key}' must be a list.")
        for backup_key in request.selection:
            if backup_key not in SECTION_BY_BACKUP_KEY:
                return invalid(f"Unknown selection section '{backup_key}'.")

        try:
            restore = _Restore(backup)
            if request.mode == MODE_PARTIAL:
                restore.keep_only(request.selection)
            summary = restore.apply()
            db.session.commit()
        except Exception as exc:  # noqa: BLE001
            db.session.rollback()
            _LOGGER.exception("Restore failed; rolled back.")
            return rolled_back("Restore", exc)
        return summary

    @staticmethod
    def _read_staged(path) -> tuple[dict | None, DataError | None]:
        try:
            with open(path, "rb") as fh:
                doc = json.load(fh)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, invalid(f"Could not parse staged upload as JSON ({exc}).")
        if not isinstance(doc, dict):
            return None, invalid("Staged upload is not a JSON object.")
        return doc, None

    @staticmethod
    def _release_claim(claimed, staged, committed: bool) -> None:
        """Delete a claimed upload once its restore committed, so the upload
        area doesn't keep one file per restore; otherwise hand it back under
        its staged name for a retry. The /start sweep clears abandoned ones."""
        try:
            if committed:
                os.unlink(claimed)
            else:
                os.rename(claimed, staged)
        except FileNotFoundError:
            pass
        except OSError as exc:
            _LOGGER.warning("Could not release staged upload %s: %s", claimed, exc)


@DATA_ROUTER.route("/backup/restore", methods=["POST"])
@has_request_body(RestoreBackupRequest)
def restore_backup():
    # restore inserts arbitrary rows across every
    # table (users, app_settings, historic offers). Any authenticated
    # caller could invoke it before; the gate closes that HIGH-severity
    # hole.
    _, err = require_admin()
    if err is not None:
        return err
    _Request: RestoreBackupRequest = get_request_body()
    _Result = RestoreBackupHandler().handle(_Request)
    if isinstance(_Result, DataError):
        _LOGGER.warning("Restore validation failed: %s", _Result.detail)
        return respond_to(_Result)
    summary = _Result.model_dump()
    _LOGGER.info(
        "Restore complete: created=%s skipped=%s warnings=%d",
        summary["created"], summary["skipped"], len(summary["warnings"]),
    )
    return ok(summary)
