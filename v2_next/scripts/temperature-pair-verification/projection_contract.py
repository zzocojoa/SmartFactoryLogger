"""Exact original cfg projection and coverage of already-validated members.

These functions do not verify TLC logs, OS ownership, resource samples, hashes
of receipts on disk, old Linux sources, or final Git binding. In particular,
normalized_pair_has_coverage must only receive records reconstructed by the
future strict per-member reader, never self-reported verification booleans.
No function here grants whole-model, product, or Task 8.3 completion.
"""
import hashlib
import re

ORIGINAL_MODEL_SHA256 = 'a88b43348f359b9ee134e10592c6713b887bca55e1781f4d6f07b33154a725c1'
ORIGINAL_CFG_SHA256 = '095fa36476114e17654ee606b1ccf7770139f0fb85bed356a0c0b624b20110f5'
REQUIRED_PROPERTIES = ('DrainTerminates', 'CallerReturns')
MINIMUM_DISTINCT = 66449979
_CLAUSE = b'PROPERTIES DrainTerminates CallerReturns'
_SHA = re.compile(r'[0-9a-f]{64}')
_MEMBER_FIELDS = frozenset(('property', 'native_verified', 'binding_sha256',
                           'run_id', 'receipt_sha256', 'distinct_states'))


class ContractError(ValueError):
    """An input does not belong to the preserved original full condition."""


def _require_original(model: bytes, cfg: bytes) -> None:
    if type(model) is not bytes or type(cfg) is not bytes:
        raise ContractError('Original model and cfg must be immutable bytes')
    if hashlib.sha256(model).hexdigest() != ORIGINAL_MODEL_SHA256:
        raise ContractError('Original model bytes changed')
    if hashlib.sha256(cfg).hexdigest() != ORIGINAL_CFG_SHA256:
        raise ContractError('Original full cfg bytes changed')


def project_configuration(model: bytes, cfg: bytes, property_name: str) -> bytes:
    """Return the original full cfg with exactly one original property."""
    _require_original(model, cfg)
    if type(property_name) is not str or property_name not in REQUIRED_PROPERTIES:
        raise ContractError('Exactly one named original temporal property is required')
    if cfg.count(_CLAUSE) != 1:
        raise ContractError('Original unique property clause is absent')
    return cfg.replace(_CLAUSE, b'PROPERTIES ' + property_name.encode('ascii'), 1)


def validate_projection(model: bytes, original_cfg: bytes, projected_cfg: bytes,
                        property_name: str) -> dict:
    expected = project_configuration(model, original_cfg, property_name)
    if type(projected_cfg) is not bytes or projected_cfg != expected:
        raise ContractError('Projection changes bytes outside the exact singleton property clause')
    return dict(scope='CFG_PROJECTION_BYTES_ONLY', selected_property=property_name,
                original_model_sha256=ORIGINAL_MODEL_SHA256,
                original_cfg_sha256=ORIGINAL_CFG_SHA256,
                projected_cfg_sha256=hashlib.sha256(projected_cfg).hexdigest())


def covers_all_properties(names: list[str]) -> bool:
    """Exact coverage, including cardinality; this is the Lean vector target."""
    if type(names) is not list or len(names) != 2 or any(type(x) is not str for x in names):
        return False
    return names == ['DrainTerminates', 'CallerReturns'] or names == ['CallerReturns', 'DrainTerminates']


def _canonical_sha(value: object) -> bool:
    return type(value) is str and _SHA.fullmatch(value) is not None


def normalized_pair_has_coverage(members: list[dict], expected_binding_sha256: str) -> bool:
    """Check normalized coverage/identity, NOT the underlying evidence validity.

The binding is the expected frozen pair/input contract. The strict reader must
recompute every native_verified value from actual full terminal evidence and
hash every receipt before constructing these records. This boolean cannot be
used as a reader for arbitrary JSON claiming native_verified=true.
"""
    if type(members) is not list or len(members) != 2 or not _canonical_sha(expected_binding_sha256):
        return False
    for m in members:
        if (type(m) is not dict or len(m) != len(_MEMBER_FIELDS)
                or any(type(k) is not str for k in m) or set(m) != _MEMBER_FIELDS):
            return False
        if m['native_verified'] is not True or m['binding_sha256'] != expected_binding_sha256:
            return False
        if not _canonical_sha(m['binding_sha256']) or not _canonical_sha(m['receipt_sha256']):
            return False
        if type(m['run_id']) is not str or not m['run_id']:
            return False
        if type(m['distinct_states']) is not int or m['distinct_states'] < MINIMUM_DISTINCT:
            return False
    if not covers_all_properties([m['property'] for m in members]):
        return False
    return (members[0]['run_id'] != members[1]['run_id']
            and members[0]['receipt_sha256'] != members[1]['receipt_sha256']
            and members[0]['distinct_states'] == members[1]['distinct_states'])
