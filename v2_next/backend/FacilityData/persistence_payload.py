"""Preflight immutable JSON payloads before allocating serialization copies."""
from __future__ import annotations

import csv
import json
import re
import threading
from contextlib import contextmanager
from itertools import chain
from typing import Any, Iterable, Iterator

from backend.FacilityData.payload_native import native as _native_payload


_csv_parser_lock = threading.RLock()


@contextmanager
def csv_parser_field_limit(limit: int) -> Iterator[None]:
    """Temporarily align a CSV consumer with its admitted payload limit.

    csv exposes a process-wide field limit, not a reader option. Cooperating
    consumers serialize this override and restore it even when parsing fails.
    This limits one field's characters; callers still bound total row bytes.
    """
    with _csv_parser_lock:
        previous = csv.field_size_limit(limit)
        try:
            yield
        finally:
            csv.field_size_limit(previous)


class PayloadBudgetExceeded(ValueError):
    pass


class NativeCsvSizingError(RuntimeError):
    """CSV sizing failed before the writer received a record."""


_STRING_SCAN_CHARACTERS = 64 * 1024
_UNICODE_RUN_PATTERNS = tuple(re.compile(pattern) for pattern in (
    r'[\u0080-\u00ff]+', r'[\u0100-\u07ff]+', r'[\u0800-\ud7ff\ue000-\uffff]+',
    r'[\ud800-\udfff]+', r'[\U00010000-\U0010ffff]+',
))
_WIDE_TEXT = re.compile(r'[\u0100-\U0010ffff]')
_NONBMP_TEXT = re.compile(r'[\U00010000-\U0010ffff]')


def _unicode_string_profile(value: str) -> tuple[int, int, bool, int]:
    """Count disjoint Unicode runs without copying source text or encoding it.

    Each native search has a bounded range. Only match offsets are consumed;
    match/group substrings and a growing aggregate buffer are never created.
    Surrogate byte counts are virtual: the caller keeps its rejection order.
    """
    counts = [0, 0, 0, 0, 0]
    del_count = 0
    ascii_only = value.isascii()
    for start in range(0, len(value), _STRING_SCAN_CHARACTERS):
        end = min(len(value), start + _STRING_SCAN_CHARACTERS)
        del_count += value.count('\x7f', start, end)
        if not ascii_only:
            for index, pattern in enumerate(_UNICODE_RUN_PATTERNS):
                counts[index] += sum(match.end() - match.start() for match in pattern.finditer(value, start, end))
    latin1, two_byte, bmp, surrogate, nonbmp = counts
    return (len(value) + latin1 + two_byte + 2 * (bmp + surrogate) + 3 * nonbmp,
            4 if nonbmp else 2 if two_byte + bmp + surrogate else 1,
            bool(surrogate), 5 * (del_count + latin1 + two_byte + bmp + surrogate) + 11 * nonbmp)


def _string_storage_width(value: str) -> int:
    """Find text width with bounded native ranges and no source slices."""
    if value.isascii():
        return 1
    width = 1
    for start in range(0, len(value), _STRING_SCAN_CHARACTERS):
        end = min(len(value), start + _STRING_SCAN_CHARACTERS)
        if _NONBMP_TEXT.search(value, start, end):
            return 4
        if width == 1 and _WIDE_TEXT.search(value, start, end):
            width = 2
    return width


def _json_string_escape_extra(value: str) -> int:
    extra = 2  # Quotes. Range scans do not allocate temporary source slices.
    for start in range(0, len(value), _STRING_SCAN_CHARACTERS):
        end = min(len(value), start + _STRING_SCAN_CHARACTERS)
        extra += value.count('"', start, end) + value.count('\\', start, end)
        extra += 5 * sum(value.count(chr(code), start, end) for code in range(32))
        extra -= 4 * sum(value.count(char, start, end) for char in '\b\f\n\r\t')
    return extra


def csv_record_sizes(values: Iterable[str]) -> tuple[int, int, int]:
    """Preflight the fixed excel dialect without allocating a rendered record."""
    if _native_payload is not None:
        kind = type(values)
        if kind is tuple or kind is list:
            try:
                native_sizes = _native_payload.csv_record_sizes_if_exact(values)
            except RuntimeError as error:
                raise NativeCsvSizingError("csv_native_runtime_error") from error
            except BaseException as error:
                error_type = type(error)
                if (error_type.__module__, error_type.__name__) != ("pyo3_runtime", "PanicException"):
                    raise
                raise NativeCsvSizingError("csv_native_panic") from error
            if native_sizes is not None:
                return native_sizes
    characters = encoded = 2  # CRLF
    width = 1
    for index, value in enumerate(values):
        characters += int(index > 0)
        encoded += int(index > 0)
        extra = 0
        needs_quotes = False
        for start in range(0, len(value), _STRING_SCAN_CHARACTERS):
            end = min(len(value), start + _STRING_SCAN_CHARACTERS)
            quotes = value.count('"', start, end)
            extra += quotes
            if not needs_quotes:
                needs_quotes = bool(quotes) or any(value.find(char, start, end) >= 0 for char in ',\r\n')
        extra += 2 if needs_quotes else 0
        characters += len(value) + extra
        if value.isascii():
            encoded += len(value) + extra
        else:
            string_bytes, string_width, invalid_surrogate, _ = _unicode_string_profile(value)
            if invalid_surrogate:
                raise ValueError("Unpaired surrogate in fact CSV output")
            width = max(width, string_width)
            encoded += extra + string_bytes
    return characters, encoded, width


