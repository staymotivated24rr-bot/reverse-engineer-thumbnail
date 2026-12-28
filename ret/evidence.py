"""Content-addressed evidence records, with no external dependencies.

Observation categories are supplied by the caller: observed, derived, inferred,
and unknown. Flat mappings are retained verbatim for low-level measurements;
their presence does not by itself imply firsthand observation or correctness.
A digest detects accidental mutation; it is not a digital signature, and does
not prove that a claim is true or that referenced parent records exist.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import ntpath
import os
import re
from pathlib import Path, PureWindowsPath
from typing import Any

SCHEMA_VERSION = 1
OBSERVATION_CATEGORIES = ("observed", "derived", "inferred", "unknown")
_ID_PATTERN = re.compile(r"[0-9a-f]{64}")
_FIELDS = frozenset({
    "schema_version", "operation", "source", "observations", "limitations",
    "parents", "evidence_id",
})


def _validate_json(value: Any) -> None:
    """Reject lossy JSON conversions and non-finite numbers."""
    if value is None or type(value) in (bool, int, str):
        return
    if type(value) is float:
        if not math.isfinite(value):
            raise ValueError("Evidence numbers must be finite")
        return
    if type(value) is list:
        for item in value:
            _validate_json(item)
        return
    if type(value) is dict:
        for key, item in value.items():
            if type(key) is not str:
                raise ValueError("Evidence JSON object keys must be strings")
            _validate_json(item)
        return
    raise ValueError("Evidence must contain JSON-compatible values only")


def _canonical(value: Any) -> bytes:
    _validate_json(value)
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
        allow_nan=False,
    ).encode("ascii")


def _is_id(value: Any) -> bool:
    return type(value) is str and _ID_PATTERN.fullmatch(value) is not None


def _validate_payload(payload: dict) -> None:
    if type(payload["schema_version"]) is not int or payload["schema_version"] != SCHEMA_VERSION:
        raise ValueError("Unknown evidence schema version")
    if type(payload["operation"]) is not str or not payload["operation"].strip():
        raise ValueError("Evidence operation must be a nonempty string")
    if type(payload["source"]) is not dict or type(payload["observations"]) is not dict:
        raise ValueError("Evidence source and observations must be JSON objects")
    limitations = payload["limitations"]
    if type(limitations) is not list or any(
        type(item) is not str or not item.strip() for item in limitations
    ):
        raise ValueError("Evidence limitations must be a list of nonempty strings")
    parents = payload["parents"]
    if type(parents) is not list or any(not _is_id(item) for item in parents):
        raise ValueError("Evidence parents must be a list of evidence IDs")


def make_evidence(
    operation: str, source: dict, observations: dict, limitations: list[str],
    parents: list[str] | None = None,
) -> dict:
    """Build a detached, deterministic JSON record carrying a SHA-256 ID.

    Object key order does not affect IDs. List order is significant. No clock or
    random state participates in the digest. Explicit observation categories
    are preserved, and no epistemic status is inferred for flat measurements.
    """
    payload = {
        "schema_version": SCHEMA_VERSION,
        "operation": operation,
        "source": source,
        "observations": observations,
        "limitations": limitations,
        "parents": [] if parents is None else parents,
    }
    _validate_payload(payload)
    canonical = _canonical(payload)
    result = json.loads(canonical)
    result["evidence_id"] = hashlib.sha256(canonical).hexdigest()
    return result


def verify_evidence(record: Any) -> bool:
    """Return False for malformed or changed records, without trusting claims."""
    try:
        if type(record) is not dict or set(record) != _FIELDS:
            return False
        evidence_id = record["evidence_id"]
        if not _is_id(evidence_id):
            return False
        payload = {key: value for key, value in record.items() if key != "evidence_id"}
        _validate_payload(payload)
        if evidence_id in payload["parents"]:
            return False
        expected = hashlib.sha256(_canonical(payload)).hexdigest()
        return hmac.compare_digest(evidence_id, expected)
    except (ValueError, TypeError, RecursionError, OverflowError):
        return False


def write_evidence(path: str | Path, record: dict) -> None:
    """Verify then create a JSON file exclusively; never overwrite an entry."""
    if not verify_evidence(record):
        raise ValueError("Invalid evidence record")
    data = _canonical(record) + b"\n"
    with Path(path).open("xb") as handle:
        handle.write(data)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate evidence JSON key: {key}")
        result[key] = value
    return result


def _finite_float(text: str) -> float:
    number = float(text)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


def _reject_constant(text: str) -> None:
    raise ValueError("Non-finite JSON number")


def read_json_document(path: str | Path, max_bytes: int = 64 * 1024 * 1024) -> Any:
    """Read bounded strict UTF-8 JSON; reject duplicate keys and nonfinite floats."""
    if type(max_bytes) is not int or max_bytes <= 0:
        raise ValueError("JSON byte limit must be a positive integer")
    with Path(path).open("rb") as handle:
        data = handle.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"JSON document exceeds {max_bytes} byte limit")
    return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object,
                      parse_float=_finite_float, parse_constant=_reject_constant)


def _validate_local_path_syntax(raw: str) -> None:
    """Conservatively reject Windows namespace, stream, device and traversal paths.

    See https://learn.microsoft.com/en-us/windows/win32/fileio/naming-a-file.
    This accepts ordinary relative/absolute local paths; the caller must still
    resolve and enforce its own workspace and link policy.
    """
    win = PureWindowsPath(raw)
    if (raw.startswith(("\\\\", "//")) or win.drive.startswith("\\\\")
            or "://" in raw or any(ord(c) < 32 for c in raw)
            or ".." in win.parts or ".." in Path(raw).parts
            or (win.drive and not win.is_absolute())
            or (win.root and not win.drive and raw.startswith("\\"))):
        raise ValueError("Only ordinary local paths are accepted")
    rest = raw[len(win.drive):] if win.drive else raw
    if ":" in rest:
        raise ValueError("Alternate data streams are not accepted")
    for part in win.parts:
        if part == win.anchor or part == ".":
            continue
        if (part.endswith((" ", ".")) or any(c in '<>"|?*' for c in part)
                or re.fullmatch(r"(?i)(con|conin\$|conout\$|prn|aux|nul|com[1-9¹²³]|lpt[1-9¹²³])(?:\..*)?", part)
                or getattr(ntpath, "isreserved", lambda p: False)(part)):
            raise ValueError("Reserved or ambiguous local path component")


def _assert_local_drive(path: Path) -> None:
    """Reject mapped remote drives on Windows before touching their files."""
    if os.name != "nt":
        return
    import ctypes
    drive = path.absolute().drive
    if not drive or drive.startswith("\\\\"):
        raise ValueError("Only local drives are accepted")
    drive_type = ctypes.windll.kernel32.GetDriveTypeW(drive + "\\")
    if drive_type not in (2, 3, 5, 6):
        raise ValueError("Remote, unavailable or unknown drive is not accepted")


def read_evidence(path: str | Path) -> dict:
    """Read and verify a record, rejecting conflicting duplicate keys."""
    record = read_json_document(path)
    if not verify_evidence(record):
        raise ValueError("Invalid evidence record")
    return record
