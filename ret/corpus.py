"""Offline, manifest-backed, descriptive thumbnail comparison."""
from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from statistics import median

from PIL import Image

from . import metrics
from .evidence import _assert_local_drive, _validate_local_path_syntax

_MAX_MANIFEST_ROWS = 1000
_REQUIRED = {"image", "video_id", "channel", "title", "published_at", "views", "captured_at"}
_LIMITATIONS = [
    "Public view counts and lifetime average views per day are not CTR or causal evidence about a thumbnail.",
    "Publication age, capture time, subject, distribution, format, title, and audience can all confound comparisons.",
    "The manifest is user-supplied and its completeness, source rights and historical thumbnail accuracy are not independently verified.",
    "Reference ratios are descriptive, not predictions or evidence of bought traffic.",
]


def _date(value: str, field: str) -> datetime:
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} must be an ISO date or timestamp") from exc
    return (result.replace(tzinfo=timezone.utc) if result.tzinfo is None
            else result.astimezone(timezone.utc))


def _local_root(value: str | Path) -> Path:
    # Explicit server/UNC paths must not trigger network filesystem access.
    raw = str(value)
    if raw.startswith(("//", "\\\\")) or PureWindowsPath(raw).drive.startswith("\\\\"):
        raise ValueError("network/UNC paths are not supported")
    _validate_local_path_syntax(raw)
    path = Path(value)
    _assert_local_drive(path)
    resolved = path.resolve(strict=True)
    _assert_local_drive(resolved)
    if str(resolved).startswith(("//", "\\\\")):
        raise ValueError("network/UNC resolved paths are not supported")
    return resolved


def _local_image(root: Path, value: str) -> Path:
    candidate = Path(value)
    windows = PureWindowsPath(value)
    if (candidate.is_absolute() or windows.drive or windows.root
            or ".." in windows.parts or ".." in candidate.parts
            or ":" in value or value.startswith(("~", "/"))):
        raise ValueError("image must be a relative local path inside the manifest directory")
    _validate_local_path_syntax(value)
    # Reject linked intermediate components before resolution, not after a
    # potentially remote link has already been followed.
    target = root
    for part in candidate.parts:
        target = target / part
        if target.is_symlink() or getattr(target, "is_junction", lambda: False)():
            raise ValueError("linked image paths are not allowed")
    _assert_local_drive(target)
    resolved = target.resolve()
    _assert_local_drive(resolved)
    if not resolved.is_relative_to(root):
        raise ValueError("image resolves outside the manifest directory")
    if not resolved.is_file():
        raise ValueError(f"image does not exist or is not a regular file: {value}")
    return resolved