def encode_json_payload(value: Any, *, sort_keys: bool = False, compact: bool = False,
                        newline: bool = False) -> bytes:
    """Encode a preflighted snapshot without a growing aggregate text buffer.

    The caller reserves the larger of two text copies and text plus UTF-8
    output. Joining iterencode chunks releases them before UTF-8 allocation.
    Container/scalar overhead remains separate from the payload budget.
    """
    encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False, sort_keys=sort_keys,
                               separators=(",", ":") if compact else (", ", ": "))
    return "".join(chain(encoder.iterencode(value), ("\n",) if newline else ())).encode("utf-8")


_IMAGE_JSON_CHUNK_CHARACTERS = 4 * 1024


def image_snapshot_encoding_workspace(payload_bytes: int, characters: int, width: int) -> int:
    """Reserve the old workspace plus bounded fragments and the final byte join.

    Byte chunks and the joined immutable output may coexist. While producing a
    chunk, two source slices, two escaped strings and one UTF-8 fragment cover
    assignment/encoding overlap. Converted scalar-key text is bounded by the
    aggregate preflight text. Container and object headers remain separate.
    The spaced preflight bounds the compact output and every fragment.
    """
    if payload_bytes < 0 or characters < 0 or width < 1:
        raise ValueError("Invalid image JSON workspace dimensions")
    text_bytes = characters * width
    chunk_characters = min(characters, _IMAGE_JSON_CHUNK_CHARACTERS)
    source_slice = min(text_bytes, chunk_characters * width)
    escaped_text = min(text_bytes, (6 * chunk_characters + 2) * width)
    encoded_fragment = min(payload_bytes, 6 * chunk_characters + 2)
    return max(2 * text_bytes, text_bytes + payload_bytes, 2 * payload_bytes,
               payload_bytes + text_bytes + 2 * source_slice + 2 * escaped_text + encoded_fragment)


def _image_json_string_chunks(value: str, *, chunk_characters: int = _IMAGE_JSON_CHUNK_CHARACTERS) -> Iterator[bytes]:
    # Fact hashes use a smaller window inside the existing CSV reservation.
    # Existing image callers keep the same default and encoded bytes.
    if not 1 <= chunk_characters <= _IMAGE_JSON_CHUNK_CHARACTERS:
        raise ValueError('Invalid bounded JSON string window')
    yield b'"'
    for start in range(0, len(value), chunk_characters):
        source = value[start:start + chunk_characters]
        escaped = json.encoder.encode_basestring(source)
        yield escaped[1:-1].encode('utf-8')
    yield b'"'


def _image_json_container_items(value: dict | list | tuple) -> Iterator[tuple[bool, Any]]:
    if isinstance(value, dict):
        for index, (key, item) in enumerate(sorted(value.items())):
            if index:
                yield False, b','
            if not isinstance(key, str):
                if key is not None and not isinstance(key, (bool, int, float)):
                    raise TypeError("Unsupported JSON object key")
                key = json.dumps(key, allow_nan=False)
            yield True, key
            yield False, b':'
            yield True, item
        yield False, b'}'
    else:
        for index, item in enumerate(value):
            if index:
                yield False, b','
            yield True, item
        yield False, b']'


