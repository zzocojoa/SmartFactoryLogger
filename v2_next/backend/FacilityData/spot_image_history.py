"""Read-only scope for offline audits of stopped image ledgers, including relocated copies."""
from __future__ import annotations

import csv
import hashlib
import json
import ntpath
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Iterator

from .spot_image_fact import SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
from .spot_image_segments import (
    ImagePart, _CATALOG, _MAX_CATALOG_BYTES, _PREFIX, _digest, _encoded, _name, _names, _rows, _stamp, _storage_days, _validation_ids,
)


def _check(ok: object) -> None:
    if not ok:
        raise ValueError("invalid or incomplete SPOT image history")


def expects_history(metadata: dict) -> bool:
    image = metadata.get("spot_image_fact_manifest")
    schema = metadata.get("schema_metadata")
    policy = schema.get("spot_image_linkage_policy") if isinstance(schema, dict) else None
    return (isinstance(image, dict) and "segments" in image
            or isinstance(policy, dict) and policy.get("authoritative_fact_file") == _CATALOG)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    _check(len(result) == len(pairs))
    return result


def _read(path: Path, limit: int) -> tuple[dict, str]:
    before = _stamp(path)
    _check(before[2] <= limit)
    with path.open("rb") as handle:
        raw = handle.read(limit + 1)
    _check(len(raw) == before[2] and before == _stamp(path))
    data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    _check(isinstance(data, dict))
    return data, hashlib.sha256(raw).hexdigest()


def _manifest_destination(manifest: dict) -> tuple[str, str, str]:
    fact, capture = manifest.get("fact_path"), manifest.get("capture_root")
    _check(isinstance(fact, str) and isinstance(capture, str))
    kind = PureWindowsPath if PureWindowsPath(fact).drive else PurePosixPath
    origin, images = kind(fact), kind(capture)
    _check(all(p.is_absolute() and ".." not in p.parts and "\x00" not in str(p) for p in (origin, images)))
    targets = [str(origin.parent), str(images)]
    if kind is PureWindowsPath:
        targets = [ntpath.normcase(p) for p in targets]
    return targets[0], targets[1], origin.name


@dataclass(frozen=True)
class ClosedImageHistory:
    catalog: Path
    digest: str
    manifest: dict
    final_digest: str
    parts: tuple[dict, ...]
    stamps: tuple[tuple[int, ...], ...]
    archive_view: tuple | None = None
    archives: tuple = ()
    archive_zstd: Path | None = None

    @property
    def paths(self) -> tuple[Path, ...]:
        return tuple(self.catalog.with_name(part["name"]) for part in self.parts)

    @property
    def count(self) -> int:
        return self.manifest["segments"]["total_rows"]

    def confirm(self) -> None:
        _check(closed_history(self.catalog, archive_zstd=self.archive_zstd) == self)

    @property
    def physical_paths(self) -> tuple[Path, ...]:
        archives = {entry.part.name: entry for entry in self.archives}
        paths = []
        if self.archive_view:
            paths.append(self.archive_view[0])
        for path in self.paths:
            if path.name in archives:
                entry = archives[path.name]
                paths.extend((entry.archive, entry.receipt))
                if entry.retirement:
                    paths.append(entry.retirement[0])
            else:
                paths.append(path)
        return tuple(paths)

    @contextmanager
    def materialized_part(self, index: int):
        path, part, stamp = self.paths[index], self.parts[index], self.stamps[index]
        archived = next((entry for entry in self.archives if entry.part.name == path.name), None)
        if archived is not None:
            with archived.materialized(self.archive_zstd) as restored:
                _check(_digest(restored, part['stamp'][2]) == part['sha256'])
                yield restored
        else:
            _check(_stamp(path) == stamp and _digest(path, stamp[2]) == part['sha256'])
            yield path
            _check(_stamp(path) == stamp)

    def part_pins(self) -> list[dict]:
        from scripts.persistence_audit_inputs import snapshot_file

        archives = {entry.part.name: entry for entry in self.archives}
        result = []
        for path, part in zip(self.paths, self.parts, strict=True):
            archived = archives.get(path.name)
            if archived is None:
                result.append(snapshot_file(path))
            else:
                physical, receipt = archived.pins()
                pin = dict(path=str(path), bytes=part['stamp'][2], sha256=part['sha256'],
                           representation='zstd', archive=physical, receipt=receipt)
                if archived.retirement:
                    pin['retirement'] = snapshot_file(archived.retirement[0])
                result.append(pin)
        return result

    def confirm_manifest(self, manifest: dict) -> None:
        """A live prefix may be superseded only by this same logical destination."""
        root, capture, name = _manifest_destination(manifest)
        actual_root, actual_capture, _ = _manifest_destination(self.manifest)
        _check((root, capture) == (actual_root, actual_capture) and name in {part["name"] for part in self.parts})
        if "image_shutdown_id" in manifest:
            _check(manifest == self.manifest)

    def rows(self) -> Iterator[list[str]]:
        """Sequential rows as in the one-header legacy export. No full ledger in RAM."""
        try:
            with _validation_ids() as seen:
                for index, part in enumerate(self.parts):
                    count = 0
                    low = high = ""
                    with self.materialized_part(index) as path:
                        for row in _rows(path):
                            seen.execute("INSERT INTO seen VALUES (?)", (row[0],))
                            count += 1
                            low = min(low, row[0]) if low else row[0]
                            high = max(high, row[0])
                            yield row
                    _check((count, low, high) == (part["rows"], part["smallest"], part["largest"]))
            self.confirm()
        except (RuntimeError, sqlite3.IntegrityError, csv.Error, OSError) as exc:
            raise ValueError("invalid SPOT image history rows") from exc


