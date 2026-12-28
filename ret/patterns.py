"""Deterministic, descriptive grouping of measured thumbnail pixels."""
from __future__ import annotations

import colorsys
import math
import re
from collections import Counter
from statistics import median

import numpy as np

from .evidence import verify_evidence

_SHA = re.compile(r"[0-9a-f]{64}")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_TONES = ("brightness_mean_luma", "contrast_luma_stddev",
          "saturation_hsv_mean", "edge_strength_mean")
_HUES = ("red", "orange", "yellow", "green", "cyan", "blue", "violet", "magenta")
_COLORS = _HUES + ("neutral_dark", "neutral_mid", "neutral_light")
_LIMITS = [
    "Groups are heuristic numerical pixel families, not recognized art styles, authors, subjects, emotions or semantic composition.",
    "No OCR, human visual inspection, CTR, or causal attribution is performed.",
    "The chosen feature set, equal block weights, requested group count, and supplied corpus determine the result; clusters can change with the sample.",
    "Exact SHA-256 duplicates are counted once. Re-encodes, crops or similar designs may still receive different hashes.",
    "Representatives minimize within-group feature distance to its centroid, not aesthetic quality or audience performance.",
    "Unusual distances and small groups are descriptive flags, not defects or invalid images.",
]


def _unit(value, name):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or value < 0 or value > 1):
        raise ValueError(f"{name} must be a finite number in [0,1]")
    return float(value)


def _palette(items):
    if not isinstance(items, list) or not items:
        raise ValueError("palette must have at least one measured color")
    bins = np.zeros(len(_COLORS))
    share_total = 0.0
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("hex"), str) or not _HEX.fullmatch(item["hex"]):
            raise ValueError("palette entries require #RRGGBB hex")
        share = _unit(item.get("share"), "palette share")
        share_total += share
        rgb = tuple(int(item["hex"][i:i+2], 16) / 255 for i in (1, 3, 5))
        hue, sat, value = colorsys.rgb_to_hsv(*rgb)
        # Interpolate hue between circular bins, allocating desaturated
        # components to neutral brightness bins rather than arbitrary hue.
        hue_index = hue * len(_HUES)
        left = int(hue_index) % len(_HUES)
        frac = hue_index - int(hue_index)
        bins[left] += share * sat * (1 - frac)
        bins[(left + 1) % len(_HUES)] += share * sat * frac
        neutral = 8 + (0 if value < 1/3 else 1 if value < 2/3 else 2)
        bins[neutral] += share * (1-sat)
    if not 0.99 <= share_total <= 1.01:
        raise ValueError("palette shares must sum to approximately 1")
    return bins / share_total


def _spatial(regions):
    if not isinstance(regions, list) or not regions:
        raise ValueError("grid_regions must include measured luma and edge values")
    valid = []
    for region in regions:
        bounds = region.get("bounds_normalized")
        if not isinstance(bounds, list) or len(bounds) != 4:
            raise ValueError("grid region requires four normalized bounds")
        x0, y0, x1, y1 = [_unit(v, "grid bound") for v in bounds]
        if x0 >= x1 or y0 >= y1:
            raise ValueError("grid bounds must have positive area")
        luma = _unit(region.get("mean_luma"), "grid luma")
        edge = _unit(region.get("mean_edge_strength"), "grid edge")
        valid.append((x0, y0, x1, y1, luma, edge))
    luma, edges = [], []
    for row in range(3):
        for col in range(3):
            x, y = (col+0.5)/3, (row+0.5)/3
            covering = [r for r in valid if r[0] <= x < r[2] and r[1] <= y < r[3]]
            if len(covering) != 1:
                raise ValueError("grid regions must cover each canonical cell center exactly once")
            luma.append(covering[0][4])
            edges.append(covering[0][5])
    return np.array(luma + edges)


