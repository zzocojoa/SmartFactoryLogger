"""An audit copy can use verified compressed parts without changing original receipts."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import shutil
import tempfile

from backend.FacilityData.spot_image_segments import ImagePart, _encoded, _stamp
from scripts.persistence_audit_inputs import reject_links, snapshot_file, parse_json_object
from scripts.spot_image_archive import (
    ARCHIVE_DIRECTORY, ArchiveLimits, MAX_PART_BYTES, RECEIPT_BYTES, _receipt, _zstd, restore_part, verify_bundle,
)


VIEW_FILENAME = 'spot_image_archive_view.json'
VIEW_LIMIT = 4 * 1024**2
READ_LIMITS = ArchiveLimits(0, 16 * 1024**2, 10 * 1000**3)


def _require(ok, reason):
    if not ok:
        raise ValueError('image archive view: ' + reason)


def archive_reader_tool(zstd: Path | None = None):
    tool = zstd or os.environ.get('SFL_IMAGE_ARCHIVE_ZSTD')
    _require(tool and Path(tool).is_absolute(), 'approved zstd path required for archived input')
    return _zstd(Path(tool))


def _copy_synced(source, destination):
    with source.open('rb') as incoming, destination.open('xb') as outgoing:
        shutil.copyfileobj(incoming, outgoing, length=64 * 1024)
        outgoing.flush()
        os.fsync(outgoing.fileno())


@dataclass(frozen=True)
class ArchivedImagePart:
    directory: Path
    part: ImagePart
    binding: str
    archive_stamp: tuple[int, ...]
    receipt_stamp: tuple[int, ...]
    archive_sha256: str
    receipt_sha256: str
    retirement: tuple | None = None

    @property
    def archive(self):
        return self.directory / 'part.csv.zst'

    @property
    def receipt(self):
        return self.directory / 'receipt.json'

    def check(self):
        _require(_stamp(self.archive) == self.archive_stamp and _stamp(self.receipt) == self.receipt_stamp,
                 'physical archive changed')
        if self.retirement:
            marker, stamp, _ = self.retirement
            _require(_stamp(marker) == stamp, 'retirement marker changed')

    def pins(self):
        self.check()
        archive, receipt = snapshot_file(self.archive), snapshot_file(self.receipt)
        _require(archive['sha256'] == self.archive_sha256 and receipt['sha256'] == self.receipt_sha256,
                 'physical archive digest differs')
        self.check()
        return archive, receipt

    @contextmanager
    def materialized(self, zstd: Path | None = None):
        tool = archive_reader_tool(zstd)
        self.check()
        with tempfile.TemporaryDirectory(prefix='sfl-image-part-') as directory:
            restored = Path(directory) / self.part.name
            restore_part(self.directory, restored, self.part, self.binding, Path(tool), READ_LIMITS)
            self.check()
            yield restored
            self.check()


def read_view(root: Path, catalog_digest: str, binding: str, parts: tuple[dict, ...], storage_days: list):
    """Return an exact inventory of copied archives, never infer one from absence."""
    path = root / VIEW_FILENAME
    if not os.path.lexists(path):
        return None, ()
    reject_links(path)
    pin = _stamp(path)
    _require(pin[2] <= VIEW_LIMIT, 'view too large')
    with path.open('rb') as stream:
        raw = stream.read(VIEW_LIMIT + 1)
    body = parse_json_object(raw.decode('ascii'))
    _require(set(body) == {'schema', 'catalog_sha256', 'binding', 'parts'} and body['schema'] == 1
             and body['catalog_sha256'] == catalog_digest and body['binding'] == binding,
             'view does not belong to this logical catalog')
    expected = {part['name']: ImagePart(**dict(part, stamp=tuple(part['stamp'])), storage_day=day)
                for part, day in zip(parts[1:-1], storage_days[1:-1], strict=True)}
    entries = body['parts']
    _require(isinstance(entries, list) and entries, 'empty archive inventory')
    result = []
    for item in entries:
        _require(isinstance(item, dict) and set(item) == {'name', 'archive_sha256', 'receipt_sha256'}
                 and item['name'] in expected, 'invalid or duplicate archived part')
        part = expected.pop(item['name'])
        _require(not os.path.lexists(root / part.name), 'both physical representations selected')
        directory = root / ARCHIVE_DIRECTORY / part.name
        reject_links(directory)
        archive, receipt = directory / 'part.csv.zst', directory / 'receipt.json'
        archive_stamp, receipt_stamp = _stamp(archive), _stamp(receipt)
        _require(0 < archive_stamp[2] <= MAX_PART_BYTES+1024**2 and 0 < receipt_stamp[2] <= RECEIPT_BYTES,
                 'archive physical budget')
        raw_receipt = receipt.read_bytes()
        value = parse_json_object(raw_receipt.decode('ascii'))
        _require(hashlib.sha256(raw_receipt).hexdigest() == item['receipt_sha256'] and
                 value == _receipt(part, binding, archive_stamp[2], item['archive_sha256']), 'archive receipt mismatch')
        result.append(ArchivedImagePart(directory, part, binding, archive_stamp, receipt_stamp,
                                       item['archive_sha256'], item['receipt_sha256']))
    _require(_stamp(path) == pin, 'view changed while reading')
    return (path, pin, hashlib.sha256(raw).hexdigest()), tuple(result)


def create_archive_view(source: Path, destination: Path, names: set[str], zstd: Path,
                        limits: ArchiveLimits = ArchiveLimits()):
    """Copy a *stopped* logical ledger to a new audit root with selected compressed parts.

    Explicit call only. The source is unchanged and JPEGs are supplied independently
    by the caller of the existing image audit. This is an audit/rollback rehearsal
    input, not an application log destination.
    """
    from backend.FacilityData.spot_image_history import closed_history
    from backend.FacilityData.spot_image_fact import SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME
    from backend.FacilityData.spot_image_retention import RETENTION_FILENAME
    from backend.FacilityData.spot_image_segments import _binding, _exclusive, _load

    source, destination = source.absolute(), destination.absolute()
    reject_links(source)
    reject_links(destination.parent)
    _require(not os.path.lexists(destination) and not destination.is_relative_to(source), 'invalid new audit destination')
    with _exclusive(source):
        history = closed_history(source / 'spot_image_fact.parts.json')
        _require(history is not None and history.archive_view is None and not history.archives, 'native closed source required')
        parts, pending = _load(source)
        _require(pending is None and names and names <= {part.name for part in parts[1:-1]}, 'invalid archive selection')
        captures = Path(history.manifest['capture_root'])
        binding = _binding(source, captures)
        budget = sum(part.stamp[2] for part in parts)
        _require(shutil.disk_usage(destination.parent).free >= limits.reserve_bytes + budget, 'view disk reserve')
        with tempfile.TemporaryDirectory(prefix='.image-view-', dir=destination.parent) as working:
            stage = Path(working) / 'view'
            stage.mkdir()
            archive_root = stage / ARCHIVE_DIRECTORY
            archive_root.mkdir()
            entries = []
            for part in parts:
                if part.name in names:
                    original = source / ARCHIVE_DIRECTORY / part.name
                    target = archive_root / part.name
                    target.mkdir()
                    for filename in ('part.csv.zst', 'receipt.json'):
                        reject_links(original / filename)
                        _copy_synced(original / filename, target / filename)
                    receipt = verify_bundle(target, part, binding, zstd, limits)
                    entries.append(dict(name=part.name, archive_sha256=receipt['archive_sha256'],
                                        receipt_sha256=hashlib.sha256((target / 'receipt.json').read_bytes()).hexdigest()))
                else:
                    _copy_synced(source / part.name, stage / part.name)
            for name in (history.catalog.name, SPOT_IMAGE_FACT_FINAL_MANIFEST_FILENAME, RETENTION_FILENAME):
                original = source / name
                if original.exists():
                    reject_links(original)
                    before = _stamp(original)
                    if name == RETENTION_FILENAME:
                        _require(not any(os.path.lexists(str(original) + s) for s in ('-journal', '-wal', '-shm')),
                                 'unresolved retention receipt')
                    _copy_synced(original, stage / name)
                    _require(_stamp(original) == before, 'source proof changed')
            body = dict(schema=1, catalog_sha256=history.digest, binding=binding, parts=entries)
            with (stage / VIEW_FILENAME).open('xb') as handle:
                raw = _encoded(body)
                _require(handle.write(raw) == len(raw), 'short archive view write')
                handle.flush()
                os.fsync(handle.fileno())
            verified = closed_history(stage / history.catalog.name, archive_zstd=zstd)
            _require(verified is not None and verified.digest == history.digest, 'view catalog mismatch')
            # The verifier selects the tool through the same explicit configuration
            # used by external audit commands. Verify the whole row inventory before publication.
            for _ in verified.rows():
                pass
            history.confirm()
            _require(not os.path.lexists(destination), 'view destination exists')
            stage.rename(destination)
    return destination