def closed_history(path: Path, *, archive_zstd: Path | None = None) -> ClosedImageHistory | None:
    """Return metadata only. Consume rows() or check each physical file against parts before passing."""
    root = path.parent
    catalog = root / _CATALOG
    final = root / SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    try:
        if path.name.lower().endswith(".zst") or (root.is_dir() and any(
                name.lower().startswith("spot_image_fact") and name.lower().endswith(".zst")
                for name in os.listdir(root))):
            raise ValueError("compressed SPOT image history requires a supported archive reader")
        if not os.path.lexists(catalog):
            _check(not os.path.lexists(root / 'spot_image_archive_view.json'))
            _check(path.name != _CATALOG and not path.name.lower().startswith(_PREFIX))
            _check(not os.path.lexists(root / "spot_image_fact.parts.lock"))
            if root.is_dir():
                _check(not any(p.name.lower().startswith(_PREFIX) for p in root.iterdir()))
            if os.path.lexists(final):
                _check("segments" not in _read(final, 65536)[0])
            return None
        data, digest = _read(catalog, _MAX_CATALOG_BYTES)
        manifest, final_digest = _read(final, 65536)
        summary = manifest["segments"]
        body = data["body"]
        _check(type(body["schema"]) is int and body["schema"] == 1 and body["pending"] is None
               and hashlib.sha256(_encoded(body)).hexdigest() == data["checksum"])
        _check(isinstance(body["parts"], list) and body["parts"])
        storage_days = _storage_days(body)
        parts = tuple(body["parts"])
        _check(summary["file"] == _CATALOG and summary["sha256"] == digest
               and type(summary["count"]) is int and summary["count"] == len(parts)
               and type(summary["total_rows"]) is int and manifest["enabled"] is True
               and isinstance(manifest["image_shutdown_id"], str) and manifest["image_shutdown_id"].strip())
        # The original path is an identity only. Never open it when reading copies.
        source_root, source_capture, origin_name = _manifest_destination(manifest)
        binding = hashlib.sha256("\0".join((source_root, source_capture)).encode("utf-8", "surrogatepass")).hexdigest()
        _check(binding == body["binding"] and origin_name == _name(len(parts) - 1))
        names = {_name(i) for i in range(len(parts))}
        view, archives = None, ()
        relocated = os.path.normcase(str(root.resolve())) != os.path.normcase(source_root)
        if os.path.lexists(root / 'spot_image_archive_view.json'):
            from scripts.spot_image_archive_view import read_view
            view, archives = read_view(root, digest, binding, parts, storage_days)
        elif os.path.lexists(root / 'spot_image_archives'):
            from scripts.spot_image_archive_native import native_refs
            logical_parts = [ImagePart(**dict(part, stamp=tuple(part['stamp'])), storage_day=day)
                             for part, day in zip(parts, storage_days, strict=True)]
            archives = tuple(native_refs(root, logical_parts, binding, relocated=relocated).values())
        if view is not None:
            # An audit representation is intentionally confined to a relocated
            # copy. Never accept a missing native file by discovering a bundle.
            _check(relocated)
        if archives and archive_zstd is None and os.environ.get('SFL_IMAGE_ARCHIVE_ZSTD'):
            archive_zstd = Path(os.environ['SFL_IMAGE_ARCHIVE_ZSTD'])
        archived = {entry.part.name: entry for entry in archives}
        _check(path.name in names | {_CATALOG} and _names(root) == names - archived.keys())
        stamps = []
        for i, part in enumerate(parts):
            _check(part["name"] == _name(i) and type(part["rows"]) is int and part["rows"] >= 0
                   and re.fullmatch("[0-9a-f]{64}", part["sha256"])
                   and isinstance(part["stamp"], list) and len(part["stamp"]) == 5)
            if part['name'] in archived:
                stamps.append(archived[part['name']].archive_stamp)
                continue
            stamp = _stamp(root / _name(i))
            # Inode and timestamps change during copying. Pin the copy's own identity.
            _check(type(part["stamp"][2]) is int and stamp[2] == part["stamp"][2])
            stamps.append(stamp)
        _check(sum(p["rows"] for p in parts) == summary["total_rows"]
               and type(manifest["row_count"]) is int and manifest["row_count"] == parts[-1]["rows"]
               and manifest["sha256"] == parts[-1]["sha256"])
        return ClosedImageHistory(catalog, digest, manifest, final_digest, parts, tuple(stamps),
                                  view, archives, archive_zstd)
    except (KeyError, TypeError, RuntimeError, OSError, RecursionError) as exc:
        raise ValueError("missing or invalid closed SPOT image history") from exc