def _vector(record):
    if not isinstance(record, dict):
        raise ValueError("image result must be a mapping")
    source, obs = record["source"], record["observations"]
    if not isinstance(source, dict) or not isinstance(obs, dict):
        raise ValueError("source and observations are required mappings")
    sha = source.get("sha256")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ValueError("image source requires a lowercase SHA-256 digest")
    tone = np.array([_unit(obs.get(field), field) for field in _TONES])
    palette = _palette(obs.get("palette"))
    spatial = _spatial(obs.get("grid_regions"))
    raw = np.concatenate((tone, palette, spatial))
    # Equalize each feature block's maximum coordinate contribution. The
    # palette is a probability distribution; sqrt(2) normalizes its diameter.
    weights = np.concatenate((np.full(4, 1/math.sqrt(4)),
                              np.full(len(_COLORS), 1/math.sqrt(2)),
                              np.full(18, 1/math.sqrt(18))))
    return sha, raw, raw * weights


def _expand(record):
    if not isinstance(record, dict):
        raise ValueError("record must be a mapping")
    if "evidence_id" in record and not verify_evidence(record):
        raise ValueError("evidence integrity verification failed")
    if record.get("operation") == "corpus":
        rows = record["observations"]["rows"]
    elif "rows" in record:
        rows = record["rows"]
    elif "image_analysis" in record:
        return [record["image_analysis"]]
    elif record.get("operation") in ("inspect", None):
        return [record]
    else:
        raise ValueError("record must be corpus or inspect evidence")
    if not isinstance(rows, list):
        raise ValueError("corpus rows must be a list")
    # Missing row/image analysis is reported by the per-image validator.
    return [r.get("image_analysis") if isinstance(r, dict) else None for r in rows]


def _partition(points, k):
    """Farthest-first initialization plus deterministic Lloyd iterations."""
    global_mean = points.mean(axis=0)
    first = int(np.argmin(((points-global_mean)**2).sum(axis=1)))
    centers = [points[first].copy()]
    distances = ((points-centers[0])**2).sum(axis=1)
    while len(centers) < k:
        index = int(np.argmax(distances))
        if distances[index] <= 0:
            break
        centers.append(points[index].copy())
        distances = np.minimum(distances, ((points-centers[-1])**2).sum(axis=1))
    centers = np.array(centers)
    labels = None
    converged = False
    for step in range(1, 101):
        d2 = ((points[:, None, :] - centers[None, :, :])**2).sum(axis=2)
        assigned = d2.argmin(axis=1)
        if labels is not None and np.array_equal(assigned, labels):
            converged = True
            break
        labels = assigned
        active = sorted(set(int(i) for i in assigned))
        centers = np.array([points[assigned == i].mean(axis=0) for i in active])
        if len(active) != d2.shape[1]:
            labels = None
    # Reassign after the final update; omit any empty groups.
    assigned = ((points[:, None, :] - centers[None, :, :])**2).sum(axis=2).argmin(axis=1)
    return assigned, centers, step, converged


def _summarize(raw):
    names = list(_TONES)
    summary = {
        name: {"median": float(np.median(raw[:, i])),
               "min": float(raw[:, i].min()), "max": float(raw[:, i].max())}
        for i, name in enumerate(names)
    }
    offset = len(names)
    palette = raw[:, offset:offset+len(_COLORS)].mean(axis=0)
    offset += len(_COLORS)
    summary["palette_bin_mean_shares"] = {key: float(val) for key, val in zip(_COLORS, palette)}
    summary["dominant_palette_bin"] = _COLORS[int(np.argmax(palette))]
    summary["grid_luma_mean"] = [float(x) for x in raw[:, offset:offset+9].mean(axis=0)]
    summary["grid_edge_mean"] = [float(x) for x in raw[:, offset+9:offset+18].mean(axis=0)]
    return summary


