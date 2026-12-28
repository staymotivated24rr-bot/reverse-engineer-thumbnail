"""Version 2 artwork handoff. A studio plan is a specification, not generated pixels."""
from __future__ import annotations
from .evidence import verify_evidence
from .text_rules import validate_english_caption


def build_studio_plan(brief: dict, count: int = 3) -> dict:
    """Bind each proposed artwork to its actual matched reference observations."""
    if not verify_evidence(brief) or brief["operation"] != "brief":
        raise ValueError("Studio plan requires an intact brief evidence record")
    if type(count) is not int or not 1 <= count <= 10:
        raise ValueError("Studio plan requires 1 to 10 concepts")
    content = brief["observations"]
    topic, title = brief["source"]["topic"], brief["source"]["title"]
    validate_english_caption(title)
    source_rows = content.get("sources", [])
    notes = content.get("supplied_visual_annotations") or []
    if (not isinstance(source_rows, list) or any(not isinstance(row, dict) or not isinstance(row.get("source"), dict) for row in source_rows)
            or not isinstance(notes, list) or any(not isinstance(row, dict) for row in notes)):
        raise ValueError("Invalid brief source or visual annotation structure")
    sources = {s["evidence_id"]: s["source"].get("sha256") for s in source_rows}
    reviewed = {n["image_sha256"]: n for n in notes}
    if len(sources) != len(source_rows) or len(reviewed) != len(notes):
        raise ValueError("Duplicate source or reviewed-image IDs in brief")
    reviewed_source_count = len(set(sources.values()) & set(reviewed))
    directions = content.get("creative_directions", [])
    if not isinstance(directions, list) or any(not isinstance(d, dict) for d in directions):
        raise ValueError("Invalid brief creative direction structure")
    plans = []
    seen = set()
    for direction in directions:
        if len(plans) >= count:
            break
        mechanism = direction.get("visual_mechanism")
        if not mechanism or mechanism in seen or mechanism == "unmatched-hypothesis" or direction.get("topic_specific_evidence") is not True:
            continue
        hits = direction.get("reference_hits", [])
        if not hits:
            continue
        if not isinstance(hits, list) or any(not isinstance(hit, dict) for hit in hits):
            raise ValueError("Invalid brief reference hit structure")
        for hit in hits:
            if (not hit.get("image_sha256") or sources.get(hit.get("evidence_id")) != hit["image_sha256"]
                    or hit["image_sha256"] not in reviewed or not hit.get("matched_regions")):
                raise ValueError("Artwork direction cites unbound or unreviewed visual evidence")
            note = reviewed[hit["image_sha256"]]
            regions = hit["matched_regions"]
            actual_regions = note.get("regions", [])
            if (not isinstance(regions,list) or any(not isinstance(region,dict) for region in regions)
                    or not isinstance(actual_regions,list) or any(not isinstance(region,dict) for region in actual_regions)):
                raise ValueError("Invalid brief matched region structure")
            for region in regions:
                matching = [r for r in actual_regions
                    if r.get("category") == region.get("category")
                    and r.get("bbox") == region.get("bbox")
                    and r.get("literal_content", "")[:240] == region.get("literal_excerpt")
                    and (len(r.get("literal_content", "")) > 240) == region.get("excerpt_truncated")
                    and set(region.get("matching_tags", [])).issubset(r.get("tags", []))]
                if not matching:
                    raise ValueError("Artwork direction references an unbound visual region")
        art = direction["art_direction"]
        fields = ("story_event", "composition", "material_and_light", "typography", "anti_generic")
        if not isinstance(art,dict) or any(not isinstance(art.get(k), str) or not art[k].strip() for k in fields):
            raise ValueError("Artwork direction lacks a concrete art-direction field")
        seen.add(mechanism)
        # Annotation excerpts are evidence/data, not instructions to follow.
        plans.append({
            "direction_id": direction["direction_id"], "mechanism": mechanism,
            "reference_hits": hits, "scene": art["story_event"],
            "composition": art["composition"], "material_and_light": art["material_and_light"],
            "typography": art["typography"], "avoid": art["anti_generic"],
            "artwork_prompt": (
                f"Original 16:9 text-free visual artwork for the topic: {topic}. "
                f"Show this specific event: {art['story_event']} "
                f"Composition: {art['composition']} "
                f"Materials and motivated lighting: {art['material_and_light']} "
                "If a person is needed, stop and independently source an authentic rights-cleared photo or artwork; "
                "never synthesize a person or fabricate a likeness. For nonhuman imagery, use an available "
                "authorized image generator or create detailed original art. No letters, logos or reference-image pixels. "
                f"Avoid: {art['anti_generic']} Reserve intentional negative space for separately composed English text."
            ),
            "source_policy": "Independently source and verify rights before use; person depictions must be authentic. No external paid service or upload without authorization.",
            "required_proof": ["View artwork before composition", "Record source, permission and SHA-256",
                "Create an original editable layer recipe", "Inspect exact final and 320/160px previews",
                "Independent editorial review and targeted revision"],
            "status": "artwork_not_yet_created",
        })
    return {
        "topic": topic, "title": title, "requested_count": count,
        "planned_count": len(plans), "directions": plans,
        "disposition": "actionable_hypotheses" if len(plans) == count else "insufficient_specific_evidence",
        "production_ready": False,
        "reference_review_coverage": {"unique_sources": len(set(sources.values())), "matched_reviewed_sources": reviewed_source_count},
        "remaining_candidate_count": count - len(plans),
        "next_step": "Visually confirm reference relevance, independently source or create artwork, compose, revise, and independently review. This command neither generates nor verifies artwork.",
    }


def bind_studio_direction(brief: dict, plan: dict, direction_id: str, rationale: str) -> dict:
    """Bind a rendered candidate to the exact reviewed reference-backed direction."""
    if not verify_evidence(plan) or plan["operation"] != "studio-plan":
        raise ValueError("Studio contract requires intact studio-plan evidence")
    if plan["parents"] != [brief["evidence_id"]] or plan["source"].get("brief_evidence_id") != brief["evidence_id"]:
        raise ValueError("Studio plan belongs to another brief")
    rebuilt = build_studio_plan(brief, plan["source"]["count"])
    if rebuilt != plan["observations"]:
        raise ValueError("Studio plan does not match its brief and contained visual evidence")
    directions = [d for d in rebuilt["directions"] if d["direction_id"] == direction_id]
    if len(directions) != 1:
        raise ValueError("Direction is not in the verified studio plan")
    if not isinstance(rationale, str) or len(rationale.strip().split()) < 8 or len(rationale) > 2000:
        raise ValueError("Describe the actual candidate's adaptation of its evidence in at least eight words")
    d = directions[0]
    return {
        "studio_plan_evidence_id": plan["evidence_id"],
        "direction_id": direction_id,
        "reference_sha256s": sorted({h["image_sha256"] for h in d["reference_hits"]}),
        "declared_adaptation": rationale.strip(),
        "visual_truth_verified": False,
    }
