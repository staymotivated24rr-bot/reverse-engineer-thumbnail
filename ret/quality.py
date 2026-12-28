"""Measured candidate QA; never claims artistic quality, semantics, or CTR."""
from __future__ import annotations

import math
import re
from pathlib import Path, PureWindowsPath

import numpy as np

from .evidence import verify_evidence
from .metrics import analyze_image
from .patterns import discover_patterns, _vector, _TONES, _COLORS

_DIMENSIONS = (1280, 720)
_ACCEPTED_DIMENSIONS = (_DIMENSIONS, (3840, 2160))
# Conservative project delivery target, not a statement of current platform limits.
_MAX_DELIVERY_BYTES = 2 * 1024 * 1024
_SHA = re.compile(r"[0-9a-f]{64}")
_PREVIEW_WIDTHS = (320, 160)
_BADGE_RECT = (1080, 640, 1280, 720)
_LIMITATIONS = [
    "Technical checks and numerical family distances do not assess artistic quality, identity, licensing, title accuracy, originality beyond exact hashes, or CTR.",
    "A matching evidence digest establishes integrity of recorded claims, not their truth or provenance.",
    "Only supplied reference hashes are tested. A crop, re-encode, trace, perceptual copy or unsupplied reference can evade exact-byte detection.",
    "Pixel-family distances are descriptive; a candidate can be good while outside a group's range, or unsuitable while numerically close.",
    "Preview dimensions and declared text rectangles do not prove legibility or actual rendered text content.",
    "The 2 MiB byte target and lower-right badge box are conservative project checks, not verified platform requirements.",
    "Decoded 3840x2160 dimensions do not prove native artwork, independently rendered detail, or that an image was never upscaled.",
]


def _is_sha(value):
    return isinstance(value, str) and _SHA.fullmatch(value) is not None


def _check(name, status, detail, **data):
    return {"check": name, "status": status, "detail": detail, **data}


def _local(path):
    raw = str(path)
    if raw.startswith(("//", "\\\\")) or PureWindowsPath(raw).drive.startswith("\\\\"):
        raise ValueError("network/UNC candidate paths are not allowed")
    resolved = Path(path).resolve(strict=True)
    if str(resolved).startswith(("//", "\\\\")):
        raise ValueError("candidate path resolves to network/UNC location")
    return resolved


def _references(records):
    """Extract exact source identities plus one selected family evidence set."""
    if not isinstance(records, list):
        raise ValueError("records must be a list of verified evidence envelopes")
    identities = {}
    raw_records = []
    summary_sets = []
    sources = []

    def add(sha, eid):
        if _is_sha(sha):
            identities.setdefault(sha, set()).add(eid)

    for i, record in enumerate(records):
        if not verify_evidence(record):
            raise ValueError(f"invalid reference evidence digest at record {i}")
        operation, eid = record["operation"], record["evidence_id"]
        obs = record["observations"]
        sources.append({"operation": operation, "evidence_id": eid})
        if operation == "inspect":
            add(record["source"].get("sha256"), eid)
            raw_records.append(record)
        elif operation == "corpus":
            raw_records.append(record)
            rows = obs.get("rows", [])
            if isinstance(rows, list):
                for row in rows:
                    if isinstance(row, dict) and isinstance(row.get("image_analysis"), dict):
                        image_source = row["image_analysis"].get("source")
                        if isinstance(image_source, dict):
                            add(image_source.get("sha256"), eid)
        elif operation == "brief":
            for entry in obs.get("sources", []):
                if isinstance(entry, dict) and isinstance(entry.get("source"), dict):
                    add(entry["source"].get("sha256"), eid)
            if isinstance(obs.get("pattern_groups"), list) and obs["pattern_groups"]:
                summary_sets.append((eid, "brief", obs["pattern_groups"]))
        elif operation == "patterns":
            if isinstance(obs.get("groups"), list) and obs["groups"]:
                summary_sets.append((eid, "patterns", obs["groups"]))
        if operation in ("brief", "patterns"):
            groups = obs.get("pattern_groups" if operation == "brief" else "groups", [])
            if isinstance(groups, list):
                for group in groups:
                    if isinstance(group, dict) and isinstance(group.get("member_sha256"), list):
                        for sha in group["member_sha256"]:
                            add(sha, eid)
    # Prefer a supplied brief because it captures the intended families. For
    # multiple sets, deterministic evidence-ID order avoids arbitrary input order.
    summary_sets.sort(key=lambda item: (item[1] != "brief", item[0]))
    selected = summary_sets[0] if summary_sets else None
    return identities, raw_records, selected, sources, len(summary_sets)