def discover_patterns(records: list[dict], groups: int = 5) -> dict:
    """Discover measured style families from existing images, without AI or network.

    Input order does not affect valid clusters: SHA order fixes all ties.
    Invalid records and conflicting measurements for one SHA are made visible.
    """
    if type(groups) is not int or not 3 <= groups <= 8:
        raise ValueError("groups must be an integer from 3 to 8")
    if not isinstance(records, list):
        raise ValueError("records must be a list")
    entries = {}
    counts = Counter()
    conflicts = set()
    failures = []
    total_images = 0
    for i, record in enumerate(records):
        try:
            images = _expand(record)
        except (KeyError, TypeError, ValueError) as exc:
            failures.append({"record_index": i, "error": str(exc)})
            continue
        for j, image in enumerate(images):
            total_images += 1
            try:
                sha, raw, point = _vector(image)
                counts[sha] += 1
                if sha in entries:
                    if not np.array_equal(entries[sha][0], raw):
                        conflicts.add(sha)
                else:
                    entries[sha] = (raw, point)
            except (KeyError, TypeError, ValueError, AttributeError, OverflowError) as exc:
                failures.append({"record_index": i, "image_index": j, "error": str(exc)})
    for sha in sorted(conflicts):
        entries.pop(sha)
        failures.append({"sha256": sha, "error": "conflicting measurements for identical SHA; excluded"})
    ids = sorted(entries)
    result = {
        "requested_groups": groups, "actual_groups": 0, "input_record_count": len(records),
        "expanded_image_count": total_images, "unique_image_count": len(ids),
        "duplicate_image_count": sum(max(0, counts[sha]-1) for sha in ids),
        "conflicting_sha_count": len(conflicts), "failures": failures,
        "groups": [], "outliers": [],
        "limitations": list(_LIMITS),
        "method": {
            "algorithm": "Deterministic farthest-first initialization + Lloyd k-means",
            "feature_blocks": ["four global tonal metrics", "circular hue/neutral palette distribution",
                               "3x3 luma and edge distribution"],
            "distance": "Euclidean distance with block diameter normalization; no data-dependent standardization",
            "outlier_rule": "Within groups of at least 5: distance > median + max(3*1.4826*MAD, 0.01).",
        },
    }
    if not ids:
        result["limitations"].append("No eligible images were available for grouping.")
        return result
    raw = np.array([entries[sha][0] for sha in ids])
    points = np.array([entries[sha][1] for sha in ids])
    distinct = len(np.unique(points, axis=0))
    labels, centers, steps, converged = _partition(points, min(groups, distinct))
    result["method"]["iterations"] = steps
    result["method"]["converged"] = converged
    result["distinct_feature_vector_count"] = distinct
    active = sorted(set(int(label) for label in labels),
                    key=lambda label: min(ids[i] for i in np.where(labels == label)[0]))
    for group_index, label in enumerate(active, start=1):
        indices = np.where(labels == label)[0]
        # Final centroid is recomputed from the actually assigned members,
        # including when an iteration cap is reached.
        center = points[indices].mean(axis=0)
        distances = np.linalg.norm(points[indices] - center, axis=1)
        ranked = sorted(zip(indices.tolist(), distances.tolist()), key=lambda item: (item[1], ids[item[0]]))
        population = len(indices)
        med = median(distances.tolist())
        mad = median(abs(float(d) - med) for d in distances)
        threshold = med + max(3*1.4826*mad, 0.01)
        group_id = f"family-{group_index:02d}"
        group = {
            "group_id": group_id,
            "population": population,
            "population_share": population / len(ids),
            "representative_sha256": [ids[i] for i, _ in ranked[:3]],
            "member_sha256": sorted(ids[i] for i in indices),
            "feature_summary": _summarize(raw[indices]),
            "small_group": population < 5,
            "distance_to_centroid": {"median": float(med), "max": float(distances.max())},
            "outlier_threshold": float(threshold) if population >= 5 else None,
            "outlier_sha256": [],
        }
        if population >= 5:
            for i, distance in ranked:
                if distance > threshold:
                    result["outliers"].append({"sha256": ids[i], "group_id": group_id,
                                               "distance": distance, "threshold": float(threshold)})
                    group["outlier_sha256"].append(ids[i])
        result["groups"].append(group)
    result["actual_groups"] = len(result["groups"])
    if result["actual_groups"] < groups:
        result["limitations"].append("Fewer distinct nonempty numerical groups were available than requested.")
    if not converged:
        result["limitations"].append("Iteration cap was reached; reported groups may not be locally stable.")
    result["outliers"].sort(key=lambda item: item["sha256"])
    return result