def analyze_corpus(manifest: str | Path) -> dict:
    """Analyze existing local images and compare against in-manifest peer rates.

    ISO dates without timezone are interpreted as UTC. References use distinct
    videos in the same channel and exact cohort, excluding the target itself.
    A minimum of two peers avoids pretending a single example is a baseline.
    A maximum of 1,000 data rows is checked before any image analysis.
    Invalid rows raise a row-specific ValueError instead of silently biasing data.
    """
    manifest = _local_root(manifest)
    root = manifest.parent
    rows = []
    seen = set()
    with manifest.open("r", encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        fields = reader.fieldnames or []
        if len(fields) != len(set(fields)):
            raise ValueError("manifest has duplicate header fields")
        missing = _REQUIRED - set(fields)
        if missing:
            raise ValueError("manifest missing fields: " + ", ".join(sorted(missing)))
        try:
            for raw in reader:
                line = reader.line_num
                if len(rows) >= _MAX_MANIFEST_ROWS:
                    raise ValueError(f"manifest exceeds {_MAX_MANIFEST_ROWS} data rows; split the corpus, no images were analyzed")
                try:
                    if None in raw or any(v is None for v in raw.values()):
                        raise ValueError("incorrect number of CSV columns")
                    raw = {key: val.strip() for key, val in raw.items()}
                    for key in _REQUIRED:
                        if not raw[key]:
                            raise ValueError(f"{key} must not be blank")
                    if raw["video_id"] in seen:
                        raise ValueError(f"duplicate video_id: {raw['video_id']}")
                    if not raw["views"].isascii() or not raw["views"].isdecimal():
                        raise ValueError("views must be a nonnegative integer")
                    views = int(raw["views"])
                    published = _date(raw["published_at"], "published_at")
                    captured = _date(raw["captured_at"], "captured_at")
                    age = (captured - published).total_seconds() / 86400
                    if age < 0:
                        raise ValueError("captured_at precedes published_at")
                    image = _local_image(root, raw["image"])
                    rate = views / age if age >= 1 else None
                    rows.append({
                        "image": image.relative_to(root).as_posix(),
                        "video_id": raw["video_id"],
                        "channel": raw["channel"],
                        "title": raw["title"],
                        "published_at": published.isoformat(),
                        "captured_at": captured.isoformat(),
                        "views": views,
                        "cohort": raw.get("cohort", ""),
                        "age_days": age,
                        "views_per_day": rate,
                        "_capture": captured,
                        "_image_path": image,
                        "_line": line,
                    })
                    seen.add(raw["video_id"])
                except (ValueError, OSError, OverflowError) as exc:
                    raise ValueError(f"manifest row {line}: {exc}") from exc
        except csv.Error as exc:
            raise ValueError(f"manifest row {reader.line_num}: invalid CSV: {exc}") from exc
    if not rows:
        raise ValueError("manifest contains no data rows")

    groups = {}
    for row in rows:
        key = (row["channel"], row["cohort"])
        groups.setdefault(key, []).append(row)
    for row in rows:
        key = (row["channel"], row["cohort"])
        peers = [p for p in groups[key]
                 if p is not row and p["views_per_day"] is not None]
        peer_median = median(p["views_per_day"] for p in peers) if len(peers) >= 2 else None
        rate = row["views_per_day"]
        comparable = peers + [row]
        dates = [p["_capture"] for p in comparable]
        capture_span = (max(dates) - min(dates)).total_seconds() / 86400
        ages = [p["age_days"] for p in comparable]
        age_ratio = max(ages) / min(ages) if min(ages) > 0 else None
        caveats = []
        if rate is None:
            caveats.append("Target is less than one day old; rate suppressed.")
        if len(peers) < 2:
            caveats.append("Fewer than two eligible comparison videos; baseline suppressed.")
        if peer_median == 0:
            caveats.append("Peer median is zero; ratio undefined.")
        if capture_span > 0:
            caveats.append("Rows were captured at different times; platform conditions may differ.")
        if age_ratio is None or age_ratio > 2:
            caveats.append("Publication ages differ materially; lifetime average rates are not directly comparable.")
        ratio = rate / peer_median if rate is not None and peer_median else None
        row["reference"] = {
            "scope": "same channel and cohort",
            "peer_count": len(peers),
            "median_views_per_day": peer_median,
            "relative_to_median": ratio,
            "capture_span_days": capture_span,
            "age_ratio": age_ratio,
            "limitations": caveats,
        }
        try:
            row["image_analysis"] = metrics.analyze_image(row["_image_path"])
        except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
            raise ValueError(f"manifest row {row['_line']}: image analysis failed for {row['image']}: {exc}") from exc
    for row in rows:
        for field in ("_capture", "_image_path", "_line"):
            del row[field]
    return {
        "manifest": str(manifest),
        "row_count": len(rows),
        "rows": rows,
        "limitations": list(_LIMITATIONS),
    }


_FOLDER_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
_MAX_FOLDER_IMAGES = 1000
_AGGREGATE_FIELDS = (
    "brightness_mean_luma", "contrast_luma_stddev",
    "saturation_hsv_mean", "edge_strength_mean",
)


def _aggregate_images(rows: list[dict]) -> dict:
    """Summarize measured pixels without counting exact duplicate files twice."""
    from collections import Counter

    unique = {}
    for row in rows:
        analysis = row["image_analysis"]
        unique.setdefault(analysis["source"]["sha256"], analysis)
    observations = [a["observations"] for a in unique.values()]
    distributions = {}
    for field in _AGGREGATE_FIELDS:
        values = [item[field] for item in observations]
        if values:
            distributions[field] = {
                "mean": sum(values) / len(values),
                "median": median(values),
                "min": min(values), "max": max(values), "count": len(values),
            }
    focal = Counter(
        f"{obs['focal_edge_proxy']['row']},{obs['focal_edge_proxy']['column']}"
        if obs["focal_edge_proxy"] is not None else "none"
        for obs in observations
    )
    aspect = Counter(
        "landscape" if a["source"]["width"] > a["source"]["height"]
        else "portrait" if a["source"]["width"] < a["source"]["height"]
        else "square" for a in unique.values()
    )
    return {
        "unique_image_count": len(unique),
        "duplicate_image_count": len(rows) - len(unique),
        "pixel_metric_distributions": distributions,
        "focal_edge_proxy_grid_counts": dict(sorted(focal.items())),
        "aspect_orientation_counts": dict(sorted(aspect.items())),
        "basis": "Exact SHA-256 de-duplicated successful files; pixel measurements only.",
    }


def analyze_folder(folder: str | Path) -> dict:
    """Read up to 1,000 locally supplied images recursively, never via network.

    Symlink and junction folders are not traversed. Image symlinks are rejected
    as failures; malformed images remain visible in the failure ledger. Unknown
    video/channel/publication/view metadata remains absent rather than inferred.
    """
    import os

    root = _local_root(folder)
    if not root.is_dir():
        raise ValueError("folder must be a directory")
    candidates = []
    failures = []
    skipped_non_images = 0

    def relative(path: Path) -> str:
        return path.relative_to(root).as_posix()

    def blocked_link(path: Path) -> bool:
        return path.is_symlink() or getattr(path, "is_junction", lambda: False)() or not path.resolve().is_relative_to(root)

    def walk_error(exc: OSError) -> None:
        failures.append({"image": relative(Path(exc.filename)) if exc.filename else ".",
                         "error": f"directory enumeration failed: {exc}"})

    for current, directories, filenames in os.walk(root, followlinks=False, onerror=walk_error):
        current = Path(current)
        for directory in sorted(directories, key=lambda s: (s.casefold(), s)):
            subdir = current / directory
            if blocked_link(subdir):
                failures.append({"image": relative(subdir), "error": "linked directory not traversed"})
                directories.remove(directory)
        directories.sort(key=lambda s: (s.casefold(), s))
        for name in filenames:
            path = current / name
            if path.suffix.lower() not in _FOLDER_EXTENSIONS:
                skipped_non_images += 1
                continue
            candidates.append(path)
            if len(candidates) > _MAX_FOLDER_IMAGES:
                raise ValueError(f"folder contains more than {_MAX_FOLDER_IMAGES} supported image files; split the corpus, no files were analyzed")
    candidates.sort(key=lambda p: (relative(p).casefold(), relative(p)))
    rows = []
    failed_images = 0
    for path in candidates:
        try:
            if blocked_link(path):
                raise ValueError("linked image or path outside folder not allowed")
            if not path.is_file():
                raise ValueError("not a regular image file")
            rows.append({"image": relative(path), "image_analysis": metrics.analyze_image(path)})
        except (ValueError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
            failed_images += 1
            failures.append({"image": relative(path), "error": str(exc)})
    failures.sort(key=lambda f: (f["image"].casefold(), f["image"]))
    return {
        "folder": str(root),
        "row_count": len(rows),
        "candidate_image_count": len(candidates),
        "failed_image_count": failed_images,
        "skipped_non_images": skipped_non_images,
        "rows": rows,
        "failures": failures,
        "aggregate": _aggregate_images(rows),
        "limitations": [
            "Folder mode has no verified video IDs, channels, titles, views or publication/capture times; no performance or CTR ranking.",
            "Supported inputs: JPEG, PNG and WebP. Subfolders included; symlinks and junctions excluded.",
            "Aggregate statistics use unique file hashes, not the number of underlying designs (visually similar re-encodes may remain).",
            "Measured pixel patterns do not identify faces, objects, text, semantic composition, artistic style or actual audience attention.",
            "The images remain local; source rights and sampling representativeness are not independently verified.",
        ],
    }
