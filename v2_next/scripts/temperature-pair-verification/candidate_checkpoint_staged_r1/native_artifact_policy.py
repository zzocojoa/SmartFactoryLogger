"""Apply an explicit artifact cap to the reviewed Windows checker in memory."""

import ast
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import sys
from types import CodeType, FunctionType


GIB = 1024**3
NATIVE_SHA256 = "6d7034b37952e94aa552e6ff3a64f80d31efd9551adadfc85d7bf7c8408221e7"


@contextmanager
def use_artifact_cap(native, cap_gib):
    """Replace only the original artifact cap for a caller's pinned run policy."""
    if type(cap_gib) is not int or cap_gib < 96 or sys.flags.optimize:
        raise ValueError("Explicit artifact cap and non-optimized Python required")

    original = native.storage_guard
    if getattr(original, "_candidate_artifact_cap", None) is not None:
        raise ValueError("Nested artifact cap is not allowed")
    if original.__globals__ is not vars(native) or native.GIB != GIB:
        raise ValueError("Original Windows storage guard globals required")

    source = Path(native.__file__)
    raw = source.read_bytes()
    if sha256(raw).hexdigest() != NATIVE_SHA256:
        raise ValueError("Original Windows checker source changed")
    tree = ast.parse(raw, filename=str(source))
    guards = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "storage_guard"]
    if len(guards) != 1:
        raise ValueError("Exact Windows storage guard required")
    guard = guards[0]

    def guard_code():
        # Windows CPython 3.12 distinguishes module imports from globals when
        # generating calls. Compile the whole module, but execute none of it.
        compiled = compile(tree, original.__code__.co_filename, "exec", dont_inherit=True, optimize=0)
        return next(code for code in compiled.co_consts if isinstance(code, CodeType) and code.co_name == "storage_guard")

    if guard_code() != original.__code__:
        raise ValueError("Loaded Windows storage guard differs from the pinned source")

    cap_assertions = [node for node in guard.body if isinstance(node, ast.Assert)
                      and isinstance(node.msg, ast.Constant) and node.msg.value == "Native artifact cap breached"]
    if len(cap_assertions) != 1 or ast.unparse(cap_assertions[0].test) != "artifact_size(work) <= 96 * GIB":
        raise ValueError("Exact original artifact comparison required")
    cap_assertions[0].test.comparators[0].left.value = cap_gib
    storage_guard = FunctionType(guard_code(), vars(native))
    storage_guard._candidate_artifact_cap = cap_gib
    native.storage_guard = storage_guard
    try:
        yield
    finally:
        native.storage_guard = original
