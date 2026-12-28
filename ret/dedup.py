"""Exact-content grouping and approximate visual similarity candidates."""
from __future__ import annotations

from collections import defaultdict
import re

from .evidence import verify_evidence
from .metrics import PERCEPTUAL_VERSION

_MAX_INPUTS = 1000
_MAX_EDGE_EXEMPLARS = 2000
_SHA = re.compile(r"[0-9a-f]{64}")
_HASH = re.compile(r"[0-9a-f]{16}")
_ASPECT_DELTA = 0.08
_BRIGHTNESS_DELTA = 0.12
_SATURATION_DELTA = 0.15


def _unit(value):
    return type(value) in (int, float) and 0 <= value <= 1


def _extract(record, source, obs, index, image):
    if not isinstance(source, dict) or not isinstance(obs, dict):
        raise ValueError("Missing image analysis source or observations")
    digest = source.get("sha256")
    w, h = source.get("width"), source.get("height")
    if not isinstance(digest, str) or not _SHA.fullmatch(digest):
        raise ValueError("Image source SHA-256 is invalid")
    if type(w) is not int or type(h) is not int or w < 1 or h < 1 or w * h > 40_000_000:
        raise ValueError("Image source dimensions are invalid")
    if not isinstance(image, str) or not image:
        raise ValueError("Image label is missing")
    ref = {
        "evidence_id": record["evidence_id"], "row_index": index,
        "image": image, "sha256": digest, "width": w, "height": h,
    }
    sig = obs.get("perceptual_signature")
    status = "missing_or_incompatible"
    value = None
    if isinstance(sig, dict) and sig.get("version") == PERCEPTUAL_VERSION:
        dh, ph = sig.get("dhash_64"), sig.get("phash_64")
        deviation, low = sig.get("grayscale_stddev"), sig.get("low_information")
        brightness, saturation = obs.get("brightness_mean_luma"), obs.get("saturation_hsv_mean")
        if (isinstance(dh, str) and _HASH.fullmatch(dh)
                and isinstance(ph, str) and _HASH.fullmatch(ph) and int(ph, 16) < 2**63
                and _unit(deviation) and type(low) is bool and low == (deviation < .02)
                and _unit(brightness) and _unit(saturation)):
            status = "low_information" if low else "usable"
            value = (int(dh, 16), int(ph, 16), w, h, brightness, saturation, low)
        else:
            status = "malformed"
    ref["signature_status"] = status
    return ref, value


