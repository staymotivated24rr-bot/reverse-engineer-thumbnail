"""Evidence-linked, per-image visual annotations (no AI/network calls).

The caller supplies actual visual observations after inspecting the image. This
validator authenticates evidence envelopes when present and checks annotation
coverage/structure, not the truthfulness or quality of a human/vision review.

Input record shapes: a corpus row with image_analysis.source.sha256, or a
verified inspect evidence envelope with source.sha256, or a verified corpus
evidence envelope containing observations.rows. Corpus decode failures are
listed and prevent complete coverage even when all successful images are noted.

Annotation schema (one entry per unique image SHA-256):
{
  "image_sha256": "<64 lower-case hex characters>",
  "regions": [
    {
      "bbox": [0.1, 0.2, 0.3, 0.4],
      "category": "subject",
      "literal_content": "A white stone bust fills the left quarter",
      "tags": ["stone-bust", "subject-left"],
      "inference": "May suggest historical authority",
      "unknown": ["Identity not independently established"]
    }
  ],
  "unknown": ["Exact typeface cannot be established from the available image"]
}
Coordinates are [x, y, width, height], normalized to the image; origin is its
upper-left corner. Unknown fields may be empty lists; region inference and
unknown are optional. Optional tags are caller-supplied literal visual labels:
up to 12 unique lowercase ASCII labels with single hyphen separators, each
1–48 characters (e.g. "warm-rim-light"). Tags are never automatically inferred.
A region needs a concrete literal observation, not merely
a hypothesis, and unknown-only entries do not count as reviewed. Review every
unique image; use references to learn transferable design mechanisms rather
than to copy distinctive compositions or reuse assets. Do not claim that
visual analysis, public views, or style similarity establish authorship,
licensing, authenticity, or expected CTR.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any

from .evidence import verify_evidence

CATEGORIES = (
    "background", "subject", "text", "graphics", "lighting", "effects", "composition",
)
_HASH_RE = re.compile(r"[0-9a-f]{64}")
_ENTRY_REQUIRED = {"image_sha256", "regions", "unknown"}
_REGION_REQUIRED = {"bbox", "category", "literal_content"}
_REGION_OPTIONAL = {"inference", "unknown", "tags"}
_TAG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")


def _is_hash(value: Any) -> bool:
    return type(value) is str and _HASH_RE.fullmatch(value) is not None


def annotation_template(image_sha256: str) -> dict:
    """Return a blank entry to populate after visual review; not valid yet."""
    if not _is_hash(image_sha256):
        raise ValueError("image_sha256 must be a lowercase SHA-256 digest")
    return {"image_sha256": image_sha256, "regions": [], "unknown": []}


def _text(value: Any, name: str) -> str:
    if type(value) is not str or not value.strip():
        raise ValueError(f"{name} must be a nonempty string")
    return value.strip()


def _unknowns(value: Any, name: str) -> list[str]:
    if type(value) is not list:
        raise ValueError(f"{name} must be a list of unresolved questions or limitations")
    return [_text(item, name) for item in value]


def _tags(value: Any) -> list[str]:
    if type(value) is not list or len(value) > 12:
        raise ValueError("tags must be a list of at most 12 unique visual labels")
    if any(type(item) is not str or not 1 <= len(item) <= 48
           or not _TAG_RE.fullmatch(item) for item in value):
        raise ValueError("tags must be 1–48 character lowercase ASCII labels joined by single hyphens")
    if len(value) != len(set(value)):
        raise ValueError("tags must be unique within a region")
    return value.copy()


def _bbox(value: Any) -> list[float]:
    if type(value) is not list or len(value) != 4:
        raise ValueError("bbox must be a normalized [x,y,width,height] list")
    if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1
           for v in value):
        raise ValueError("bbox coordinates must be finite numbers in [0,1]")
    x, y, width, height = value
    if width <= 0 or height <= 0 or x + width > 1 + 1e-12 or y + height > 1 + 1e-12:
        raise ValueError("bbox must have positive area and remain within the image")
    return [float(v) for v in value]


def _source_index(records: list[dict]) -> tuple[Counter, dict[str, set[str]], list[dict], int]:
    counts: Counter = Counter()
    links: dict[str, set[str]] = {}
    failures: list[dict] = []
    failed_images = 0

    def add_image(record, location, corpus_id=None):
        if type(record) is not dict:
            raise ValueError(f"{location}: expected an image evidence object")
        evidence = record.get("image_analysis", record)
        if type(evidence) is not dict or type(evidence.get("source")) is not dict:
            raise ValueError(f"{location}: missing image_analysis.source or source")
        sha256 = evidence["source"].get("sha256")
        if not _is_hash(sha256):
            raise ValueError(f"{location}: missing valid source.sha256")
        counts[sha256] += 1
        links.setdefault(sha256, set())
        if corpus_id is not None:
            links[sha256].add(corpus_id)
        if "evidence_id" in evidence:
            if not verify_evidence(evidence):
                raise ValueError(f"{location}: invalid evidence envelope")
            links[sha256].add(evidence["evidence_id"])
        if record is not evidence and "evidence_id" in record:
            if not verify_evidence(record):
                raise ValueError(f"{location}: invalid outer evidence envelope")
            links[sha256].add(record["evidence_id"])

    for index, record in enumerate(records):
        location = f"record {index}"
        if type(record) is dict and record.get("operation") == "corpus":
            if not verify_evidence(record):
                raise ValueError(f"{location}: invalid corpus evidence envelope")
            obs = record["observations"]
            rows = obs.get("rows")
            if type(rows) is not list or type(obs.get("row_count")) is not int or obs["row_count"] != len(rows):
                raise ValueError(f"{location}: inconsistent corpus rows or row_count")
            failed = obs.get("failed_image_count", 0)
            if type(failed) is not int or failed < 0:
                raise ValueError(f"{location}: invalid corpus failed_image_count")
            candidates = obs.get("candidate_image_count", len(rows) + failed)
            if type(candidates) is not int or candidates != len(rows) + failed:
                raise ValueError(f"{location}: inconsistent corpus candidate_image_count")
            ledger = obs.get("failures", [])
            if type(ledger) is not list or any(type(item) is not dict for item in ledger):
                raise ValueError(f"{location}: invalid corpus failure ledger")
            if len(ledger) < failed:
                raise ValueError(f"{location}: corpus failures omit failed images")
            failed_images += failed
            failures.extend({"corpus_evidence_id": record["evidence_id"], "failure": item}
                            for item in ledger)
            for row_index, row in enumerate(rows):
                add_image(row, f"{location} row {row_index}", record["evidence_id"])
        else:
            add_image(record, location)
    return counts, links, failures, failed_images


def _annotation(entry: Any, links: dict[str, set[str]]) -> dict:
    if type(entry) is not dict or not _ENTRY_REQUIRED <= set(entry) <= (_ENTRY_REQUIRED | {"evidence_ids"}):
        raise ValueError("annotation requires image_sha256, regions, unknown and optional evidence_ids")
    sha256 = entry["image_sha256"]
    if not _is_hash(sha256) or sha256 not in links:
        raise ValueError("image_sha256 must match a source in the evidence input")
    if "evidence_ids" in entry:
        supplied = entry["evidence_ids"]
        if (type(supplied) is not list or any(not _is_hash(item) for item in supplied)
                or len(supplied) != len(set(supplied)) or set(supplied) != links[sha256]):
            raise ValueError("evidence_ids must exactly match the linked source evidence IDs")
    if type(entry["regions"]) is not list or not entry["regions"]:
        raise ValueError("at least one literal region observation is required")
    regions = []
    for index, region in enumerate(entry["regions"]):
        try:
            if type(region) is not dict or not _REGION_REQUIRED <= set(region) <= (
                _REGION_REQUIRED | _REGION_OPTIONAL
            ):
                raise ValueError("expected bbox, category, literal_content; optional inference, unknown and tags")
            category = region["category"]
            if category not in CATEGORIES:
                raise ValueError("category must be one of: " + ", ".join(CATEGORIES))
            item = {
                "bbox": _bbox(region["bbox"]),
                "category": category,
                "literal_content": _text(region["literal_content"], "literal_content"),
            }
            if "tags" in region:
                item["tags"] = _tags(region["tags"])
            if "inference" in region:
                item["inference"] = _text(region["inference"], "inference")
            if "unknown" in region:
                item["unknown"] = _unknowns(region["unknown"], "region unknown")
            regions.append(item)
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(f"region {index}: {exc}") from exc
    return {
        "image_sha256": sha256,
        "regions": regions,
        "unknown": _unknowns(entry["unknown"], "unknown"),
        "evidence_ids": sorted(links[sha256]),
    }


def validate_annotations(records: list[dict], annotations: list[dict]) -> dict:
    """Validate supplied visual notes and calculate unique-image coverage.

    Invalid source records raise ValueError; invalid annotations become
    per-entry errors so a partially reviewed corpus remains useful. Duplicate
    annotations cannot inflate coverage. Complete means there is at least one
    structurally valid supplied region observation for every unique image and
    no invalid entries. It does not mean that every pixel/category was examined
    or that the actual review occurred; callers must honestly inspect images.
    Category coverage is reported separately to expose evidence gaps.
    """
    if type(records) is not list or type(annotations) is not list:
        raise ValueError("records and annotations must be lists")
    counts, links, source_failures, failed_images = _source_index(records)
    accepted = {}
    invalid = []
    for index, entry in enumerate(annotations):
        sha256 = entry.get("image_sha256") if type(entry) is dict else None
        try:
            clean = _annotation(entry, links)
            if sha256 in accepted:
                raise ValueError("duplicate annotation for the same image_sha256")
            accepted[sha256] = clean
        except (ValueError, TypeError, OverflowError) as exc:
            invalid.append({
                "index": index,
                "image_sha256": sha256 if _is_hash(sha256) else None,
                "error": str(exc),
            })
    expected = len(counts)
    reviewed = len(accepted)
    category_counts = Counter(
        category
        for entry in accepted.values()
        for category in {region["category"] for region in entry["regions"]}
    )
    category_coverage = {
        category: {
            "image_count": category_counts[category],
            "coverage_percent": round(100 * category_counts[category] / expected, 2)
            if expected else 0.0,
        }
        for category in CATEGORIES
    }
    return {
        "reference_count": sum(counts.values()),
        "duplicate_reference_count": sum(counts.values()) - expected,
        "candidate_reference_count": sum(counts.values()) + failed_images,
        "failed_image_count": failed_images,
        "source_failures": source_failures,
        "expected_image_count": expected,
        "reviewed_image_count": reviewed,
        "missing_image_sha256": sorted(counts.keys() - accepted.keys()),
        "invalid_annotations": invalid,
        "coverage_percent": round(reviewed * 100 / expected, 2) if expected else 0.0,
        "complete": bool(expected and reviewed == expected and not invalid and not source_failures),
        "category_coverage": category_coverage,
        "annotations": list(accepted.values()),
        "limitations": [
            "Coverage counts distinct image hashes with supplied valid visual region notes, not computational scans, pixels or video count. Failed source images are separately reported and prevent complete coverage.",
            "The validator cannot independently confirm actual inspection or the correctness of supplied notes; inspect all images before claiming review.",
            "Complete coverage does not mean every region or category was examined; see category coverage and unknowns.",
            "Hash linkage records source identity as supplied, not authorship, reuse rights or causal performance evidence.",
        ],
    }