def _unit(value):
    if (type(value) not in (int, float) or not math.isfinite(value)
            or not 0 <= value <= 1):
        raise ValueError("style feature must be a finite number in [0,1]")
    return float(value)


def _family_distances(raw, group):
    if not isinstance(group, dict) or not isinstance(group.get("group_id"), str):
        raise ValueError("style group requires a string ID")
    members = group.get("member_sha256")
    if not isinstance(members, list) or not members or any(not _is_sha(s) for s in members):
        raise ValueError("style group requires member SHA-256 identities")
    population = group.get("population")
    if type(population) is not int or population != len(set(members)) or population != len(members):
        raise ValueError("style group population must equal unique member count")
    fs = group["feature_summary"]
    tonal = {}
    for i, field in enumerate(_TONES):
        item = fs[field]
        lo, med, hi = [_unit(item[key]) for key in ("min", "median", "max")]
        if not lo <= med <= hi:
            raise ValueError("structurally invalid feature distribution")
        value = float(raw[i])
        tonal[field] = {"candidate": value, "family_median": med,
                        "family_min": lo, "family_max": hi,
                        "absolute_difference_from_median": abs(value-med),
                        "outside_observed_range_by": max(lo-value, value-hi, 0.0)}
    palette = np.array([_unit(fs["palette_bin_mean_shares"][key]) for key in _COLORS])
    if not 0.99 <= palette.sum() <= 1.01:
        raise ValueError("family palette bin shares must sum to about 1")
    candidate_palette = raw[4:4+len(_COLORS)]
    grid_luma = np.array([_unit(v) for v in fs["grid_luma_mean"]])
    grid_edge = np.array([_unit(v) for v in fs["grid_edge_mean"]])
    if grid_luma.shape != (9,) or grid_edge.shape != (9,):
        raise ValueError("family requires nine luma and edge grid means")
    candidate_luma, candidate_edge = raw[-18:-9], raw[-9:]
    palette_diff = candidate_palette-palette
    luma_diff = candidate_luma-grid_luma
    edge_diff = candidate_edge-grid_edge
    tone_diff = [data["absolute_difference_from_median"] for data in tonal.values()]
    distance = math.sqrt(sum(d*d for d in tone_diff)/4 +
                         float((palette_diff**2).sum())/2 +
                         float((luma_diff**2).sum() + (edge_diff**2).sum())/18)
    return {
        "group_id": group["group_id"], "population": population,
        "member_sha256": list(members), "representative_sha256": group.get("representative_sha256", []),
        "sample_status": "descriptive small sample" if population < 3 else "descriptive comparison available",
        "global_tone_differences": tonal,
        "palette_total_variation_distance": 0.5*float(np.abs(palette_diff).sum()),
        "palette_bin_differences": {k: float(v) for k,v in zip(_COLORS,palette_diff)},
        "grid_luma_mean_absolute_difference": float(np.abs(luma_diff).mean()),
        "grid_edge_mean_absolute_difference": float(np.abs(edge_diff).mean()),
        "grid_luma_cell_differences": luma_diff.tolist(),
        "grid_edge_cell_differences": edge_diff.tolist(),
        "combined_numeric_distance": distance,
    }


def _bounds(value, width, height):
    if (not isinstance(value, list) or len(value) != 4
            or any(type(v) not in (int, float) or not math.isfinite(v) for v in value)):
        return False
    x0,y0,x1,y1 = value
    return 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height


def _overlap(a,b):
    return min(a[2],b[2]) > max(a[0],b[0]) and min(a[3],b[3]) > max(a[1],b[1])