def iter_canonical_json_payload(
    value: Any, *, chunk_characters: int = _IMAGE_JSON_CHUNK_CHARACTERS,
) -> Iterator[bytes]:
    """Stream the existing compact/sorted JSON without an aggregate body.

    Strings are escaped and UTF-8 encoded in bounded pieces, including keys.
    Traversal uses explicit depth frames; it never builds an aggregate text
    string or drops fields. Callers own the corresponding encoding workspace.
    Decoded immutable queue events have string keys; raw image inputs retain
    the existing canonical encoder's scalar-key and mixed-key error behavior.
    """
    frames: list[tuple[Iterator[tuple[bool, Any]], int | None]] = [(iter(((True, value),)), None)]
    parents: set[int] = set()
    while frames:
        try:
            is_value, item = next(frames[-1][0])
        except StopIteration:
            _, identity = frames.pop()
            if identity is not None:
                parents.remove(identity)
            continue
        if not is_value:
            yield item
        elif isinstance(item, str):
            yield from _image_json_string_chunks(item, chunk_characters=chunk_characters)
        elif isinstance(item, (dict, list, tuple)):
            identity = id(item)
            if identity in parents:
                raise ValueError("Circular JSON payload")
            parents.add(identity)
            yield b'{' if isinstance(item, dict) else b'['
            frames.append((_image_json_container_items(item), identity))
        elif item is None or isinstance(item, (bool, int, float)):
            yield json.dumps(item, allow_nan=False).encode('utf-8')
        else:
            raise TypeError("Unsupported JSON value")


def encode_image_snapshot_payload(value: Any) -> bytes:
    """Join the existing image JSON stream inside its reserved workspace."""
    return b''.join(iter_canonical_json_payload(value))


def decoded_string_bytes(value: Any, seen: set[int] | None = None) -> int:
    """Count JSON string contents, sharing repeated references once.

    Container/scalar object overhead is outside the payload budget. Passing a
    set also records the string identities retained by a decoded payload.
    """
    seen = set() if seen is None else seen
    if isinstance(value, str):
        identity = id(value)
        if identity in seen:
            return 0
        seen.add(identity)
        if _native_payload is not None and type(value) is str:
            return len(value) * _native_payload.string_storage_width(value)
        return len(value) * _string_storage_width(value)
    if isinstance(value, dict):
        return sum(decoded_string_bytes(key, seen) + decoded_string_bytes(item, seen)
                   for key, item in value.items())
    if isinstance(value, list):
        return sum(decoded_string_bytes(item, seen) for item in value)
    return 0


def detach_json_source(value: Any, limit: int, parents: set[int] | None = None) -> tuple[Any, int]:
    """Seal containers and count minimum JSON characters without scanning strings.

    This is a source-reference lease, not UTF-8 sizing or serialization. Every
    admitted byte/text workspace needs at least twice this character count.
    Actual width, escapes and byte reservations are still checked by preflight.
    Immutable leaves are shared. Container/header costs remain separate.
    """
    if limit < 0:
        raise PayloadBudgetExceeded
    result: Any
    if isinstance(value, str):
        result, characters = value, len(value) + 2
    elif value is None or isinstance(value, (bool, int, float)):
        result, characters = value, len(json.dumps(value, allow_nan=False))
    elif isinstance(value, (dict, list, tuple)):
        parents = set() if parents is None else parents
        identity = id(value)
        if identity in parents:
            raise ValueError("Circular JSON payload")
        parents.add(identity)
        characters = 2
        try:
            if isinstance(value, dict):
                result = {}
                for index, (key, item) in enumerate(value.items()):
                    if not (key is None or isinstance(key, (str, bool, int, float))):
                        raise TypeError("Unsupported JSON object key")
                    key_text = key if isinstance(key, str) else json.dumps(key, allow_nan=False)
                    characters += len(key_text) + 4 + (2 if index else 0)
                    frozen, count = detach_json_source(item, limit, parents)
                    result[key] = frozen
                    characters += count
                    if 2 * characters > limit:
                        raise PayloadBudgetExceeded
            else:
                result = []
                for index, item in enumerate(value):
                    frozen, count = detach_json_source(item, limit, parents)
                    result.append(frozen)
                    characters += count + (2 if index else 0)
                    if 2 * characters > limit:
                        raise PayloadBudgetExceeded
        finally:
            parents.remove(identity)
    else:
        raise TypeError("Unsupported JSON value")
    if 2 * characters > limit:
        raise PayloadBudgetExceeded
    return result, characters


