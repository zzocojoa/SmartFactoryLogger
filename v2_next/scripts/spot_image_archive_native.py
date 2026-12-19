"""Explicit native retirement of one verified archive, with a durable disposition receipt.

No automatic deletion is performed by the copy worker. A pending disposition
blocks native use until an authorized recovery accounts for the source.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4

from backend.FacilityData.metadata_publication import MetadataFile
from backend.FacilityData.spot_image_retention import _default_data_stream_only, _guard_directories
from backend.FacilityData.spot_image_segments import (
    _binding, _catalog_parts, _change_time, _digest, _encoded, _exclusive, _identity, _names, _stamp, _SealedFiles,
)
from scripts.persistence_audit_inputs import parse_json_object, reject_links
from scripts.spot_image_archive import (
    ARCHIVE_DIRECTORY, ArchiveLimits, MAX_PART_BYTES, RECEIPT_BYTES, _eligible, _hash_stream, _one_worker, _receipt, _verified_ordinary_rows, verify_bundle,
)
from scripts.spot_image_archive_view import ArchivedImagePart, archive_reader_tool


RETIREMENT_FILENAME = 'retirement.json'


def _require(ok, reason):
    if not ok:
        raise ValueError('image archive retirement: ' + reason)


def _marker(root, part):
    return root / ARCHIVE_DIRECTORY / part.name / RETIREMENT_FILENAME


def _read_marker(path):
    reject_links(path)
    stamp = _stamp(path)
    _require(0 < stamp[2] <= 8192, 'invalid marker length')
    raw = path.read_bytes()
    _require(_stamp(path) == stamp, 'marker changed')
    return parse_json_object(raw.decode('ascii')), stamp, hashlib.sha256(raw).hexdigest()


def _validate_marker(value, part, binding, state):
    _require(set(value) == {'schema', 'state', 'approval', 'binding', 'name', 'archive_stamp', 'receipt_stamp',
                            'archive_sha256', 'receipt_sha256'} and type(value['schema']) is int and value['schema'] == 1
             and value['state'] == state and value['binding'] == binding and value['name'] == part.name
             and isinstance(value['approval'], str) and 0 < len(value['approval'].strip()) <= 256,
             'pending or invalid disposition')
    for key, maximum in (('archive_stamp', MAX_PART_BYTES+1024**2), ('receipt_stamp', RECEIPT_BYTES)):
        stamp = value[key]
        _require(isinstance(stamp, list) and len(stamp) == 5 and all(type(n) is int for n in stamp)
                 and 0 < stamp[2] <= maximum and stamp[1] > 0, 'invalid archive physical pin')
    _require(all(isinstance(value[key], str) and re.fullmatch(r'[a-f0-9]{64}', value[key])
                 for key in ('archive_sha256','receipt_sha256')), 'invalid archive digest pin')


def native_ref(root, part, binding, *, relocated=False):
    marker = _marker(root, part)
    if not os.path.lexists(marker):
        return None
    value, pin, digest = _read_marker(marker)
    _validate_marker(value, part, binding, 'retired')
    _require(not os.path.lexists(root / part.name), 'retired native source unexpectedly present')
    directory = marker.parent
    archive, receipt = directory / 'part.csv.zst', directory / 'receipt.json'
    arc_stamp, receipt_stamp = _stamp(archive), _stamp(receipt)
    _require(0 < arc_stamp[2] <= MAX_PART_BYTES + 1024**2 and 0 < receipt_stamp[2] <= RECEIPT_BYTES,
             'archive physical budget')
    _require(relocated or (list(arc_stamp) == value['archive_stamp'] and list(receipt_stamp) == value['receipt_stamp']),
             'archive physical identity mismatch')
    _require(receipt_stamp[2] <= 8192, 'invalid archive receipt length')
    raw = receipt.read_bytes()
    _require(hashlib.sha256(raw).hexdigest() == value['receipt_sha256'] and
             parse_json_object(raw.decode('ascii')) == _receipt(part, binding, arc_stamp[2], value['archive_sha256']),
             'logical archive receipt mismatch')
    result = ArchivedImagePart(directory, part, binding, arc_stamp, receipt_stamp, value['archive_sha256'],
                               value['receipt_sha256'], (marker, pin, digest))
    result.check()
    return result


def native_refs(root, parts, binding, *, relocated=False):
    if not (root / ARCHIVE_DIRECTORY).exists():
        return {}
    reject_links(root / ARCHIVE_DIRECTORY)
    known = {part.name for part in parts}
    for directory in (root / ARCHIVE_DIRECTORY).iterdir():
        if directory.name not in known and directory.name.startswith('spot_image_fact.part-'):
            reject_links(directory)
            _require(not os.path.lexists(directory / RETIREMENT_FILENAME), 'retirement outside logical catalog')
    refs = {}
    for index, part in enumerate(parts):
        ref = native_ref(root, part, binding, relocated=relocated)
        if ref is not None:
            _require(0 < index < len(parts) - 1, 'legacy or last part cannot be retired')
            refs[part.name] = ref
    return refs


def _publish_marker(path, body, *, expected=None):
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.retirement-', delete=False) as stream:
        temporary = Path(stream.name)
        try:
            raw = _encoded(body)
            _require(stream.write(raw) == len(raw), 'short marker write')
            stream.flush()
            os.fsync(stream.fileno())
        except BaseException:
            stream.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        if expected is None:
            _require(not os.path.lexists(path), 'retirement already initiated')
            temporary.rename(path)
        else:
            _require(_read_marker(path)[0] == expected, 'disposition changed')
            os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def retire_part(root: Path, capture_root: Path, name: str, zstd: Path, *, approval: str,
                limits: ArchiveLimits = ArchiveLimits()):
    """Only call with a confirmed, separately authorized closed-source disposition.

    The application owner lease must be available. A durable pending marker
    precedes handle-bound deletion. Any failure after that point is explicit.
    """
    _require(os.name == 'nt' and isinstance(approval, str) and 0 < len(approval.strip()) <= 256,
             'explicit Windows disposition approval required')
    limits.validate()
    _require(archive_reader_tool() == zstd.absolute(), 'runtime archive reader must be configured before retirement')
    root, capture_root = root.absolute(), capture_root.absolute()
    reject_links(root)
    reject_links(capture_root)
    with _exclusive(root), _one_worker(root / ARCHIVE_DIRECTORY):
        from backend.FacilityData.spot_image_segments import _load
        _, active = _load(root, capture_root)
        _require(active is None, 'pending recovery required before retirement')
        part = _eligible(root, capture_root, name, limits)
        binding = _binding(root, capture_root)
        marker = _marker(root, part)
        _require(not os.path.lexists(marker), 'retirement already initiated')
        receipt = verify_bundle(marker.parent, part, binding, zstd, limits)
        source = root / name
        archive, receipt_path = marker.parent / 'part.csv.zst', marker.parent / 'receipt.json'
        with _guard_directories(marker.parent), _guard_directories(root), _SealedFiles() as leases, \
                _verified_ordinary_rows(root, capture_root, part):
            leases.protect(archive)
            leases.protect(receipt_path)
            owner = MetadataFile(source)
            try:
                owner.open()
                handle = owner.stream
                info = os.fstat(handle.fileno())
                _require((*_identity(info), _change_time(handle, info)) == part.stamp
                         and _default_data_stream_only(source), 'source identity or streams changed')
                _require(_hash_stream(handle, part.stamp[2], limits) == part.sha256, 'source content differs')
                archive_stamp, receipt_stamp = _stamp(archive), _stamp(receipt_path)
                _require(verify_bundle(marker.parent, part, binding, zstd, limits) == receipt, 'archive changed')
                body = dict(schema=1, state='pending', approval=approval.strip(), binding=binding, name=name,
                            archive_stamp=list(archive_stamp), receipt_stamp=list(receipt_stamp),
                            archive_sha256=receipt['archive_sha256'],
                            receipt_sha256=hashlib.sha256(receipt_path.read_bytes()).hexdigest())
                _publish_marker(marker, body)
                _require(_stamp(archive) == archive_stamp and _stamp(receipt_path) == receipt_stamp,
                         'archive changed before disposition')
                owner.delete_on_close()
                owner.close()
                _require(not os.path.lexists(source), 'native disposition unconfirmed')
                _publish_marker(marker, dict(body, state='retired'), expected=body)
            finally:
                if not owner.closed:
                    owner.close()
        return native_ref(root, part, binding)


def recover_retirement(root: Path, capture_root: Path, name: str, zstd: Path, *, approval: str,
                       limits: ArchiveLimits = ArchiveLimits()) -> str:
    """Resolve one interrupted disposition without repeating a source deletion.

    A still-present verified source closes the attempt as aborted. An absent
    source can be accepted only with its existing approved pending record and
    the same intact, independently restored archive.
    """
    limits.validate()
    _require(os.name == 'nt' and isinstance(approval, str) and approval.strip(), 'explicit recovery approval required')
    root, capture_root = root.absolute(), capture_root.absolute()
    reject_links(root)
    reject_links(capture_root)
    with _exclusive(root), _one_worker(root / ARCHIVE_DIRECTORY):
        parts, active, binding = _catalog_parts(root, capture_root)
        _require(active is None, 'active capture recovery must precede archive recovery')
        part = next((part for part in parts[1:-1] if part.name == name), None)
        _require(part is not None, 'invalid interrupted part')
        marker = _marker(root, part)
        body, marker_stamp, _ = _read_marker(marker)
        _validate_marker(body, part, binding, 'pending')
        _require(body['approval'] == approval.strip(), 'pending approval mismatch')
        expected = {item.name for item in parts}
        for other in parts:
            if other is part:
                continue
            ref = native_ref(root, other, binding)
            if ref is None:
                other.check(root)
            else:
                expected.remove(other.name)
        source = root / name
        present = os.path.lexists(source)
        _require(_names(root) == (expected if present else expected - {name}), 'unexpected native file set')
        archive, receipt_path = marker.parent / 'part.csv.zst', marker.parent / 'receipt.json'
        with _guard_directories(marker.parent), _SealedFiles() as leases:
            leases.protect(archive)
            leases.protect(receipt_path)
            receipt = verify_bundle(marker.parent, part, binding, zstd, limits)
            _require(list(_stamp(archive)) == body.get('archive_stamp') and list(_stamp(receipt_path)) == body.get('receipt_stamp')
                     and receipt['archive_sha256'] == body.get('archive_sha256')
                     and hashlib.sha256(receipt_path.read_bytes()).hexdigest() == body.get('receipt_sha256')
                     and _stamp(marker) == marker_stamp, 'pending archive evidence changed')
            if present:
                leases.protect(source)
                part.check(root)
                _require(_digest(source, part.stamp[2]) == part.sha256, 'pending source differs')
                part.check(root)
                marker.rename(marker.with_name(f'retirement-aborted-{uuid4().hex}.json'))
                return 'SOURCE_PRESERVED'
            _require(archive_reader_tool() == zstd.absolute(), 'archive reader must be configured')
            _publish_marker(marker, dict(body, state='retired'), expected=body)
            native_ref(root, part, binding)
            return 'ARCHIVE_CONFIRMED'
