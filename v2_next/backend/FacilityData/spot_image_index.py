"""Rebuildable, positive-only lookup of exact records in sealed image ledgers.

The source catalog remains authoritative. An index miss, invalid bundle, wrong
offset or changed identity cannot establish that a capture is absent.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import ExitStack, contextmanager
import csv
from dataclasses import asdict
import hashlib
import io
import os
from pathlib import Path
import re
import sqlite3

from .spot_image_fact import SPOT_IMAGE_FACT_COLUMNS, SPOT_IMAGE_FACT_ROW_BYTE_LIMIT
from .persistence_payload import csv_parser_field_limit
from .spot_image_segments import ImagePart, _encoded, _stamp
from scripts.persistence_audit_inputs import parse_json_object, reject_links


INDEX_DIRECTORY = 'spot_image_index'
MAX_INDEX_BYTES = 1024**3
MARKER_LIMIT = 8192
INDEX_CACHE_LIMIT = 4
SQLITE_CACHE_KIB = 1024


def _check(ok, reason):
    if not ok:
        raise ValueError('image index: ' + reason)


def generation(part: ImagePart, binding: str) -> str:
    # Catalog revisions can append a successor. A sealed part's complete
    # logical identity and destination binding must still be unchanged.
    return hashlib.sha256(_encoded({'binding': binding, 'part': asdict(part)})).hexdigest()


def _read_json(path: Path):
    reject_links(path)
    stamp = _stamp(path)
    _check(0 < stamp[2] <= MARKER_LIMIT, 'marker size')
    with path.open('rb') as stream:
        raw = stream.read(MARKER_LIMIT+1)
    _check(len(raw) == stamp[2] and _stamp(path) == stamp, 'marker changed')
    return parse_json_object(raw.decode('ascii')), stamp, hashlib.sha256(raw).hexdigest()


def _file_hash(path: Path, stamp: tuple[int, ...]) -> str:
    digest = hashlib.sha256()
    remaining = stamp[2]
    with path.open('rb') as stream:
        while remaining:
            chunk = stream.read(min(remaining, 64*1024))
            _check(chunk, 'short index read')
            digest.update(chunk)
            remaining -= len(chunk)
        _check(not stream.read(1), 'index grew')
    _check(_stamp(path) == stamp, 'index changed')
    return digest.hexdigest()


def _read_record(path: Path, ordinal, offset, length, key, part: ImagePart):
    _check(type(ordinal) is int and 1 <= ordinal <= part.rows and type(offset) is int and offset > 0
           and type(length) is int and 0 < length <= SPOT_IMAGE_FACT_ROW_BYTE_LIMIT
           and offset + length <= part.stamp[2], 'invalid row extent')
    with path.open('rb') as stream:
        stream.seek(offset-1)
        _check(stream.read(1) in (b'\r', b'\n'), 'record starts inside physical line')
        raw = stream.read(length)
    _check(len(raw) == length and raw.endswith((b'\n', b'\r')), 'short or incomplete record')
    with io.StringIO(raw.decode('utf-8'), newline='') as content, csv_parser_field_limit(SPOT_IMAGE_FACT_ROW_BYTE_LIMIT):
        rows = csv.reader(content, strict=True)
        row = next(rows, None)
        _check(row is not None and len(row) == len(SPOT_IMAGE_FACT_COLUMNS) and row[0] == key
               and next(rows, None) is None, 'record differs from lookup')
    return row


class _PinnedIndex:
    """One immutable database validated against its separately published receipt."""
    def __init__(self, pointer: Path, part: ImagePart, binding: str):
        self.pointer = pointer
        self.connection = None
        try:
            expected = generation(part, binding)
            current, self.pointer_stamp, _ = _read_json(pointer)
            _check(set(current) == {'schema', 'generation', 'bundle', 'receipt_sha256'}
                   and type(current['schema']) is int and current['schema'] == 1
                   and current['generation'] == expected and isinstance(current['bundle'], str)
                   and re.fullmatch(r'bundle-[0-9a-f]{32}', current['bundle']), 'index pointer generation')
            bundle = pointer.parent / current['bundle']
            reject_links(bundle)
            self.receipt = bundle / 'receipt.json'
            self.database = bundle / 'index.sqlite'
            receipt, self.receipt_stamp, receipt_sha = _read_json(self.receipt)
            self.database_stamp = _stamp(self.database)
            _check(0 < self.database_stamp[2] <= MAX_INDEX_BYTES, 'database size')
            _check(receipt_sha == current['receipt_sha256'] and set(receipt) == {
                'schema','generation','binding','part','source_catalog_sha256','rows','database_bytes','database_sha256'}
                and type(receipt['schema']) is int and receipt['schema'] == 1
                and receipt['generation'] == expected and receipt['binding'] == binding and receipt['part'] == part.name
                and receipt['rows'] == part.rows and receipt['database_bytes'] == self.database_stamp[2]
                and isinstance(receipt['source_catalog_sha256'],str)
                and re.fullmatch(r'[0-9a-f]{64}', receipt['source_catalog_sha256'])
                and _file_hash(self.database, self.database_stamp) == receipt['database_sha256'], 'database receipt mismatch')
            self.check()
            self.connection = sqlite3.connect(self.database.resolve().as_uri()+'?mode=ro&immutable=1', uri=True)
            self.connection.execute('PRAGMA query_only=ON')
            self.connection.execute(f'PRAGMA cache_size=-{SQLITE_CACHE_KIB}')
            _check(self.connection.execute('PRAGMA user_version').fetchone() == (1,)
                   and self.connection.execute('SELECT generation,rows FROM identity').fetchall() == [(expected,part.rows)],
                   'database generation mismatch')
            self.check()
        except BaseException:
            self.close()
            raise

    def check(self):
        _check(_stamp(self.pointer) == self.pointer_stamp and _stamp(self.receipt) == self.receipt_stamp
               and _stamp(self.database) == self.database_stamp, 'index reference changed')

    def lookup(self, key):
        self.check()
        result = self.connection.execute('SELECT ordinal,offset,length FROM captures WHERE capture_id=?',(key,)).fetchone()
        self.check()
        return result

    def close(self):
        if self.connection is not None:
            self.connection.close()
            self.connection = None


class ImageIndexLookup:
    """Bounded LRU of pinned immutable SQLite readers for one serialized consumer."""
    def __init__(self, root: Path, binding: str):
        self.root, self.binding = root, binding
        self._readers: OrderedDict[str, _PinnedIndex] = OrderedDict()

    def lookup(self, part: ImagePart, path: Path, key: str) -> list[str] | None:
        native = path == self.root / part.name
        if native:
            part.check(self.root)
        pointer = self.root / INDEX_DIRECTORY / part.name / 'current.json'
        expected = generation(part, self.binding)
        try:
            reader = self._readers.get(expected)
            if reader is None:
                if not pointer.exists():
                    return None
                reader = _PinnedIndex(pointer, part, self.binding)
                self._readers[expected] = reader
                if len(self._readers) > INDEX_CACHE_LIMIT:
                    self._readers.popitem(last=False)[1].close()
            self._readers.move_to_end(expected)
            hit = reader.lookup(key)
            if hit is None:
                return None
            row = _read_record(path, *hit, key, part)
            reader.check()
        except (OSError, ValueError, RuntimeError, sqlite3.Error, csv.Error, UnicodeError, KeyError, TypeError):
            reader = self._readers.pop(expected, None)
            if reader is not None:
                reader.close()
            # The caller still scans the exact candidate and verifies its source.
            return None
        if native:
            part.check(self.root)
        return row

    def close(self):
        for reader in self._readers.values():
            reader.close()
        self._readers.clear()


class MaterializedImageCache:
    """At most one verified decompressed part, held only for the live read owner."""
    def __init__(self):
        self._stack = ExitStack()
        self._ref = None
        self._path = None
        self._stamp = None

    @contextmanager
    def use(self, ref):
        ref.check()
        reusable = False
        if self._ref == ref and self._path is not None:
            try:
                reusable = _stamp(self._path) == self._stamp
            except (OSError, RuntimeError):
                pass
        if not reusable:
            self.close()
            path = self._stack.enter_context(ref.materialized())
            self._stamp = _stamp(path)
            self._ref, self._path = ref, path
        yield self._path
        ref.check()
        _check(_stamp(self._path) == self._stamp, 'materialized source changed')

    def close(self):
        self._stack.close()
        self._ref = self._path = self._stamp = None