def prepare_json_payload(
    value: Any, limit: int, parents: set[int] | None = None, *,
    indent: int | None = None, allow_nan: bool = False, ensure_ascii: bool = False, _depth: int = 0,
    text_copies: int = 1,
) -> tuple[Any, int, int, int]:
    """Detach containers and size UTF-8 bytes plus Python text character storage.

    Immutable source strings are shared, not copied. Container/object overhead
    is separate from the serialized-payload budget. Match json.dumps defaults
    with ensure_ascii=False unless requested. Optional nonnegative indentation includes every
    nested line's padding without rendering the aggregate JSON string. A caller
    may include multiple simultaneous text copies, such as JSON decoding.
    """
    if limit < 0:
        raise PayloadBudgetExceeded
    if indent is not None and (not isinstance(indent, int) or indent < 0):
        raise ValueError("JSON preflight indent must be a nonnegative integer")
    if not isinstance(text_copies, int) or text_copies < 1:
        raise ValueError("JSON preflight text copies must be a positive integer")
    result: Any
    char_width = 1
    if isinstance(value, str):
        # Even unescaped ASCII needs UTF-8 bytes and the requested text copies,
        # each including two quotes. Reject this lower bound before scanning a
        # large string for Unicode widths or escape characters.
        if (text_copies + 1) * (len(value) + 2) > limit:
            raise PayloadBudgetExceeded
        native = _native_payload if type(value) is str else None
        profile = native.unicode_string_profile if native is not None else _unicode_string_profile
        size = len(value)
        if ensure_ascii:
            # JSON escapes a BMP character as six ASCII bytes and a non-BMP
            # character as a pair of six-byte surrogate escapes. Existing
            # surrogate code points are escaped, matching json.dumps.
            size += profile(value)[3]
        elif not value.isascii():
            # Only search a width threshold when it could already refuse the
            # source. Keep early wide-text rejection without charging every
            # fitting input for another full set of Unicode counts.
            for threshold, pattern in ((2, _WIDE_TEXT), (4, _NONBMP_TEXT)):
                if (len(value) + 2) * (1 + text_copies * threshold) > limit:
                    for start in range(0, len(value), _STRING_SCAN_CHARACTERS):
                        end = min(len(value), start + _STRING_SCAN_CHARACTERS)
                        if pattern.search(value, start, end):
                            raise PayloadBudgetExceeded
            size, char_width, invalid_surrogate, _ = profile(value)
            if (len(value) + 2) * (1 + text_copies * char_width) > limit:
                raise PayloadBudgetExceeded
            # A later wider code point can make the old width lower bound fail.
            # Preserve that budget rejection ahead of an earlier surrogate.
            if invalid_surrogate:
                raise ValueError("Unpaired surrogate in JSON payload")
        escapes = (native.json_string_escape_extra(value) if native is not None
                   else _json_string_escape_extra(value))
        size += escapes
        characters = size if ensure_ascii else len(value) + escapes
        result = value
    elif value is None or isinstance(value, (bool, int, float)):
        size = len(json.dumps(value, allow_nan=allow_nan))
        characters = size
        result = value
    elif isinstance(value, (dict, list, tuple)):
        parents = set() if parents is None else parents
        identity = id(value)
        if identity in parents:
            raise ValueError("Circular JSON payload")
        parents.add(identity)
        size = characters = 2
        try:
            if isinstance(value, dict):
                result = {}
                for index, (key, item) in enumerate(value.items()):
                    if not (key is None or isinstance(key, (str, bool, int, float))):
                        raise TypeError("Unsupported JSON object key")
                    key_text = key if isinstance(key, str) else json.dumps(key, allow_nan=allow_nan)
                    _, key_size, key_chars, key_width = prepare_json_payload(
                        key_text, limit, parents, indent=indent, allow_nan=allow_nan,
                        ensure_ascii=ensure_ascii, _depth=_depth + 1, text_copies=text_copies)
                    separator = 2 + (2 if index else 0)
                    size += key_size + separator
                    characters += key_chars + separator
                    char_width = max(char_width, key_width)
                    detached, item_size, item_chars, item_width = prepare_json_payload(
                        item, limit, parents, indent=indent, allow_nan=allow_nan,
                        ensure_ascii=ensure_ascii, _depth=_depth + 1, text_copies=text_copies)
                    result[key] = detached
                    size += item_size
                    characters += item_chars
                    char_width = max(char_width, item_width)
                    if size + text_copies * characters * char_width > limit:
                        raise PayloadBudgetExceeded
            else:
                result = []
                for index, item in enumerate(value):
                    size += 2 if index else 0
                    characters += 2 if index else 0
                    detached, item_size, item_chars, item_width = prepare_json_payload(
                        item, limit, parents, indent=indent, allow_nan=allow_nan,
                        ensure_ascii=ensure_ascii, _depth=_depth + 1, text_copies=text_copies)
                    result.append(detached)
                    size += item_size
                    characters += item_chars
                    char_width = max(char_width, item_width)
                    if size + text_copies * characters * char_width > limit:
                        raise PayloadBudgetExceeded
        finally:
            parents.remove(identity)
        if indent is not None and value:
            # Compared with ', ' separators: n+1 newlines replace n-1 spaces,
            # with n child indents and one closing indent at the current depth.
            padding = 2 + indent * _depth + indent * (_depth + 1) * len(value)
            size += padding
            characters += padding
    else:
        raise TypeError("Unsupported JSON value")
    if size + text_copies * characters * char_width > limit:
        raise PayloadBudgetExceeded
    return result, size, characters, char_width