def cluster_duplicates(records: list[dict], dhash_threshold=8, phash_threshold=10) -> dict:
    """Return exact-byte claim groups and review-only perceptual candidates.

    Evidence IDs are verified for record integrity; original bytes are not read.
    Near-duplicate clusters are graph components, not all-pairs equivalence.
    """
    for value, name, maxval in ((dhash_threshold, "dhash_threshold", 64), (phash_threshold, "phash_threshold", 63)):
        if type(value) is not int or not 0 <= value <= maxval:
            raise ValueError(f"{name} must be an integer between 0 and {maxval}")
    if type(records) is not list or not 1 <= len(records) <= _MAX_INPUTS:
        raise ValueError("Provide 1 through 1000 inspect or corpus evidence records")
    grouped = defaultdict(list)
    seen = set()
    statuses = defaultdict(int)
    occurrence_count = 0
    corpus_failed_images = 0
    corpus_failure_entries = 0
    for record in records:
        if not verify_evidence(record) or record["operation"] not in {"inspect", "corpus"}:
            raise ValueError("Expected digest-verified inspect or corpus evidence")
        if record["evidence_id"] in seen:
            raise ValueError("Repeated evidence ID would inflate occurrence coverage")
        seen.add(record["evidence_id"])
        if record["operation"] == "inspect":
            rows = [(record["source"], record["observations"], None, record["source"].get("filename"))]
        else:
            observed = record["observations"]
            raw_rows = observed.get("rows")
            if not isinstance(raw_rows, list):
                raise ValueError("Corpus evidence rows are missing")
            failures = observed.get("failed_image_count", 0)
            if type(failures) is not int or not 0 <= failures <= _MAX_INPUTS:
                raise ValueError("Corpus failed_image_count is invalid")
            corpus_failed_images += failures
            failure_rows = observed.get("failures", [])
            if not isinstance(failure_rows, list):
                raise ValueError("Corpus failures are malformed")
            corpus_failure_entries += len(failure_rows)
            if occurrence_count + len(raw_rows) + corpus_failed_images > _MAX_INPUTS:
                raise ValueError("At most 1000 source occurrences are supported")
            if "candidate_image_count" in observed:
                claimed = observed["candidate_image_count"]
                if type(claimed) is not int or claimed != len(raw_rows) + failures:
                    raise ValueError("Corpus successful and failed image counts do not reconcile")
            rows = []
            for i, row in enumerate(raw_rows):
                if not isinstance(row, dict) or not isinstance(row.get("image_analysis"), dict):
                    raise ValueError("Malformed corpus image analysis")
                analysis = row["image_analysis"]
                rows.append((analysis.get("source"), analysis.get("observations"), i, row.get("image")))
        if occurrence_count + len(rows) + corpus_failed_images > _MAX_INPUTS:
            raise ValueError("At most 1000 source occurrences are supported")
        occurrence_count += len(rows)
        for source, obs, index, image in rows:
            ref, value = _extract(record, source, obs, index, image)
            grouped[ref["sha256"]].append((ref, value))
            statuses[ref["signature_status"]] += 1
    if not occurrence_count:
        raise ValueError("No successful image occurrences available for comparison")

    exact = []
    conflicts = []
    representatives = {}
    for digest in sorted(grouped):
        group = sorted(grouped[digest], key=lambda pair: (pair[0]["evidence_id"], pair[0]["row_index"] if pair[0]["row_index"] is not None else -1))
        occurrences = [ref for ref, _ in group]
        if len(occurrences) > 1:
            exact.append({"sha256": digest, "occurrences": occurrences,
                          "reason": "Identical declared source SHA-256, not a visual identity claim"})
        values = {value for _, value in group if value is not None}
        dimensions = {(ref["width"], ref["height"]) for ref, _ in group}
        if len(values) > 1 or len(dimensions) > 1:
            conflicts.append({"sha256": digest, "occurrences": occurrences,
                              "reason": "Evidence disagrees about metrics or dimensions for one declared content digest"})
        elif values:
            value = next(iter(values))
            if not value[-1]:
                ref = next(ref for ref, sig in group if sig == value)
                representatives[digest] = (ref, value)

    parent = {key: key for key in representatives}
    pair_counts = {key: 0 for key in representatives}
    def find(key):
        while parent[key] != key:
            parent[key] = parent[parent[key]]
            key = parent[key]
        return key

    def union(left, right):
        a, b = sorted((find(left), find(right)))
        if a != b:
            parent[b] = a
            pair_counts[a] += pair_counts[b]
        pair_counts[a] += 1

    keys = list(representatives)
    edges = []
    matched_pairs = 0
    for i, a in enumerate(keys):
        _, (dh1, ph1, w1, h1, luma1, sat1, _) = representatives[a]
        for b in keys[i+1:]:
            _, (dh2, ph2, w2, h2, luma2, sat2, _) = representatives[b]
            dh = (dh1 ^ dh2).bit_count()
            ph = (ph1 ^ ph2).bit_count()
            r1, r2 = w1 / h1, w2 / h2
            aspect = abs(r1-r2) / max(r1, r2)
            brightness = abs(luma1-luma2)
            saturation = abs(sat1-sat2)
            if not (dh <= dhash_threshold and ph <= phash_threshold and aspect <= _ASPECT_DELTA
                    and brightness <= _BRIGHTNESS_DELTA and saturation <= _SATURATION_DELTA):
                continue
            union(a, b)
            matched_pairs += 1
            if len(edges) < _MAX_EDGE_EXEMPLARS:
                edges.append({
                    "left_sha256": a, "right_sha256": b, "dhash_distance": dh, "phash_distance": ph,
                    "aspect_relative_difference": round(aspect, 6), "brightness_difference": round(brightness, 6),
                    "saturation_difference": round(saturation, 6),
                    "reason": "Both perceptual hash distances and aspect, brightness, saturation guards pass; inspect side by side",
                })
    components = defaultdict(list)
    for key in keys:
        components[find(key)].append(key)
    groups = []
    for root, members in sorted(components.items()):
        if len(members) > 1:
            groups.append({
                "representative_sha256": members[0],
                "member_sha256s": members,
                "representative_occurrences": [representatives[d][0] for d in members],
                "direct_candidate_pair_count": pair_counts[root],
                "reason": "Connected by candidate links; not necessarily all-pairs similar",
            })

    return {
        "signature_version": PERCEPTUAL_VERSION,
        "thresholds": {"dhash_hamming": dhash_threshold, "phash_hamming": phash_threshold,
                       "aspect_relative_difference": _ASPECT_DELTA, "brightness_difference": _BRIGHTNESS_DELTA,
                       "saturation_difference": _SATURATION_DELTA},
        "coverage": {
            "evidence_record_count": len(records), "image_occurrence_count": occurrence_count,
            "reported_failed_source_images": corpus_failed_images,
            "reported_corpus_failure_entries": corpus_failure_entries,
            "distinct_declared_source_sha256_count": len(grouped), "comparable_content_count": len(keys),
            "signature_status_counts": dict(sorted(statuses.items())),
            "all_occurrences_have_usable_signatures": statuses["usable"] == occurrence_count and not conflicts,
            "all_source_occurrences_available": not corpus_failed_images and not corpus_failure_entries,
            "evaluated_content_pairs": len(keys) * (len(keys)-1) // 2,
            "candidate_pair_count": matched_pairs, "returned_pair_count": len(edges),
            "omitted_pair_exemplars": matched_pairs-len(edges),
        },
        "exact_duplicate_groups": exact, "signature_conflicts": conflicts,
        "unusable_signature_occurrences": [ref for digest in sorted(grouped) for ref, _ in grouped[digest] if ref["signature_status"] != "usable"],
        "near_duplicate_candidate_clusters": groups, "candidate_pair_exemplars": edges,
        "limitations": [
            "Evidence digests establish unchanged JSON records, not proof that original image bytes were independently re-read.",
            "Exact grouping compares declared SHA-256 content identities; every occurrence remains intact.",
            "Versioned grayscale dHash and DCT pHash are heuristic visual fingerprints, not identity or artwork similarity proof.",
            "Low-information, missing, incompatible, conflicting or malformed signatures are not used for candidate links.",
            "Similar palettes or layouts can yield false positives; crops, overlays, transformations and changes can yield false negatives.",
            "Connected clusters may contain members without a direct pairwise match; inspect originals and do not automatically drop any.",
            "Pair exemplar output is bounded; all eligible pair counts and connected cluster memberships are still computed.",
        ],
    }
