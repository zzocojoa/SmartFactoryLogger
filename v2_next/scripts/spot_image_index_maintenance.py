"""Build optional, rebuildable lookup indexes for verified sealed image ledgers."""
from __future__ import annotations

import argparse
from contextlib import closing, nullcontext
from dataclasses import dataclass
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import sqlite3
import tempfile
import time
import uuid

from backend.FacilityData.spot_image_fact import (
    SPOT_IMAGE_FACT_COLUMNS, SPOT_IMAGE_FACT_FILENAME, _bounded_fact_rows, _is_managed_capture_stem,
)
from backend.FacilityData.spot_image_index import (
    INDEX_DIRECTORY, MAX_INDEX_BYTES, _PinnedIndex, _check, _file_hash, _read_json, generation,
)
from backend.FacilityData.spot_image_segments import (
    _CATALOG, _MAX_CATALOG_BYTES, _archive_refs, _binding, _catalog_parts, _encoded, _load, _stamp,
)
from scripts.persistence_audit_inputs import reject_links
from scripts.spot_image_archive import _one_worker, _priority, _require_live_owner


@dataclass(frozen=True)
class IndexLimits:
    bytes_per_second: int = 4 * 1024**2
    reserve_bytes: int = 10 * 1000**3
    max_index_bytes: int = MAX_INDEX_BYTES
    allow_live: bool = False

    def validate(self):
        _check(type(self.bytes_per_second) is int and 0 < self.bytes_per_second <= 16 * 1024**2
               and type(self.reserve_bytes) is int and self.reserve_bytes >= 0
               and type(self.max_index_bytes) is int and 4096 <= self.max_index_bytes <= MAX_INDEX_BYTES
               and type(self.allow_live) is bool,
               'invalid build limits')


class _OffsetLines:
    """Preserve original UTF-8 byte positions, including quoted CR/LF and BOM."""
    def __init__(self, binary, limits):
        self.digest = hashlib.sha256()
        prefix = binary.read(3)
        self.offset = 0
        if prefix == b'\xef\xbb\xbf':
            self.digest.update(prefix)
            self.offset = 3
        else:
            binary.seek(0)
        self.stream = io.TextIOWrapper(binary, encoding='utf-8', newline='')
        self.limits = limits
        self.started = time.monotonic()
        self.paced = self.offset
        self.last = b''

    def readline(self, count):
        line = self.stream.readline(count)
        if line:
            raw = line.encode('utf-8')
            self.digest.update(raw)
            self.offset += len(raw)
            self.last = raw[-1:]
        if not line or self.offset - self.paced >= 64 * 1024:
            time.sleep(max(0, self.started + self.offset / self.limits.bytes_per_second - time.monotonic()))
            self.paced = self.offset
        return line


def _snapshot(root, capture_root, limits):
    catalog = root / _CATALOG
    stamp = _stamp(catalog)
    _check(0 < stamp[2] <= _MAX_CATALOG_BYTES, 'catalog size')
    sha = _file_hash(catalog, stamp)
    _, active, _ = _catalog_parts(root, capture_root, expected_sha256=sha)
    if active is not None:
        _require_live_owner(root)
        _check(limits.allow_live, 'live capture index build disabled')
    parts, active = _load(root, capture_root, expected_sha256=sha)
    return parts, [p for p in parts[:-1] if p.name != active and p.rows], sha


def _existing(pointer, part, binding):
    try:
        with closing(_PinnedIndex(pointer, part, binding)):
            return True
    except (OSError, ValueError, RuntimeError, sqlite3.Error, KeyError, TypeError):
        return False


def _bundle_signature(pointer):
    # A changed/missing database or receipt must be reconsidered even when
    # the current pointer itself has not changed.
    try:
        current, stamp, _ = _read_json(pointer)
        bundle = current.get('bundle')
        if not isinstance(bundle, str) or not re.fullmatch(r'bundle-[0-9a-f]{32}',bundle):
            return None
        parent = pointer.parent / bundle
        reject_links(parent)
        return stamp, _stamp(parent/'receipt.json'), _stamp(parent/'index.sqlite')
    except (OSError, ValueError, RuntimeError, KeyError, TypeError):
        return None


def _write_synced(path, data):
    with path.open('xb') as stream:
        _check(stream.write(data) == len(data), 'short publication write')
        stream.flush()
        os.fsync(stream.fileno())


