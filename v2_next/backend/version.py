from __future__ import annotations

from datetime import datetime
from contextlib import ExitStack, nullcontext
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import traceback
from typing import Any, Callable, ContextManager

from backend.FacilityData.persistence_payload import PayloadBudgetExceeded

__version__ = "1.0.32"

BUILD_PROVENANCE_FILENAME = "build_provenance.json"
BUILD_PROVENANCE_SCHEMA_VERSION = "1.0.0"
BUILD_PROVENANCE_SOURCE = "clean_git_head"
_GIT_COMMIT_PATTERN = re.compile(r"[0-9a-f]{40}", re.ASCII)
_GIT_COMMAND_TIMEOUT_SECONDS = 2.0
_GIT_HEAD_OUTPUT_BYTE_LIMIT = 42  # SHA-1 plus CRLF; a further byte detects excess output.
_GIT_OUTPUT_WORKSPACE_BYTES = 3 * (_GIT_HEAD_OUTPUT_BYTE_LIMIT + 1) + 512


def _resolve_executable_path() -> Path:
    return Path(sys.executable).resolve()


def _resolve_runtime_kind() -> str:
    if getattr(sys, "frozen", False):
        return "frozen"
    return "dev"


def _resolve_executable_mtime(path: Path) -> str | None:
    try:
        return datetime.fromtimestamp(path.stat().st_mtime).isoformat(timespec="seconds")
    except OSError:
        return None