def review_candidate(path, records: list[dict], render_record: dict | None = None) -> dict:
    """Inspect one local output, compare to evidence and report measurable QA only."""
    known, raw_records, selected, sources, summary_count = _references(records)
    local_path = _local(path)
    candidate = analyze_image(local_path)
    source, observations = candidate["source"], candidate["observations"]
    sha = source["sha256"]
    known_refs = sorted(known.get(sha, set()))
    width, height = source["width"], source["height"]
    byte_size = source["byte_size"]
    checks = [
        _check("decoded_dimensions", "pass" if (width,height) in _ACCEPTED_DIMENSIONS else "fail",
               "Expected decoded 1280x720 draft or 3840x2160 high-resolution dimensions; source resolution not inferred",
               actual=[width,height], accepted=[list(size) for size in _ACCEPTED_DIMENSIONS],
               resolution_class="draft_720p" if (width,height)==_DIMENSIONS else "high_resolution_2160p" if (width,height)==(3840,2160) else "unsupported"),
        _check("decoded_format", "pass" if source["format"]=="JPEG" else "fail",
               "Expected actual decoded JPEG format", actual=source["format"]),
        _check("filename_extension", "pass" if local_path.suffix.lower() in (".jpg", ".jpeg") else "fail",
               "Expected .jpg or .jpeg extension", actual=local_path.suffix),
        _check("byte_size", "pass" if 0<byte_size<=_MAX_DELIVERY_BYTES else "fail",
               "Conservative project delivery byte target", actual=byte_size, maximum=_MAX_DELIVERY_BYTES),
    ]
    previews = [{"width": w, "height": max(1,round(height*w/width)),
                 "expected_height": round(_DIMENSIONS[1]*w/_DIMENSIONS[0])}
                for w in _PREVIEW_WIDTHS]
    checks.append(_check("preview_geometry",
                         "pass" if all(x["height"]==x["expected_height"] for x in previews) else "fail",
                         "Aspect-preserving projected dimensions only; images not rendered by QA",
                         previews=previews))
    checks.append(_check("exact_reference_bytes",
                         "fail" if known_refs else "pass" if known else "unknown",
                         "Candidate hash matches supplied references" if known_refs else
                         "Candidate bytes differ from supplied hashes" if known else "No known reference hashes",
                         matching_evidence_ids=known_refs, known_reference_count=len(known)))

    style_errors = []
    if selected:
        style_eid, style_kind, groups = selected
        style_origin = {"kind": style_kind, "evidence_id": style_eid}
    elif raw_records:
        computed = discover_patterns(raw_records, groups=5)
        groups = computed["groups"]
        style_errors.extend(computed["failures"])
        style_origin = {"kind": "computed from inspect/corpus evidence",
                        "evidence_ids": [r["evidence_id"] for r in raw_records]}
    else:
        groups = []
        style_origin = None
    _, raw, _ = _vector(candidate)
    comparisons = []
    for group in groups:
        try:
            comparisons.append(_family_distances(raw, group))
        except (ValueError, KeyError, TypeError, AttributeError, OverflowError) as exc:
            style_errors.append({"group_id": group.get("group_id") if isinstance(group,dict) else None,
                                 "error": str(exc)})
    comparisons.sort(key=lambda g: (g["combined_numeric_distance"],g["group_id"]))
    usable = [g for g in comparisons if g["population"] >= 3]
    status = "descriptive comparisons available" if usable else "insufficient family sample" if comparisons else "no usable family summaries"
    closest = comparisons[0]["group_id"] if comparisons else None
    reference_fit = {
        "status": status,
        "origin": style_origin,
        "additional_supplied_family_sets_not_compared": max(0,summary_count-1),
        "closest_numeric_family": closest,
        "families": comparisons,
        "failures": style_errors,
        "note": "Distance compares tone median, palette mean and grid means with the same block normalization as pattern grouping. It is not an artistic score.",
    }

    render_binding = {"status": "not supplied"}
    if render_record is not None:
        if not verify_evidence(render_record) or render_record["operation"] != "render":
            raise ValueError("render_record must be verified render evidence")
        declared = render_record["source"].get("output_sha256")
        bound = declared == sha
        render_binding = {"status":"bound" if bound else "hash mismatch",
                          "evidence_id":render_record["evidence_id"],
                          "declared_output_sha256":declared}
        checks.append(_check("render_output_binding","pass" if bound else "fail",
                             "Recorded output hash must equal actual candidate bytes"))
        if bound:
            robs=render_record["observations"]
            render_consistent = (robs.get("width"),robs.get("height"),robs.get("format")) == (width,height,source["format"])
            checks.append(_check("render_declared_format_dimensions","pass" if render_consistent else "fail",
                                 "Declared dimensions and format agree with decoded candidate"))
            text=robs.get("text")
            declared_layouts=robs.get("all_text_layouts")
            list_supplied="all_text_layouts" in robs
            if list_supplied and not isinstance(declared_layouts,list):
                checks.append(_check("declared_all_text_layouts","fail",
                                     "all_text_layouts must be a list"))
                layouts=[text] if isinstance(text,dict) else []
            elif list_supplied:
                layouts=declared_layouts
                main_matches=bool(layouts and isinstance(text,dict) and isinstance(layouts[0],dict)
                                  and text.get("bounds")==layouts[0].get("bounds"))
                no_text_declared=not layouts and text is None
                checks.append(_check("declared_all_text_layouts",
                                     "pass" if main_matches or no_text_declared else "fail",
                                     "Primary text geometry must match the first declared text layout",
                                     declared_layer_count=len(layouts)))
            else:
                layouts=[text] if isinstance(text,dict) else []
            badge_rect=[round(v*(width/_DIMENSIONS[0] if i%2==0 else height/_DIMENSIONS[1]))
                        for i,v in enumerate(_BADGE_RECT)]
            if layouts:
                per_layer=[]
                for index,layout in enumerate(layouts):
                    bounds=layout.get("bounds") if isinstance(layout,dict) else None
                    valid=_bounds(bounds,width,height)
                    overlaps=_overlap(bounds,badge_rect) if valid else None
                    per_layer.append({"index":index,"bounds":bounds,"bounds_valid":valid,
                                      "overlaps_badge_zone":overlaps})
                all_valid=all(item["bounds_valid"] for item in per_layer)
                checks.append(_check("declared_text_bounds","pass" if all_valid else "fail",
                                     "Every declared text rectangle must lie inside decoded dimensions",
                                     layers=per_layer))
                any_overlap=any(item["overlaps_badge_zone"] is True for item in per_layer)
                badge_status="fail" if any_overlap else "pass" if all_valid else "unknown"
                checks.append(_check("declared_badge_clearance",badge_status,
                                     "Every declared text rectangle checked against conservative bottom-right badge area",
                                     zone=badge_rect,layers=per_layer))
            else:
                checks.append(_check("declared_text_bounds","unknown","No usable declared text layout; pixels not checked for text"))
                checks.append(_check("declared_badge_clearance","unknown","No usable declared text bounds"))
            # Current renderer preview evidence describes the primary text only;
            # preserve this check rather than claiming actual visual readability.
            bounds=text.get("bounds") if isinstance(text,dict) else None
            if _bounds(bounds,width,height):
                expected={w:[round(v*w/width) for v in bounds] for w in _PREVIEW_WIDTHS}
                declared_previews=robs.get("mobile_previews")
                if isinstance(declared_previews,list):
                    geometry={p.get("width"):p for p in declared_previews if isinstance(p,dict) and type(p.get("width")) is int}
                    matching=all(w in geometry and geometry[w].get("height")==round(height*w/width)
                                 and geometry[w].get("text_bounds")==expected[w] for w in _PREVIEW_WIDTHS)
                    checks.append(_check("render_declared_preview_bounds","pass" if matching else "fail",
                                         "Declared primary-text preview rectangles match aspect-preserving projection",
                                         expected={str(k):v for k,v in expected.items()}))
                else:
                    checks.append(_check("render_declared_preview_bounds","unknown","No primary-text preview layout metadata"))
            else:
                checks.append(_check("render_declared_preview_bounds","unknown","No valid primary-text layout metadata"))
            assets=robs.get("asset_records")
            if not isinstance(assets,dict):
                checks.append(_check("declared_asset_hash_reuse","unknown","No usable asset ledger"))
            else:
                matches=[]
                missing=[]
                for role,asset in assets.items():
                    digest=asset.get("sha256") if isinstance(asset,dict) else None
                    if not _is_sha(digest):
                        missing.append(role)
                    elif digest in known:
                        matches.append({"asset_role":role,"sha256":digest,"matching_evidence_ids":sorted(known[digest])})
                asset_status = "fail" if matches else "unknown" if missing or not known else "pass"
                checks.append(_check("declared_asset_hash_reuse",asset_status,
                                     "Declared source hashes compared to supplied references, original asset bytes not re-read",
                                     matches=matches, missing_sha256_roles=missing))
    if render_binding["status"] != "bound":
        checks.append(_check("declared_text_bounds","unknown","No output-bound render metadata"))
        checks.append(_check("declared_asset_hash_reuse","unknown","No output-bound asset metadata"))
    manual = [
        _check("mobile_text_readability","unknown","Inspect actual 320x180 and 160x90 previews, including 120px when useful"),
        _check("english_only_visible_text","unknown","Visually inspect every actual text layer, including text embedded in supplied assets; only English visible text is requested. Pixel metrics and rectangles cannot establish language."),
        _check("semantic_story_and_title_accuracy","unknown","Verify actual subject identifies the topic and title is accurate"),
        _check("human_identity_and_asset_rights","unknown","Verify named persons and sources, permissions, licenses and attribution"),
        _check("creative_originality","unknown","Compare visual concepts and composition by eye; exact hash checks cannot detect modified copying"),
        _check("art_direction_and_hierarchy","unknown","Inspect composition, focus, lighting, contrast and storytelling by eye"),
        _check("audience_response","unknown","Measured CTR and watch-time response require authorized audience analytics"),
    ]
    return {
        "candidate":candidate, "reference_evidence":sources,
        "known_reference_sha256":sorted(known),
        "render_binding":render_binding, "technical_checks":checks,
        "reference_fit":reference_fit, "manual_checks":manual,
        "technical_failure_count":sum(c["status"]=="fail" for c in checks),
        "unknown_check_count":sum(c["status"]=="unknown" for c in checks+manual),
        "limitations":list(_LIMITATIONS),
    }