def _populate(database, path, part, identity, limits, check_owner=lambda:None):
    stamp = _stamp(path)
    count = 0
    low = high = ''
    with closing(sqlite3.connect(database)) as db:
        db.execute('PRAGMA page_size=4096')
        db.execute('PRAGMA cache_size=-2048')
        db.execute('PRAGMA temp_store=FILE')
        db.execute('PRAGMA journal_mode=DELETE')
        db.execute('PRAGMA synchronous=FULL')
        db.execute(f'PRAGMA max_page_count={limits.max_index_bytes//4096}')
        db.execute('PRAGMA user_version=1')
        db.execute('CREATE TABLE captures(capture_id TEXT PRIMARY KEY,ordinal INTEGER NOT NULL,'
                   'offset INTEGER NOT NULL,length INTEGER NOT NULL) WITHOUT ROWID')
        db.execute('CREATE TABLE identity(generation TEXT NOT NULL,rows INTEGER NOT NULL)')
        with path.open('rb') as binary:
            lines = _OffsetLines(binary, limits)
            with closing(_bounded_fact_rows(lines)) as rows:
                _check(next(rows, None) == SPOT_IMAGE_FACT_COLUMNS, 'source header')
                start = lines.offset
                batch = []
                next_owner_check = time.monotonic()+1
                for row in rows:
                    _check(len(row) == len(SPOT_IMAGE_FACT_COLUMNS) and _is_managed_capture_stem(row[0]), 'source row')
                    key = row[0]
                    count += 1
                    low = min(low, key) if low else key
                    high = max(high, key)
                    batch.append((key, count, start, lines.offset-start))
                    start = lines.offset
                    if len(batch) >= 512:
                        db.executemany('INSERT INTO captures VALUES (?,?,?,?)', batch)
                        batch.clear()
                        _check(shutil.disk_usage(database.parent).free >= limits.reserve_bytes, 'disk reserve')
                        if time.monotonic() >= next_owner_check:
                            check_owner()
                            next_owner_check = time.monotonic()+1
                db.executemany('INSERT INTO captures VALUES (?,?,?,?)', batch)
            _check(lines.offset == part.stamp[2] and lines.last == b'\n'
                   and lines.digest.hexdigest() == part.sha256, 'source content mismatch')
        _check((count, low, high) == (part.rows, part.smallest, part.largest)
               and _stamp(path) == stamp, 'source inventory changed')
        db.execute('INSERT INTO identity VALUES (?,?)', (identity,count))
        db.commit()
        _check(db.execute('PRAGMA quick_check').fetchall() == [('ok',)], 'database integrity')
    with database.open('r+b') as stream:
        os.fsync(stream.fileno())


def build_index_part(root: Path, capture_root: Path, name: str,
                     limits: IndexLimits = IndexLimits(), *, rebuild=False):
    limits.validate()
    root, capture_root = root.absolute(), capture_root.absolute()
    reject_links(root)
    reject_links(capture_root)
    index_root = root / INDEX_DIRECTORY
    index_root.mkdir(exist_ok=True)
    reject_links(index_root)
    with _one_worker(index_root):
        parts, eligible, catalog_sha = _snapshot(root, capture_root, limits)
        part = next((p for p in eligible if p.name == name), None)
        _check(part is not None, 'active, last, empty or unknown part')
        binding = _binding(root, capture_root)
        parent = index_root / part.name
        parent.mkdir(exist_ok=True)
        reject_links(parent)
        pointer = parent / 'current.json'
        if not rebuild and _existing(pointer, part, binding):
            return {'part':part.name, 'status':'VERIFIED_EXISTING'}
        # At most one database and journal within this build's explicit budget.
        _check(shutil.disk_usage(parent).free >= limits.reserve_bytes + 2*limits.max_index_bytes,
               'insufficient disk reserve')
        ref = _archive_refs(root, parts, binding).get(part.name)
        bundle_name = 'bundle-' + uuid.uuid4().hex
        ident = generation(part, binding)
        def check_owner():
            if not limits.allow_live:
                _, active, _ = _catalog_parts(root,capture_root)
                _check(active is None, 'capture started during index build')
        with tempfile.TemporaryDirectory(prefix='.staged-', dir=parent) as work:
            stage = Path(work) / bundle_name
            stage.mkdir()
            db_path = stage / 'index.sqlite'
            with ref.materialized() if ref is not None else nullcontext(root / part.name) as path:
                if ref is None:
                    part.check(root)
                _populate(db_path, path, part, ident, limits, check_owner)
            if ref is not None:
                ref.check()
            else:
                part.check(root)
            db_stamp = _stamp(db_path)
            receipt = {'schema':1,'generation':ident,'binding':binding,'part':part.name,
                       'source_catalog_sha256':catalog_sha,'rows':part.rows,'database_bytes':db_stamp[2],
                       'database_sha256':_file_hash(db_path, db_stamp)}
            receipt_bytes = _encoded(receipt)
            _write_synced(stage / 'receipt.json', receipt_bytes)
            # Re-read the authoritative catalog before publishing. A successor
            # may be appended, but the selected sealed identity must be unchanged.
            _, current_parts, _ = _snapshot(root, capture_root, limits)
            _check(part in current_parts, 'source generation changed before publication')
            stage.rename(parent / bundle_name)
            marker = {'schema':1,'generation':ident,'bundle':bundle_name,
                      'receipt_sha256':hashlib.sha256(receipt_bytes).hexdigest()}
            temporary = Path(work) / 'current.json'
            _write_synced(temporary, _encoded(marker))
            os.replace(temporary, pointer)
        return {'part':part.name,'status':'BUILT','receipt':receipt}


