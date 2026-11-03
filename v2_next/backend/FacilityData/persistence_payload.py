"""Preflight immutable JSON payloads before allocating serialization copies."""
from __future__ import annotations

import csv
import json
import threading
from contextlib import contextmanager
from itertools import chain
from typing import Any, Iterable, Iterator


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


def csv_record_sizes(values: Iterable[str]) -> tuple[int, int, int]:
    """Preflight the fixed excel dialect without allocating a rendered record."""
    characters = encoded = 2  # CRLF
    highest = 0
    for index, value in enumerate(values):
        characters += int(index > 0)
        encoded += int(index > 0)
        extra = value.count('"') + (2 if any(char in value for char in ',"\r\n') else 0)
        characters += len(value) + extra
        if value.isascii():
            encoded += len(value) + extra
        else:
            highest = max(highest, ord(max(value)))
            encoded += extra
            for char in value:
                code = ord(char)
                if 0xD800 <= code <= 0xDFFF:
                    raise ValueError("Unpaired surrogate in fact CSV output")
                encoded += 1 + (code > 0x7F) + (code > 0x7FF) + (code > 0xFFFF)
    width = 4 if highest > 0xFFFF else 2 if highest > 0xFF else 1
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
        highest = 0 if value.isascii() else ord(max(value))
        width = 4 if highest > 0xFFFF else 2 if highest > 0xFF else 1
        return len(value) * width
    if isinstance(value, dict):
        return sum(decoded_string_bytes(key, seen) + decoded_string_bytes(item, seen)
                   for key, item in value.items())
    if isinstance(value, list):
        return sum(decoded_string_bytes(item, seen) for item in value)
    return 0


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
        size = len(value)
        if ensure_ascii:
            # JSON escapes a BMP character as six ASCII bytes and a non-BMP
            # character as a pair of six-byte surrogate escapes. Existing
            # surrogate code points are escaped, matching json.dumps.
            size += sum(11 if ord(char) > 0xFFFF else 5 for char in value if ord(char) >= 0x7F)
        elif not value.isascii():
            highest = ord(max(value))
            char_width = 4 if highest > 0xFFFF else 2 if highest > 0xFF else 1
            if (len(value) + 2) * (1 + text_copies * char_width) > limit:
                raise PayloadBudgetExceeded
            size = 0
            for char in value:
                code = ord(char)
                if 0xD800 <= code <= 0xDFFF:
                    raise ValueError("Unpaired surrogate in JSON payload")
                size += 1 + (code > 0x7F) + (code > 0x7FF) + (code > 0xFFFF)
        escapes = 2 + value.count('"') + value.count("\\")
        escapes += 5 * sum(value.count(chr(code)) for code in range(32))
        escapes -= 4 * sum(value.count(char) for char in "\b\f\n\r\t")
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

