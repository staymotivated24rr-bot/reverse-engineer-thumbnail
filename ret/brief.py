"""Turn measured reference evidence into an original, editable thumbnail brief.

Measurements and user-supplied region notes are observations, not evidence of
performance, semantic meaning, identity, or an asset's reuse rights. No image
generation, downloading, rendering or network calls are performed here.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from collections import defaultdict
from statistics import median

from .evidence import make_evidence, verify_evidence
from .patterns import discover_patterns


def _nonempty(value):
    return isinstance(value, str) and bool(value.strip())


def _source_name(source):
    if isinstance(source, str):
        return source
    if isinstance(source, dict):
        return next((source[k] for k in ("filename", "name", "path", "url", "id")
                     if _nonempty(source.get(k))), "recorded source")
    return "recorded source"


def _validate_annotations(annotations, by_id):
    validated = []
    for i, note in enumerate(annotations):
        if not isinstance(note, dict):
            raise ValueError(f"annotation {i} must be an object")
        evidence_id = note.get("evidence_id")
        if not _nonempty(evidence_id) or evidence_id not in by_id:
            raise ValueError(f"annotation {i} refers to an unknown evidence_id")
        region = note.get("region")
        description = note.get("description")
        if not _nonempty(description):
            raise ValueError(f"annotation {i} requires an actual visual description")
        if isinstance(region, str):
            if not region.strip():
                raise ValueError(f"annotation {i} requires a described visual region")
        elif isinstance(region, list) and len(region) == 4:
            if not all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and 0 <= v <= 1 for v in region) or not (region[0] < region[2] and region[1] < region[3]):
                raise ValueError(f"annotation {i} requires valid normalized x0/y0/x1/y1 bounds")
        elif isinstance(region, dict):
            coords = [region.get(k) for k in ("x", "y", "width", "height")]
            if not all(isinstance(v, (int, float)) and not isinstance(v, bool)
                       and math.isfinite(v) and 0 <= v <= 1 for v in coords):
                raise ValueError(f"annotation {i} region needs normalized x/y/width/height")
            x, y, w, h = coords
            if w <= 0 or h <= 0 or x + w > 1 or y + h > 1:
                raise ValueError(f"annotation {i} region lies outside the image")
        else:
            raise ValueError(f"annotation {i} requires a region description or box")
        validated.append({
            "evidence_id": evidence_id,
            "source": _source_name(by_id[evidence_id]["source"]),
            "region": region,
            "description": description.strip(),
            "status": "supplied region observation; not independently verified",
        })
    return validated


def _designs(topic, title, evidence_ids):
    shared = [
        "Keep layers separately editable (background, authentic asset, optical accents, text).",
        "Use references to study composition only; never trace, copy or extract their assets.",
        "No generated people or synthetic alterations of a person's likeness.",
        "Keep source URL, creator, license and required attribution for every sourced asset."
    ]
    mobile = [
        "Export a 1280x720 proof, then preview at 320x180 and 160x90 pixels.",
        "Verify the main visual remains recognizable and any text readable without zoom.",
        "Keep lower-right duration-badge area clear; check sufficient contrast and edge padding.",
        "Record a manual pass/fail and revise if any check fails."
    ]
    return [
        {
            "name": "Portrait-first documentary",
            "concept": f"Introduce {topic} through an authentic person or historical subject.",
            "layout": "Place genuine portrait/bust on left third, leave right half as negative space for optional words; keep silhouette clear.",
            "authentic_assets": "Find identity-verified, rights-cleared portrait, archival photograph, bust or documented artwork of any named person when relevant. If none are usable, use a licensed documentary object instead, not an invented portrait.",
            "lighting_palette": "Original ink-black/navy backdrop; restrained amber rim light, cool cyan shadows, gentle lens diffusion outside the authentic likeness.",
            "text_proxy": f"Draft no more than 2-4 original words conveying the tension in {title!r}; use bold high-contrast editorial type, without replicating reference text.",
            "mobile_verification": mobile.copy(),
            "production_rules": shared.copy(),
            "evidence_ids_for_review": evidence_ids.copy(),
            "status": "proposed design hypothesis; not a measured reference match",
        },
        {
            "name": "Single-object philosophical metaphor",
            "concept": f"Represent the central question in {topic} with one meaningful nonhuman object.",
            "layout": "Oversized central object or silhouette in deep space; one surprising focal contrast; minimal or zero text; quiet margins.",
            "authentic_assets": "Source licensed environmental or macro textures only where useful. Build the symbolic nonhuman object separately. If a named person is needed, use verified licensed portrait artwork only; otherwise omit people.",
            "lighting_palette": "Near-black violet ground, luminous turquoise and soft white bloom, reflected gradients and optical blur behind the sharp central object.",
            "text_proxy": f"Test a text-free proof first; optionally add one short original question consistent with {title!r}.",
            "mobile_verification": mobile.copy(),
            "production_rules": shared.copy(),
            "evidence_ids_for_review": evidence_ids.copy(),
            "status": "proposed design hypothesis; not a measured reference match",
        },
        {
            "name": "Contrasting worlds / visual dilemma",
            "concept": f"Stage two visually distinct sides of the central dilemma in {topic}.",
            "layout": "Use a clear diagonal or split lighting boundary; place two distinct visual worlds on opposite sides, with one connecting focal gesture/object; preserve a quiet top band.",
            "authentic_assets": "Use independently licensed genuine human action or documentary stills when relevant; verify any named person's identity before showing them; no stand-in represented as that person.",
            "lighting_palette": "Warm deep red/amber world versus cool midnight blue world; selective soft focus and reflected light, not an indiscriminate full-image filter.",
            "text_proxy": f"Use a compact original contrast phrase related to {title!r}, or omit text if the opposition reads clearly.",
            "mobile_verification": mobile.copy(),
            "production_rules": shared.copy(),
            "evidence_ids_for_review": evidence_ids.copy(),
            "status": "proposed design hypothesis; not a measured reference match",
        },
    ]


def build_brief(records: list[dict], topic: str, title: str,
                annotations: list[dict] | None = None) -> dict:
    """Build an evidence-separated, reference-only original production brief.

    Each record has operation, source, observations, limitations, evidence_id.
    Trend summaries use named visual pixel metrics and grid cells only, within an\n    operation, with coarse image-weighted RGB palette bins. Region notes require a real
    evidence_id, a concrete region description or normalized bounding box, and
    the note's description. The caller supplies these observations after
    actually inspecting the regions. This function cannot verify that inspection.
    """
    if not _nonempty(topic) or not _nonempty(title):
        raise ValueError("topic and title must be non-empty strings")
    if not isinstance(records, list):
        raise ValueError("records must be a list of evidence objects")
    if annotations is not None and not isinstance(annotations, list):
        raise ValueError("annotations must be a list of region observations")
    input_records = records
    # Flatten corpus envelopes into per-image evidence while preserving the
    # original corpus parent evidence id. This covers 400-500 input workflows.
    records = []
    for record in input_records:
        if isinstance(record,dict) and isinstance(record.get("observations"),dict):
            if "schema_version" in record and not verify_evidence(record):
                raise ValueError("Invalid input evidence envelope")
            rows=record["observations"].get("rows")
            if isinstance(rows,list):
                parent=record.get("evidence_id")
                for row in rows:
                    if isinstance(row,dict) and isinstance(row.get("image_analysis"),dict):
                        analysis=row["image_analysis"]
                        records.append(make_evidence("inspect",analysis["source"],analysis["observations"],analysis["limitations"],[parent]))
                continue
        records.append(record)
    by_id = {}
    trends = defaultdict(list)
    palette_bins = defaultdict(lambda: {"weighted_rgb": [0.0, 0.0, 0.0], "total_share": 0.0, "evidence_ids": set()})
    palette_count = 0
    focal_regions = Counter()
    focal_count = 0
    seen_images = set()
    for i, record in enumerate(records):
        if not isinstance(record, dict) or not all(key in record for key in
                ("operation", "source", "observations", "limitations", "evidence_id")):
            raise ValueError(f"record {i} is missing the evidence envelope")
        evidence_id, operation = record["evidence_id"], record["operation"]
        if not _nonempty(evidence_id) or evidence_id in by_id:
            raise ValueError(f"record {i} requires a unique evidence_id")
        if not _nonempty(operation):
            raise ValueError(f"record {i} requires an operation")
        by_id[evidence_id] = record
        obs = record["observations"]
        if not isinstance(obs, dict):
            raise ValueError(f"record {i} observations must be an object")
        # Hash identity prevents multiple operations on the same source from
        # inflating sample-based visual trends.
        source = record["source"]
        source_hash = source.get("sha256") if isinstance(source, dict) else None
        fields = ("brightness_mean_luma", "contrast_luma_stddev",
                  "saturation_hsv_mean", "edge_strength_mean")
        if not any(k in obs for k in fields):
            continue
        if isinstance(source_hash, str):
            if source_hash in seen_images:
                continue
            seen_images.add(source_hash)
        for metric in fields:
            value = obs.get(metric)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1:
                trends[(operation, metric)].append((evidence_id, value))
        palette = obs.get("palette")
        if isinstance(palette, list):
            valid_colors = []
            for color in palette:
                if not isinstance(color, dict):
                    continue
                hx, share = color.get("hex"), color.get("share")
                if (isinstance(hx, str) and re.fullmatch(r"#[0-9a-fA-F]{6}", hx)
                        and isinstance(share, (int, float)) and not isinstance(share, bool) and math.isfinite(share) and 0 < share <= 1):
                    rgb = tuple(int(hx[j:j+2], 16) for j in (1, 3, 5))
                    valid_colors.append((rgb, share))
            # Near-identical shades group in coarse 64-level RGB bins, each
            # image has total weight 1. This is a descriptive color summary.
            total = sum(share for _, share in valid_colors)
            if valid_colors and 0.99 <= total <= 1.01:
                palette_count += 1
                for rgb, share in valid_colors:
                    weight = share / total
                    bucket = palette_bins[tuple(v // 64 for v in rgb)]
                    bucket["total_share"] += weight
                    for j in range(3):
                        bucket["weighted_rgb"][j] += rgb[j] * weight
                    bucket["evidence_ids"].add(evidence_id)
        grid = obs.get("grid_regions")
        if isinstance(grid, list):
            seen_cells = set()
            for cell in grid:
                if not isinstance(cell, dict):
                    continue
                row, col = cell.get("row"), cell.get("column")
                if type(row) is not int or type(col) is not int or row not in range(3) or col not in range(3) or (row, col) in seen_cells:
                    continue
                seen_cells.add((row, col))
                for metric in ("mean_luma", "mean_edge_strength"):
                    value = cell.get(metric)
                    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and 0 <= value <= 1:
                        trends[(operation, f"grid_r{row}_c{col}.{metric}")].append((evidence_id, value))
        focal = obs.get("focal_edge_proxy")
        if isinstance(focal, dict):
            row, col = focal.get("row"), focal.get("column")
            if type(row) is int and type(col) is int and row in range(3) and col in range(3):
                focal_regions[(row, col)] += 1
                focal_count += 1
    measured = []
    for (operation, metric), samples in sorted(trends.items()):
        vals = [v for _, v in samples]
        measured.append({
            "operation": operation,
            "metric": metric,
            "sample_count": len(vals),
            "median": median(vals),
            "minimum": min(vals),
            "maximum": max(vals),
            "evidence_ids": [eid for eid, _ in samples],
            "coverage": "single measurement" if len(vals) == 1 else "observed sample only",
        })
    palette_summary = []
    for bucket in sorted(palette_bins.values(), key=lambda x:-x["total_share"]):
        rgb = [round(x / bucket["total_share"]) for x in bucket["weighted_rgb"]]
        palette_summary.append({
            "hex": "#%02x%02x%02x" % tuple(rgb),
            "mean_image_share": round(bucket["total_share"] / palette_count, 6),
            "sample_count": len(bucket["evidence_ids"]),
            "evidence_ids": sorted(bucket["evidence_ids"]),
        })
    annotation_coverage = None
    if annotations and any(isinstance(note,dict) and "image_sha256" in note for note in annotations):
        from .annotations import validate_annotations
        annotation_inputs = [record for record in input_records if isinstance(record.get("observations"),dict) and (isinstance(record["observations"].get("rows"),list) or (isinstance(record.get("source"),dict) and isinstance(record["source"].get("sha256"),str) and any(k in record["observations"] for k in ("brightness_mean_luma","contrast_luma_stddev","saturation_hsv_mean","edge_strength_mean"))))]
        annotation_coverage = validate_annotations(annotation_inputs, annotations)
        notes = annotation_coverage["annotations"]
        if annotation_coverage.get("invalid_annotations"):
            raise ValueError("Invalid per-image visual annotations; validate annotations before creating the brief")
    else:
        notes = _validate_annotations(annotations or [], by_id)
    evidence_ids = list(by_id)
    designs = _designs(topic.strip(), title.strip(), evidence_ids)
    visual_records = [r for r in records if isinstance(r.get("source"),dict) and isinstance(r["source"].get("sha256"),str) and any(k in r["observations"] for k in ("brightness_mean_luma","contrast_luma_stddev","saturation_hsv_mean","edge_strength_mean"))]
    pattern_report=discover_patterns([{"source":r["source"],"observations":r["observations"]} for r in visual_records], groups=5)
    by_hash={r["source"]["sha256"]:r for r in visual_records}
    annotated_by_hash={n.get("image_sha256"):n for n in notes if isinstance(n,dict) and "image_sha256" in n}
    pattern_groups=[]
    for group in sorted(pattern_report["groups"],key=lambda g:(-g["population"],g["group_id"])):
        # Each group palette reports exact medoid reference colors, not a hue
        # label converted to a fabricated measured hex code. Keep multiple
        # references if their colors differ. Aggregate coarse 64-step bins.
        buckets=defaultdict(lambda:{"weight":0.0,"rgb":[0.0]*3,"ids":set()})
        for sha in group["member_sha256"]:
            record=by_hash[sha]
            for color in record["observations"]["palette"]:
                rgb=tuple(int(color["hex"][j:j+2],16) for j in (1,3,5))
                weight=color["share"]
                bucket=buckets[tuple(x//64 for x in rgb)]
                bucket["weight"]+=weight
                for j in range(3): bucket["rgb"][j]+=rgb[j]*weight
                bucket["ids"].add(record["evidence_id"])
        cluster_palette=[]
        for bucket in sorted(buckets.values(),key=lambda b:-b["weight"]):
            if bucket["weight"]<=0: continue
            cluster_palette.append({"hex":"#%02x%02x%02x"%tuple(round(x/bucket["weight"]) for x in bucket["rgb"]),"mean_image_share":round(bucket["weight"]/group["population"],6),"evidence_ids":sorted(bucket["ids"])})
        edges=group["feature_summary"]["grid_edge_mean"]
        strong=max(range(9),key=lambda i:edges[i]) if any(edges) else None
        group_notes=[annotated_by_hash[s] for s in group["member_sha256"] if s in annotated_by_hash]
        # Region category and normalized bounding boxes affect composition only
        # as aggregate supplied observations, never reproducing any one design.
        placements={}
        for category in ("subject","text"):
            boxes=[]
            for note in group_notes:
                candidates=[r["bbox"] for r in note["regions"] if r["category"]==category]
                if candidates:
                    boxes.append(max(candidates,key=lambda b:b[2]*b[3]))
            if boxes:
                median_x=median([b[0]+b[2]/2 for b in boxes])
                median_y=median([b[1]+b[3]/2 for b in boxes])
                placements[category]={"median_center":[median_x,median_y],
                    "median_size":[median([b[2] for b in boxes]),median([b[3] for b in boxes])],
                    "image_count":len(boxes),
                    "horizontal_region":"left" if median_x<.4 else "right" if median_x>.6 else "center"}
        optical_images=Counter()
        for note in group_notes:
            regions=[r["literal_content"].lower() for r in note["regions"] if r["category"] in ("lighting","effects")]
            tags=set()
            for literal in regions:
                if re.search(r"\b(blur|blurred|blurry|diffuse|soft|bokeh|haze|hazy|mist|fog)\b",literal):
                    tags.add("softness")
                if re.search(r"\b(glow|glowing|bloom|flare|halo|luminous|glare)\b",literal):
                    tags.add("glow")
            optical_images.update(tags)
        pattern_groups.append({"group_id":group["group_id"],"population":group["population"],"member_sha256":group["member_sha256"],"representative_sha256":group["representative_sha256"],"palette_summary":cluster_palette,"feature_summary":group["feature_summary"],"strongest_edge_cell":[strong//3,strong%3] if strong is not None else None,"annotation_layout":placements,"annotation_image_count":len(group_notes),"optical_literal_tag_images":dict(optical_images)})
    top_colors = [row["hex"] for row in palette_summary[:3]]
    common_focal = focal_regions.most_common(1)
    for index, concept in enumerate(designs):
        group=pattern_groups[index%len(pattern_groups)] if pattern_groups else None
        concept["reference_adaptation"] = {
            "group_id":group["group_id"] if group else None,
            "palette_candidates": [row["hex"] for row in group["palette_summary"][:3]] if group else top_colors,
            "strongest_edge_cell": group["strongest_edge_cell"] if group else (list(common_focal[0][0]) if common_focal else None),
            "interpretation": "Use these observed pixel patterns as inspiration, not a copied composition. The strongest edge is not a semantic subject or attention measure. Preserve contrast and adapt colors to the actual topic.",
        }
    return {
        "topic": topic.strip(),
        "title": title.strip(),
        "evidence_count": len(records),
        "reference_only": True,
        "measured_trends": measured,
        "palette_summary": palette_summary,
        "palette_sample_count": palette_count,
        "pattern_groups": pattern_groups,
        "pattern_grouping_limitations": pattern_report["limitations"],
        "pattern_grouping_failures": pattern_report["failures"],
        "focal_edge_proxy_distribution": [{"row": r, "column": c, "count": count, "share": round(count/focal_count, 6)} for (r,c),count in sorted(focal_regions.items())],
        "focal_edge_proxy_sample_count": focal_count,
        "supplied_visual_annotations": notes,
        "annotation_coverage": annotation_coverage,
        "hypotheses": [
            "A single focal visual with adequate tonal separation may be easier to recognize in a small preview; verify manually.",
            "A tightly controlled palette and optical accents may fit the intended editorial atmosphere; verify against the planned story, not an exact reference copy.",
            "Test the proposed layouts with and without brief original text; choose readable, accurate visual communication."
        ],
        "concepts": designs,
        "sources": [{"evidence_id": eid, "operation": r["operation"],
                     "source": r["source"], "limitations": r["limitations"]}
                    for eid, r in by_id.items()],
        "limitations": [
            "Reference evidence describes only sampled inputs, deduplicated when a source hash is present.",
            "Palette summaries are coarse RGB bins, and highest-edge cells are luma-structure proxies, not semantic attention or legibility.",
            "Aggregated numbers do not establish visual semantics, identity, authenticity or licensing.",
            "Region notes are supplied observations, not independently verified by this function.",
            "The three designs are original hypotheses, not measured properties or exact replicas.",
            "No performance or CTR predictions: compare real published outcomes only through an authorized audience test.",
            "No asset acquisition, generation or rendering is performed; secure permission and rights before production.",
        ] + ([] if records else ["No reference evidence supplied; all designs are generic starting hypotheses."]),
    }
