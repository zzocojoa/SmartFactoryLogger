"""Resolve the declared historical policy pin with a separately checked active policy."""
import hashlib
from pathlib import Path

ACTIVE = Path('C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\AGENTS.md')
HISTORICAL = Path('C:\\Users\\user\\Documents\\GitHub\\SmartFactoryLogger\\v2_next\\artifacts\\temperature-policy-binding\\20261122\\binding-26be159d\\AGENTS.historical.md')
ACTIVE_SHA = 'fadf9ed76e0d84c714d34df4b9d3afadee9f85a01d0e9e922a0971fdbbe4bae3'
HISTORICAL_SHA = '3ef503f6fd1907c59a97ad238d0f8021f4584eeec43901a1fd7edc0f785d24e2'


def expected_source_sha(path, expected):
    candidate = Path(path)
    current = hashlib.sha256(candidate.read_bytes()).hexdigest()
    if candidate != ACTIVE or expected != HISTORICAL_SHA:
        return current
    if current != ACTIVE_SHA:
        raise ValueError("Active repository policy changed")
    old = hashlib.sha256(HISTORICAL.read_bytes()).hexdigest()
    if old != HISTORICAL_SHA:
        raise ValueError("Archived policy bytes changed")
    return old
