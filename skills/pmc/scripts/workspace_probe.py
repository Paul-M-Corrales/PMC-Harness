#!/usr/bin/env python3
"""Read-only check of the effective directory and one ordinary project file.

This checks access through Python only. A client using another reader must probe
that reader itself; a host rejection before Python starts must be reported by PMC.
"""
from __future__ import annotations

import argparse
import json
import os
import stat
from pathlib import Path
from typing import Callable


def _read_one(path: Path) -> None:
    with path.open("rb") as handle:
        handle.read(1)


def probe(expected_root: Path, candidate: Path, *, cwd: Path | None = None,
          reader: Callable[[Path], None] | None = _read_one) -> dict[str, str]:
    """Return a bounded observation; never include file contents in the result."""
    effective = (cwd or Path.cwd()).resolve(strict=False)
    expected = expected_root.resolve(strict=False)
    result = {"effective_root": str(effective), "expected_root": str(expected)}
    if os.path.normcase(str(effective)) != os.path.normcase(str(expected)):
        return {**result, "status": "wrong_root"}
    if candidate.is_absolute() or not candidate.parts or ".." in candidate.parts:
        return {**result, "status": "invalid_candidate"}
    target = effective / candidate
    try:
        parent = effective
        for part in candidate.parts[:-1]:
            parent /= part
            if not stat.S_ISDIR(parent.lstat().st_mode) or parent.is_symlink():
                return {**result, "status": "invalid_candidate"}
        mode = target.lstat().st_mode
        if not stat.S_ISREG(mode) or target.is_symlink():
            return {**result, "status": "invalid_candidate"}
        if reader is None:
            return {**result, "status": "tool_unavailable"}
        reader(target)
    except FileNotFoundError:
        return {**result, "status": "missing_file"}
    except Exception as exc:
        response = f"{type(exc).__name__}: {exc}"
        status = "policy_rejected" if "blocked by policy" in response.lower() else "undetermined"
        return {**result, "status": status, "observed": response[:300]}
    return {**result, "status": "read_ok"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-root", type=Path, required=True)
    parser.add_argument("--file", type=Path, required=True,
                        help="relative path of a known, ordinary, nonsensitive project file")
    args = parser.parse_args(argv)
    report = probe(args.expected_root, args.file)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["status"] == "read_ok" else 1


if __name__ == "__main__":
    raise SystemExit(main())
