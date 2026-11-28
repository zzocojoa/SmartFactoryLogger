"""Logical-size inventory for one locally owned TLC work tree."""
from collections import Counter
from contextlib import contextmanager
import os
import re
import stat


PHASES = frozenset(("flags", "sizing", "fixture", "shipped-small3", "DrainTerminates", "CallerReturns"))
MEMORY_SAMPLE = re.compile(r"owned-memory-[1-9][0-9]*\.json")
RESOURCE_SAMPLE = re.compile(r"(?:0|[1-9][0-9]*)\.json")


def sealed_observation(parts, name):
    """Only the synchronous controller's closed, create-once files qualify."""
    if len(parts) == 1 and parts[0] in PHASES:
        return MEMORY_SAMPLE.fullmatch(name) is not None
    return (len(parts) == 2 and parts[0] in PHASES and parts[1] == "resource-samples"
            and RESOURCE_SAMPLE.fullmatch(name) is not None)


def reject_reparse_point(info, path):
    if stat.S_ISLNK(info.st_mode) or info.st_file_attributes & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Unexpected link or reparse point: {path}")


def artifact_inventory(root):
    """Report logical sizes. Read mutable files again after directory enumeration."""
    pending = [(root, ())]
    sizes = Counter()
    counts = Counter()
    while pending:
        folder, parts = pending.pop()
        try:
            directory = os.stat(folder, follow_symlinks=False)
            reject_reparse_point(directory, folder)
            if not stat.S_ISDIR(directory.st_mode):
                raise ValueError(f"Unexpected directory type: {folder}")
            entries = os.scandir(folder)
        except FileNotFoundError:
            if not parts:
                raise
            continue
        with entries as listed_entries:
            for entry in listed_entries:
                try:
                    listed = entry.stat(follow_symlinks=False)
                    reject_reparse_point(listed, entry.path)
                    if stat.S_ISDIR(listed.st_mode):
                        pending.append((entry.path, (*parts, entry.name)))
                        continue
                    sealed = sealed_observation(parts, entry.name)
                    info = listed if sealed else os.stat(entry.path, follow_symlinks=False)
                    reject_reparse_point(info, entry.path)
                    if not stat.S_ISREG(info.st_mode):
                        raise ValueError(f"Unexpected file type: {entry.path}")
                except FileNotFoundError:
                    continue
                role = "sealed_observation" if sealed else "other"
                counts[role] += 1
                sizes[role] += info.st_size
    return dict(files=sum(counts.values()), bytes=sum(sizes.values()), by_role=dict(counts), bytes_by_role=dict(sizes))


@contextmanager
def use_candidate_inventory(native):
    """Keep the original storage guard and replace its size lookup only."""
    original = native.artifact_size
    if getattr(original, "_candidate_inventory", False):
        raise ValueError("Nested artifact inventory")

    def logical_bytes(root):
        return artifact_inventory(root)["bytes"]

    logical_bytes._candidate_inventory = True
    native.artifact_size = logical_bytes
    try:
        yield
    finally:
        native.artifact_size = original