def validate_git_commit(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    if _GIT_COMMIT_PATTERN.fullmatch(value) is None:
        return None
    return value


def _default_project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def resolve_clean_git_commit(
    project_root: Path | None = None, *,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
) -> str | None:
    """Keep Git output off the Python heap; callers own the returned SHA.

    Status output is only tested for emptiness. HEAD is a bounded ASCII read;
    stderr was never used for certification and is discarded. Temporary disk
    output and child-process/OS buffers are separate from Python payload bytes.
    """
    repo_root = project_root or _default_project_root()
    if _GIT_OUTPUT_WORKSPACE_BYTES > payload_byte_limit:
        raise PayloadBudgetExceeded("git_provenance_byte_limit")
    reservation = (payload_reservation(_GIT_OUTPUT_WORKSPACE_BYTES)
                   if payload_reservation is not None else nullcontext())
    raw = b""
    text = ""
    with reservation:
        try:
            with tempfile.TemporaryFile(mode="w+b", buffering=0) as output:
                status = subprocess.run(
                    ["git", "status", "--porcelain", "--untracked-files=normal"],
                    cwd=repo_root, stdout=output, stderr=subprocess.DEVNULL,
                    timeout=_GIT_COMMAND_TIMEOUT_SECONDS, check=False,
                )
                if status.returncode != 0 or output.seek(0, 2) != 0:
                    return None
                head = subprocess.run(
                    ["git", "rev-parse", "--verify", "HEAD"],
                    cwd=repo_root, stdout=output, stderr=subprocess.DEVNULL,
                    timeout=_GIT_COMMAND_TIMEOUT_SECONDS, check=False,
                )
                if head.returncode != 0:
                    return None
                output.seek(0)
                raw = output.read(_GIT_HEAD_OUTPUT_BYTE_LIMIT + 1)
                if len(raw) > _GIT_HEAD_OUTPUT_BYTE_LIMIT:
                    return None
                text = raw.decode("ascii").strip()
                return validate_git_commit(text)
        except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
            traceback.clear_frames(exc.__traceback__)
            return None
        except Exception as exc:
            traceback.clear_frames(exc.__traceback__)
            raise
        finally:
            raw = b""
            text = ""


def write_build_provenance_file(project_root: Path, destination: Path) -> str:
    commit = resolve_clean_git_commit(project_root)
    if commit is None:
        raise RuntimeError(
            "Build provenance requires a clean Git worktree and a valid 40-character lowercase HEAD SHA."
        )
    payload = {
        "git_commit": commit,
        "schema_version": BUILD_PROVENANCE_SCHEMA_VERSION,
        "source": BUILD_PROVENANCE_SOURCE,
    }
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(payload, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return commit


def verify_build_source_commit(project_root: Path, expected_commit: str) -> str:
    validated_expected = validate_git_commit(expected_commit)
    actual_commit = resolve_clean_git_commit(project_root)
    if validated_expected is None or actual_commit != validated_expected:
        raise RuntimeError("Build source changed after provenance capture; refusing the packaged artifact.")
    return actual_commit


def read_bundled_git_commit(
    provenance_path: Path | None = None, *,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
) -> str | None:
    """Read bounded provenance contents; callers own the returned 40-byte SHA.

    The source workspace covers raw bytes, decoded text, parsed string contents
    and one text-sized parsing/diagnostic margin. Object/allocator overhead is
    separate. A budgeted caller reserves the returned SHA before this call and
    keeps that credit until all of its references have been released.
    """
    path = provenance_path or Path(__file__).resolve().with_name(BUILD_PROVENANCE_FILENAME)
    try:
        source_size = path.stat().st_size
    except OSError:
        return None
    workspace = 13 * (source_size + 1) + 512
    if workspace > payload_byte_limit:
        raise PayloadBudgetExceeded("provenance_source_byte_limit")
    reservation = payload_reservation(workspace) if payload_reservation is not None else nullcontext()
    raw = b""
    text = ""
    payload: Any = None
    with reservation:
        try:
            with path.open("rb", buffering=0) as source:
                raw = source.read(source_size + 1)
            if len(raw) != source_size:
                return None  # Growth/truncation must not certify a partial source.
            text = raw.decode("utf-8")
            payload = json.loads(text)
            if not isinstance(payload, dict):
                return None
            if payload.get("schema_version") != BUILD_PROVENANCE_SCHEMA_VERSION:
                return None
            if payload.get("source") != BUILD_PROVENANCE_SOURCE:
                return None
            return validate_git_commit(payload.get("git_commit"))
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            traceback.clear_frames(exc.__traceback__)
            return None
        except Exception as exc:
            traceback.clear_frames(exc.__traceback__)
            raise
        finally:
            # JSONDecodeError.doc and completed decoder frames can otherwise
            # retain source text after the shared workspace has been returned.
            raw = b""
            text = ""
            payload = None


def resolve_runtime_git_commit(
    *,
    project_root: Path | None = None,
    provenance_path: Path | None = None,
    payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    payload_byte_limit: int = sys.maxsize,
) -> str | None:
    if _resolve_runtime_kind() == "frozen":
        return read_bundled_git_commit(
            provenance_path, payload_reservation=payload_reservation, payload_byte_limit=payload_byte_limit)
    return resolve_clean_git_commit(
        project_root, payload_reservation=payload_reservation, payload_byte_limit=payload_byte_limit)


def _runtime_info_content_capacity(executable_path: Path) -> int:
    # Account for returned string contents, not Path resolution/OS workspace
    # or object overhead. The naive, seconds-only mtime has 19 ASCII characters.
    path_characters = max(1, sum(len(part) + 1 for part in executable_path.parts))
    return 4 * path_characters + 19


def get_runtime_info(
    *, payload_reservation: Callable[[int], ContextManager[None]] | None = None,
    content_resources: ExitStack | None = None,
) -> dict[str, Any]:
    if content_resources is not None and payload_reservation is None:
        raise ValueError("runtime_content_reservation_required")
    executable_path = _resolve_executable_path()
    if content_resources is not None and payload_reservation is not None:
        content_resources.enter_context(payload_reservation(_runtime_info_content_capacity(executable_path)))
    return {
        "app_version": __version__,
        "runtime_kind": _resolve_runtime_kind(),
        "executable_path": str(executable_path),
        "executable_mtime": _resolve_executable_mtime(executable_path),
    }
