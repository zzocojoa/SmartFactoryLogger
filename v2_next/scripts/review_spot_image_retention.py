"""Record reviewed image classifications in the original closed ledger's receipt DB.

This command never deletes image data. Ordinary classifications require a
verified stopped ledger. Protection of a previously classified capture can
be recorded immediately while the writer is running.
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from pathlib import Path

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.FacilityData.spot_image_retention import protect_reviewed_capture, review_closed_captures


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate retention review key")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--log-root", type=Path, required=True)
    parser.add_argument("--capture-root", type=Path, required=True)
    action = parser.add_mutually_exclusive_group(required=True)
    action.add_argument("--review", type=Path, help="JSON with reviewer and explicit capture classifications")
    action.add_argument("--protect", help="Previously reviewed capture ID to protect immediately")
    parser.add_argument("--reviewer", help="Identified reviewer for immediate protection")
    args = parser.parse_args()
    try:
        if args.review:
            if args.reviewer:
                raise ValueError("the closed review document identifies its reviewer")
            with args.review.open("rb") as file:
                limit = 16 * 1024 * 1024
                raw = file.read(limit + 1)
            if len(raw) > limit:
                raise ValueError("retention review input exceeds byte limit")
            review = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
            if not isinstance(review, dict) or set(review) != {"reviewer", "classifications"} or not isinstance(review["classifications"], dict):
                raise ValueError("invalid retention review document")
            count = review_closed_captures(args.log_root, args.capture_root, review["classifications"],
                                           reviewer=review["reviewer"])
        else:
            protect_reviewed_capture(args.log_root, args.capture_root, args.protect, reviewer=args.reviewer)
            count = 1
        print(json.dumps({"status": "RECORDED", "reviewed_capture_count": count, "deleted_images": 0}))
        return 0
    except (OSError, RuntimeError, ValueError, sqlite3.Error) as error:
        print(json.dumps({"status": "HOLD", "error_type": type(error).__name__, "deleted_images": 0}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
