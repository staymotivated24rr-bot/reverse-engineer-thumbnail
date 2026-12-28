"""Pairwise, descriptive comparisons of verified inspect evidence."""
from __future__ import annotations

import math
import re

from .evidence import make_evidence, verify_evidence

_MEASURES = {
    "brightness_mean_luma": "Mean decoded luma",
    "contrast_luma_stddev": "Global luma standard deviation",
    "saturation_hsv_mean": "Mean HSV saturation",
    "edge_strength_mean": "Mean local luma difference",
}
_HASH = re.compile(r"[0-9a-f]{64}")
_HEX = re.compile(r"#[0-9a-fA-F]{6}")


def _unit(value, field):
    if type(value) not in (int, float) or not 0 <= value <= 1 or not math.isfinite(value):
        raise ValueError(f"{field} must be a finite number in [0, 1]")
    return value


def _positive(value, field):
    if type(value) is not int or value <= 0:
        raise ValueError(f"{field} must be a positive integer")
    return value


def _input(record, name):
    if not verify_evidence(record) or record["operation"] != "inspect":
        raise ValueError(f"{name} must be an intact inspect evidence record")
    source, obs = record["source"], record["observations"]
    try:
        if type(source["filename"]) is not str or not source["filename"]:
            raise ValueError("source.filename must be nonempty")
        if type(source["sha256"]) is not str or not _HASH.fullmatch(source["sha256"]):
            raise ValueError("source.sha256 must be a SHA-256 hex digest")
        for field in ("byte_size", "width", "height"):
            _positive(source[field], "source." + field)
        if source["width"] * source["height"] > 40_000_000:
            raise ValueError("source image dimensions exceed inspect limit")
        for field in ("sample_width", "sample_height"):
            _positive(obs[field], field)
        if obs["sample_width"] > min(640, source["width"]) or obs["sample_height"] > min(640, source["height"]):
            raise ValueError("sample dimensions exceed inspect limits")
        for field in _MEASURES:
            _unit(obs[field], field)
        palette = obs["palette"]
        if type(palette) is not list or not 1 <= len(palette) <= 5:
            raise ValueError("palette must contain 1 to 5 measured colors")
        for entry in palette:
            if type(entry) is not dict or type(entry.get("hex")) is not str or not _HEX.fullmatch(entry["hex"]):
                raise ValueError("palette colors must be RGB hex values")
            _unit(entry["share"], "palette share")
        if abs(sum(x["share"] for x in palette) - 1) > 0.00001:
            raise ValueError("palette shares must sum to 1, within rounding tolerance")
        grid = obs["grid_regions"]
        if type(grid) is not list or not 1 <= len(grid) <= 9:
            raise ValueError("grid_regions must contain 1 to 9 measured regions")
        cells = set()
        for cell in grid:
            row, column = cell["row"], cell["column"]
            if type(row) is not int or type(column) is not int or not 0 <= row <= 2 or not 0 <= column <= 2:
                raise ValueError("grid coordinates must be integers in [0, 2]")
            if (row, column) in cells:
                raise ValueError("duplicate grid coordinate")
            cells.add((row, column))
            for field in ("mean_luma", "mean_edge_strength"):
                _unit(cell[field], "grid." + field)
        focal = obs["focal_edge_proxy"]
        if focal is not None:
            row, column = focal["row"], focal["column"]
            if type(row) is not int or type(column) is not int or (row, column) not in cells:
                raise ValueError("focal grid proxy must refer to an existing region")
            _unit(focal["mean_edge_strength"], "focal_edge_proxy.mean_edge_strength")
    except (KeyError, TypeError, AttributeError) as exc:
        raise ValueError(f"{name} has incomplete or malformed inspect observations") from exc
    return source, obs


def _delta(a, b):
    delta = round(b - a, 6)
    return {
        "a": a, "b": b, "b_minus_a": delta,
        "direction": "higher_in_b" if delta > 0 else "lower_in_b" if delta < 0 else "equal_at_reported_precision",
    }


def _ref(record):
    src = record["source"]
    return {
        "evidence_id": record["evidence_id"], "filename": src["filename"],
        "image_sha256": src["sha256"],
        "image_dimensions": [src["width"], src["height"]],
    }


def _grid(obs):
    return {(cell["row"], cell["column"]): cell for cell in obs["grid_regions"]}


def compare_records(a: dict, b: dict) -> dict:
    """Return signed derived evidence, comparing B to A without predicting performance."""
    sa, oa = _input(a, "A")
    sb, ob = _input(b, "B")
    ga, gb = _grid(oa), _grid(ob)
    # A cell from reduced grids (for tiny images) may not cover the same
    # normalized area. Don't report a numerical difference for those layouts.
    same_grid = set(ga) == set(gb)
    region_deltas = [
        {
            "row": row, "column": column,
            "mean_luma": _delta(ga[(row, column)]["mean_luma"], gb[(row, column)]["mean_luma"]),
            "mean_edge_strength": _delta(ga[(row, column)]["mean_edge_strength"], gb[(row, column)]["mean_edge_strength"]),
        }
        for row, column in sorted(ga)
    ] if same_grid else []
    observations = {
        "measurement_differences": {
            field: {"meaning": label, **_delta(oa[field], ob[field])}
            for field, label in _MEASURES.items()
        },
        "dimensions": {
            "a": [sa["width"], sa["height"]],
            "b": [sb["width"], sb["height"]],
            "aspect_ratio": _delta(round(sa["width"] / sa["height"], 6), round(sb["width"] / sb["height"], 6)),
            "sample_a": [oa["sample_width"], oa["sample_height"]],
            "sample_b": [ob["sample_width"], ob["sample_height"]],
        },
        "palettes": {
            "a": oa["palette"], "b": ob["palette"],
            "interpretation": "Independent quantized color clusters, not matching color identities or perceptual distance.",
        },
        "spatial_structure": {
            "grid_deltas_available": same_grid,
            "grid_deltas": region_deltas,
            "focal_edge_proxy_a": oa["focal_edge_proxy"],
            "focal_edge_proxy_b": ob["focal_edge_proxy"],
            "interpretation": "Normalized grid luma structure is not object composition, subject identity or attention.",
        },
        "integrity": {
            "parent_digests_valid": True,
            "same_image_bytes_by_recorded_sha256": sa["sha256"] == sb["sha256"],
            "same_recorded_pixel_measurements": oa == ob,
            "source_files_reopened": False,
        },
    }
    limits = [
        "Comparisons are derived from supplied inspect records only; source image bytes have not been reopened.",
        "Matching recorded digests do not establish source attribution, ownership or factual accuracy. Evidence digests are not digital signatures.",
        "Reported numeric differences are descriptive, not calibrated perceptual similarity or statistical significance.",
        "Pixel comparisons cannot determine visual style, typography, subject identity, emotional reaction or CTR; visual inspection and audience tests are needed.",
        "Different resolutions, compression, color profiles and crop/aspect ratios can affect pixel metrics and normalized grid comparisons.",
    ]
    if not same_grid:
        limits.append("The grid layouts differ; per-cell differences were omitted.")
    limits.extend(dict.fromkeys(a["limitations"] + b["limitations"]))
    return make_evidence("compare", {"a": _ref(a), "b": _ref(b)}, observations, list(dict.fromkeys(limits)), [a["evidence_id"], b["evidence_id"]])