def maintain_once(root, capture_root, limits, observed, recent=8):
    _, parts, _ = _snapshot(root, capture_root, limits)
    if recent is not None:
        # The initial legacy base may be several GiB. Default maintenance
        # considers only the bounded dated parts; full-history indexing is opt-in.
        parts = [p for p in parts if p.name != SPOT_IMAGE_FACT_FILENAME and p.storage_day is not None][-recent:]
    for part in reversed(parts):
        pointer = root / INDEX_DIRECTORY / part.name / 'current.json'
        stamp = _bundle_signature(pointer)
        if observed.get(part.name) == (part.stamp, stamp) and stamp is not None:
            continue
        result = build_index_part(root, capture_root, part.name, limits)
        observed[part.name] = (part.stamp, _bundle_signature(pointer))
        return result
    return {'status':'NO_ELIGIBLE_CHANGE'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, required=True)
    parser.add_argument('--capture-root', type=Path, required=True)
    parser.add_argument('--part')
    parser.add_argument('--all', action='store_true',help='Select across the full sealed history, one part per scan')
    parser.add_argument('--recent', type=int, default=8)
    parser.add_argument('--rebuild', action='store_true')
    parser.add_argument('--bytes-per-second', type=int, default=4*1024**2)
    parser.add_argument('--allow-live', action='store_true',
                        help='Explicit controlled comparison with an active capture owner')
    parser.add_argument('--watch-seconds', type=float, default=0)
    parser.add_argument('--stop-file', type=Path)
    args = parser.parse_args()
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.windll.kernel32
        kernel.GetCurrentProcess.restype = ctypes.c_void_p
        _check(kernel.SetPriorityClass(ctypes.c_void_p(kernel.GetCurrentProcess()), _priority()), 'worker priority')
    limits = IndexLimits(bytes_per_second=args.bytes_per_second,allow_live=args.allow_live)
    limits.validate()
    root, capture_root = args.root.absolute(), args.capture_root.absolute()
    if args.part:
        _check(not args.watch_seconds and args.stop_file is None and not args.all, 'explicit part cannot watch')
        print(json.dumps(build_index_part(root,capture_root,args.part,limits,rebuild=args.rebuild)))
        return
    _check(not args.rebuild and args.recent > 0, 'invalid automatic selection')
    _check(math.isfinite(args.watch_seconds) and (args.watch_seconds == 0 or args.watch_seconds >= 60),
           'watch interval must be at least 60 seconds')
    _check(not args.watch_seconds or args.stop_file is not None and args.stop_file.is_absolute(),
           'watch mode requires an absolute stop file')
    observed = {}
    while not args.stop_file or not args.stop_file.exists():
        try:
            result = maintain_once(root,capture_root,limits,observed,None if args.all else args.recent)
        except (OSError, ValueError, RuntimeError, sqlite3.Error) as error:
            if not args.watch_seconds:
                raise
            result = {'status':'RETRY_LATER','reason':str(error)}
        print(json.dumps(result),flush=True)
        if not args.watch_seconds:
            break
        deadline = time.monotonic() + args.watch_seconds
        while not args.stop_file.exists() and time.monotonic() < deadline:
            time.sleep(min(1,max(0,deadline-time.monotonic())))


if __name__ == '__main__':
    main()
