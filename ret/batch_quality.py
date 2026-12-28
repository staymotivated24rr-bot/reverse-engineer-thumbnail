"""Independent batch review gates: measured risk signals plus explicit visual judgement.

The software cannot certify an agent or human actually inspected a picture. An
eligible result means authenticated artifacts, reproducible previews and complete
declared independent review, not a computed artistic score or publish approval.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import combinations
from pathlib import Path
from hashlib import sha256
import io
import re
import math

import numpy as np
from PIL import Image, ImageFilter

from .evidence import verify_evidence, _validate_local_path_syntax, _assert_local_drive
from .metrics import _load, _scaled_size
from .quality import review_candidate, _bounds
from .patterns import _vector

MAX_BATCH = 50
_DETAIL_PROXY_THRESHOLD = .018
_EDGE_DENSITY_THRESHOLD = .075
_DOMINANCE_FRACTION = .60
_MIN_REVIEW_WORDS = 6
_SHA = re.compile(r"[0-9a-f]{64}")
_RUBRIC = (
    "mobile_readability", "english_text", "story_and_title", "visual_hierarchy",
    "material_and_detail", "originality", "reference_fit", "rights_and_identity",
)
_BATCH_RUBRIC = ("concept_variety", "composition_variety", "material_variety")
_LIMITS = [
    "Image texture and composition measures are heuristics, not artistic scores. Smooth intentional design or optical blur can flag low detail; noise and clutter can inflate detail.",
    "A text-excluded edge centroid is a spatial-structure proxy, not true subject, semantic attention, or saliency. Text masking depends on declared bounds; declared text-free does not establish actual absence of text.",
    "Shared layout or dark palette can be an intentional brand choice. Repeated geometry demands visual justification rather than automatic aesthetic rejection.",
    "A complete declared review does not prove reviewers were independent, truthful, or actually viewed the artifact. Digests bind their claims to files.",
    "Eligibility is for editorial selection, not verified licensing, audience response, CTR, or publication permission.",
]


def _sha(value):
    return isinstance(value, str) and bool(_SHA.fullmatch(value))



def _safe_local(path):
    if not isinstance(path,(str,Path)):
        raise ValueError("Candidate and preview paths must be local path strings")
    p=Path(path)
    _validate_local_path_syntax(str(p))
    _assert_local_drive(p)
    absolute=p.absolute()
    if any(part.is_symlink() or getattr(part,"is_junction",lambda:False)()
           for part in (absolute,*absolute.parents)):
        raise ValueError("Use actual local paths, not symlinks or junctions")
    resolved=p.resolve(strict=True)
    _validate_local_path_syntax(str(resolved))
    _assert_local_drive(resolved)
    if not resolved.is_file():
        raise ValueError("Candidate and preview must be regular local files")
    return resolved


def _studio_binding(record, digest, reference_identities, required):
    if not required:
        return {"status":"not_required"}
    if not record:
        return {"status":"missing","reason":"No output-bound render with V2 studio declaration"}
    if not verify_evidence(record) or record["operation"]!="render" or record["source"].get("output_sha256")!=digest:
        return {"status":"invalid","reason":"No matching authenticated render; studio declaration cannot bind"}
    o=record["observations"]
    contract=o.get("studio_contract")
    if contract is None:
        return {"status":"missing","reason":"Render lacks studio_contract declaration"}
    if not isinstance(contract,dict):
        return {"status":"invalid","reason":"Malformed studio_contract"}
    plan=contract.get("studio_plan_evidence_id")
    direction=contract.get("direction_id")
    references=contract.get("reference_sha256s")
    topic=o.get("topic")
    if (not _sha(plan) or not isinstance(direction,str) or not direction.strip() or len(direction)>200
        or not isinstance(topic,str) or not topic.strip() or not isinstance(references,list)
        or not references or any(not _sha(x) for x in references) or len(set(references))!=len(references)):
        return {"status":"invalid","reason":"Studio contract needs plan digest, direction ID, topic, and distinct nonempty reference SHA-256s"}
    unknown=sorted(set(references)-reference_identities)
    if unknown:
        return {"status":"invalid","reason":"Studio reference identities absent from usable reference evidence","unknown_reference_sha256s":unknown}
    return {"status":"declared_valid","studio_plan_evidence_id":plan,"direction_id":direction,
            "reference_sha256s":sorted(references),"topic":topic,
            "limitation":"Structure and reference linkage only. The CLI must independently authenticate the real studio plan and exact direction; neither proves artwork execution."}

def _side(x):
    if x is None:
        return "unresolved"
    return "left" if x < .4 else "right" if x > .6 else "center"


def _round(value):
    return round(float(value), 6)


def _signal_image(image, render_record, digest):
    """Analyze fixed 640x360 luminance and text-excluded structure."""
    if not render_record:
        layout_status = "missing"
        boxes = []
    elif not verify_evidence(render_record) or render_record["operation"] != "render" or render_record["source"].get("output_sha256") != digest:
        layout_status = "unbound"
        boxes = []
    else:
        o = render_record["observations"]
        raw = o.get("all_text_layouts")
        if "all_text_layouts" not in o:
            raw = [o["text"]] if isinstance(o.get("text"), dict) else None
        if not isinstance(raw, list):
            layout_status = "missing"
            boxes = []
        elif any(not isinstance(item, dict) or not _bounds(item.get("bounds"), *image.size) for item in raw):
            layout_status = "invalid"
            boxes = []
        else:
            boxes = [item["bounds"] for item in raw]
            layout_status = "bound" if boxes else "declared-text-free"
    w, h = image.size
    width, height = 640, 360
    gray = image.convert("L").resize((width, height), Image.Resampling.LANCZOS)
    lum = np.asarray(gray, dtype=np.float32) / 255
    blurred = np.asarray(gray.filter(ImageFilter.GaussianBlur(1.1)), dtype=np.float32) / 255
    highpass = np.abs(lum - blurred)
    edge = np.zeros_like(lum)
    edge[:, 1:] += np.abs(np.diff(lum, axis=1)) / 2
    edge[1:, :] += np.abs(np.diff(lum, axis=0)) / 2
    mask = np.ones_like(lum, dtype=bool)
    normalized_boxes = []
    for a,b,c,d in boxes:
        normalized_boxes.append([a/w,b/h,c/w,d/h])
        x0,y0,x1,y1 = round(a*width/w),round(b*height/h),round(c*width/w),round(d*height/h)
        # Keep title edges and slight antialias bleed out of the artwork proxy.
        mask[max(0,y0-5):min(height,y1+5),max(0,x0-5):min(width,x1+5)] = False
    available = float(mask.mean())
    title_center = None
    if normalized_boxes:
        weights = [(c-a)*(d-b) for a,b,c,d in normalized_boxes]
        title_center = sum((a+c)/2*weight for (a,b,c,d),weight in zip(normalized_boxes,weights))/sum(weights)
    text_side = _side(title_center) if normalized_boxes else "none" if layout_status == "declared-text-free" else "unresolved"
    data = {
        "sample_dimensions":[width,height], "text_mask_status":layout_status,
        "nontext_sample_fraction":_round(available), "declared_text_side":text_side,
        "declared_text_bounds_normalized":normalized_boxes, "detail_status":"unknown",
    }
    flags = []
    if layout_status not in {"bound","declared-text-free"} or available < .25:
        flags.append("nontext_detail_unknown")
        return data,flags
    tiles=[]
    for row in range(4):
        for col in range(8):
            y0,y1 = row*height//4, (row+1)*height//4
            x0,x1 = col*width//8, (col+1)*width//8
            local_mask=mask[y0:y1,x0:x1]
            if local_mask.mean() >= .5:
                tiles.append(float(highpass[y0:y1,x0:x1][local_mask].mean()))
    if len(tiles)<4:
        flags.append("nontext_detail_unknown")
        return data,flags
    top=sorted(tiles,reverse=True)[:max(1,len(tiles)//4)]
    top_hp=sum(top)/len(top)
    edge_density=float((edge[mask]>.035).mean())
    pix=lum[mask]
    detail_risk = top_hp < _DETAIL_PROXY_THRESHOLD and edge_density < _EDGE_DENSITY_THRESHOLD
    # Weighted structure location, no semantic inference.
    edge_weight=edge*mask
    total=float(edge_weight.sum())
    if total > 1e-4:
        centroid=float((edge_weight*np.linspace(0,1,width)[None,:]).sum()/total)
    else:
        centroid=None
    side=_side(centroid)
    median=float(np.median(pix))
    tone="dark" if median<.24 else "light" if median>.68 else "mid"
    data.update({
        "detail_status":"measured",
        "mean_highpass_luma":_round(highpass[mask].mean()),
        "top_quartile_tile_highpass_luma":_round(top_hp),
        "nontext_edge_density":_round(edge_density),
        "nontext_median_luma":_round(median),
        "nontext_tone_band":tone,
        "visual_structure_centroid_x":_round(centroid) if centroid is not None else None,
        "visual_structure_side":side,
        "composition_bucket":f"{text_side}-text/{side}-structure",
        "low_detail_proxy_flag":detail_risk,
        "detail_thresholds":{"top_quartile_tile_highpass_lt":_DETAIL_PROXY_THRESHOLD,
                             "edge_density_lt":_EDGE_DENSITY_THRESHOLD},
    })
    if detail_risk:
        flags.append("low_detail_proxy_review_required")
    return data,flags


def _preview(path, image, width):
    """Check actual preview pixels against reproducible project resampling."""
    if path is None:
        return {"status":"unknown","reason":"No actual mobile preview supplied","width":width}
    try:
        local = _safe_local(path)
        with local.open("rb") as f:
            data=f.read(5*1024*1024+1)
        if len(data)>5*1024*1024:
            raise ValueError("Preview exceeds 5 MiB")
        digest=sha256(data).hexdigest()
        with Image.open(io.BytesIO(data)) as actual:
            expected_size=_scaled_size(image.size,width)
            if actual.format!="PNG" or actual.mode!="RGB" or actual.size!=expected_size or getattr(actual,"n_frames",1)!=1:
                return {"status":"fail","reason":"Expected actual single-frame opaque RGB aspect-preserving PNG preview","width":width,
                        "filename":local.name,"sha256":digest,"expected_dimensions":list(expected_size),
                        "actual_dimensions":list(actual.size),"format":actual.format}
            rgb=actual.convert("RGB")
        expected=image.resize(expected_size,Image.Resampling.LANCZOS)
        identical=bool(np.array_equal(np.asarray(rgb),np.asarray(expected)))
        return {"status":"pass" if identical else "fail","reason":"Actual decoded preview pixels replay exactly from candidate"
                if identical else "Preview pixels do not match candidate downsample",
                "width":width,"filename":local.name,"sha256":digest,"actual_dimensions":list(expected_size)}
    except (OSError,ValueError,TypeError,Image.DecompressionBombError) as exc:
        return {"status":"fail","width":width,"reason":str(exc)[:180]}


def _utc(value):
    if not isinstance(value,str):
        return False
    try:
        stamp=datetime.fromisoformat(value.replace("Z","+00:00"))
        return stamp.utcoffset()==timedelta(0) and stamp <= datetime.now(timezone.utc)+timedelta(minutes=5)
    except (ValueError,OverflowError):
        return False


def _claims(value, rubric):
    """A score or bare verdict cannot stand in for visual observations."""
    if not isinstance(value,dict) or set(value)!=set(rubric):
        raise ValueError("Review must provide exactly the named rubric checks; scores alone are not observations")
    seen=set()
    for key in rubric:
        item=value[key]
        if not isinstance(item,dict) or set(item)!={"status","observation"}:
            raise ValueError(f"Review check {key} requires status and concrete observation, not a score")
        if not isinstance(item["status"],str) or item["status"] not in {"pass","fail","unknown"}:
            raise ValueError(f"Review check {key} has invalid status")
        observation=item["observation"]
        if not isinstance(observation,str) or len(observation.split())<_MIN_REVIEW_WORDS or len(observation)>2000:
            raise ValueError(f"Review check {key} needs a concrete observation of at least {_MIN_REVIEW_WORDS} words")
        normalized=" ".join(observation.lower().split())
        if normalized in seen:
            raise ValueError("Repeated boilerplate observation across review checks")
        seen.add(normalized)
    return value


def _review_index(reviews):
    if reviews is None:
        return {}
    if not isinstance(reviews,list) or len(reviews)>MAX_BATCH:
        raise ValueError("visual_reviews must be a bounded list")
    out={}
    fields={"candidate_sha256","preview_320_sha256","preview_160_sha256","reviewer_id","reviewed_at_utc","checks"}
    for review in reviews:
        if not isinstance(review,dict) or set(review)!=fields:
            raise ValueError("Visual review must bind source and both preview hashes, reviewer, time, and rubric; unsupported score fields")
        if not all(_sha(review[k]) for k in ("candidate_sha256","preview_320_sha256","preview_160_sha256")):
            raise ValueError("Visual review hashes are malformed")
        if not isinstance(review["reviewer_id"],str) or not review["reviewer_id"].strip() or not _utc(review["reviewed_at_utc"]):
            raise ValueError("Visual review needs reviewer ID and UTC observation timestamp")
        _claims(review["checks"],_RUBRIC)
        digest=review["candidate_sha256"]
        if digest in out:
            raise ValueError("Duplicate review cannot inflate candidate coverage")
        out[digest]=review
    return out


def _batch_claims(review, digests, creators, risk_bindings):
    if review is None:
        return {"status":"missing","required_risk_resolutions":risk_bindings}
    fields={"candidate_sha256s","reviewer_id","reviewed_at_utc","checks"}
    if not isinstance(review,dict) or not fields.issubset(review) or set(review)-fields-{"risk_resolutions"}:
        raise ValueError("Batch review needs a complete digest list, independent reviewer, UTC timestamp, rubric and applicable risk dispositions")
    hashes=review["candidate_sha256s"]
    if not isinstance(hashes,list) or any(not _sha(x) for x in hashes) or sorted(hashes)!=sorted(digests):
        return {"status":"stale","reason":"Batch review is not bound to the current candidate set"}
    reviewer=review["reviewer_id"]
    if not isinstance(reviewer,str) or not reviewer.strip() or not _utc(review["reviewed_at_utc"]):
        raise ValueError("Batch review needs reviewer ID and a current or past UTC timestamp")
    checks=_claims(review["checks"],_BATCH_RUBRIC)
    if reviewer.strip().casefold() in creators:
        return {"status":"not_independent","reason":"Batch reviewer matches a declared creator"}
    statuses=[c["status"] for c in checks.values()]
    resolutions=review.get("risk_resolutions",{})
    if not isinstance(resolutions,dict) or set(resolutions)-set(risk_bindings):
        raise ValueError("Batch risk resolutions must name only applicable measured risk flags")
    observed=set()
    for flag,item in resolutions.items():
        if not isinstance(item,dict) or set(item)!={"candidate_sha256s","status","observation"}:
            raise ValueError(f"Risk {flag} needs affected image hashes, status and concrete rationale")
        bound=item["candidate_sha256s"]
        if not isinstance(bound,list) or any(not _sha(x) for x in bound) or sorted(bound)!=sorted(risk_bindings[flag]):
            return {"status":"stale","reason":f"Risk {flag} is not bound to its measured affected image set",
                    "required_risk_resolutions":risk_bindings}
        if not isinstance(item["status"],str) or item["status"] not in {"accepted_intentional","needs_revision","unknown"}:
            raise ValueError(f"Invalid disposition for measured risk {flag}")
        note=item["observation"]
        if not isinstance(note,str) or len(note.split())<8 or len(note)>2000:
            raise ValueError(f"Measured risk {flag} requires a concrete rationale of at least eight words")
        normalized=" ".join(note.lower().split())
        if normalized in observed:
            raise ValueError("Repeated boilerplate rationale across measured risks")
        observed.add(normalized)
    missing=sorted(set(risk_bindings)-set(resolutions))
    decisions=[r["status"] for r in resolutions.values()]
    status=("fail" if "fail" in statuses or "needs_revision" in decisions else
            "risks_unresolved" if missing else "unknown" if "unknown" in statuses or "unknown" in decisions else "pass")
    return {"status":status,"declared_reviewer_id":reviewer,"reviewed_at_utc":review["reviewed_at_utc"],
            "checks":checks,"risk_resolutions":resolutions,"missing_risk_resolutions":missing,
            "required_risk_resolutions":risk_bindings}

def _dominance(values,total):
    counts=Counter(v for v in values if v is not None and "unresolved" not in v)
    if not counts:
        return {"counts":{},"dominant":None,"dominant_count":0,"fraction_of_all_candidates":0}
    label,count=min(counts.items(),key=lambda q:(-q[1],q[0]))
    return {"counts":dict(sorted(counts.items())),"dominant":label,"dominant_count":count,
            "fraction_of_all_candidates":_round(count/total)}



def _reference_coverage(records):
    """Count inspect/corpus pixel records, not summary-only claimed source IDs."""
    identities=set()
    malformed=0
    reported_failures=0
    for record in records:
        if record["operation"]=="inspect":
            measurements=[record]
        elif record["operation"]=="corpus":
            obs=record["observations"]
            rows=obs.get("rows")
            measures=None
            if isinstance(rows,list):
                measures=[r.get("image_analysis") if isinstance(r,dict) else None for r in rows]
            if measures is None:
                malformed+=1
                continue
            measurements=measures
            failures=obs.get("failed_image_count",0)
            ledger=obs.get("failures",[])
            if type(failures) is int and failures>=0 and isinstance(ledger,list):
                reported_failures+=max(failures,len(ledger))
            else:
                malformed+=1
            if "row_count" in obs and (type(obs["row_count"]) is not int or obs["row_count"]!=len(rows)):
                malformed+=1
        else:
            continue
        for analysis in measurements:
            try:
                source,_,_=_vector(analysis)
                # The vector implementation returns the declared source object.
                digest=source["sha256"] if isinstance(source,dict) else analysis["source"]["sha256"]
                if not _sha(digest):
                    raise ValueError("Invalid reference hash")
                identities.add(digest)
            except (ValueError,TypeError,KeyError,AttributeError,OverflowError):
                malformed+=1
    return ({"reference_image_identity_count":len(identities),
            "malformed_reference_rows":malformed,"reported_reference_failure_count":reported_failures}, identities)

def review_batch(candidates, reference_records, visual_reviews=None, batch_review=None, require_studio=False) -> dict:
    """Review actual local artifacts; never promote technical pass to creative pass.

    Input candidates are dictionaries {path,preview_320,preview_160,render_record,
    creator_id}. A missing preview, render or creator leaves review incomplete.
    """
    if type(require_studio) is not bool:
        raise ValueError("require_studio must be a boolean")
    if not isinstance(candidates,list) or not 2<=len(candidates)<=MAX_BATCH:
        raise ValueError(f"Supply 2 through {MAX_BATCH} candidate artifacts")
    if not isinstance(reference_records,list) or any(not verify_evidence(r) for r in reference_records):
        raise ValueError("Reference evidence must authenticate")
    reference_coverage, reference_identities=_reference_coverage(reference_records)
    reference_identity_count=reference_coverage["reference_image_identity_count"]
    reviews=_review_index(visual_reviews)
    results=[]
    digests=[]
    creators=set()
    blocked=[]
    incomplete=[]
    if not reference_identity_count:
        incomplete.append({"reason":"No usable inspect/corpus reference pixel records; summary-only identities cannot clear reference-fit"})
    if reference_coverage["malformed_reference_rows"] or reference_coverage["reported_reference_failure_count"]:
        incomplete.append({"reason":"Reference pixel evidence contains malformed rows or reported source failures"})
    signature_rows=[]
    for i,row in enumerate(candidates,1):
        if (not isinstance(row,dict) or not isinstance(row.get("path"),(str,Path))
                or set(row)-{"path","preview_320","preview_160","render_record","creator_id"}):
            raise ValueError("Invalid batch candidate fields")
        creator=row.get("creator_id")
        creator_key=creator.strip().casefold() if isinstance(creator,str) else ""
        if creator_key:
            creators.add(creator_key)
        result={"index":i,"filename":Path(row["path"]).name,"creator_id":creator if creator_key else None}
        try:
            path=_safe_local(row["path"])
            technical=review_candidate(path,reference_records,row.get("render_record"))
            image,source=_load(path)
            if source["sha256"]!=technical["candidate"]["source"]["sha256"]:
                raise ValueError("Candidate changed during review")
        except (OSError,ValueError,SyntaxError,Image.DecompressionBombError) as exc:
            result.update({"status":"blocked","reason":str(exc)[:250]})
            blocked.append({"index":i,"reason":"Unreadable or invalid candidate/render evidence"})
            results.append(result)
            continue
        digest=source["sha256"]
        digests.append(digest)
        result["sha256"]=digest
        result["technical_failure_count"]=technical["technical_failure_count"]
        result["technical_failed_checks"]=[c["check"] for c in technical["technical_checks"] if c["status"]=="fail"]
        result["render_binding"]=technical["render_binding"]
        studio=_studio_binding(row.get("render_record"),digest,reference_identities,require_studio)
        result["studio_binding"]=studio
        if studio["status"]=="missing":
            incomplete.append({"index":i,"reason":"Required V2 studio binding is missing"})
        elif studio["status"]=="invalid":
            blocked.append({"index":i,"reason":"Required V2 studio binding is invalid"})
        signal,flags=_signal_image(image,row.get("render_record"),digest)
        result["measured_signals"]=signal
        result["review_flags"]=flags
        previews={str(w):_preview(row.get(f"preview_{w}"),image,w) for w in (320,160)}
        result["actual_preview_checks"]=previews
        if technical["technical_failure_count"] or any(p["status"]=="fail" for p in previews.values()):
            blocked.append({"index":i,"reason":"Technical failure or wrong preview pixels"})
        if (technical["render_binding"]["status"]!="bound" or not creator_key
                or any(p["status"]=="unknown" for p in previews.values()) or signal["detail_status"]!="measured"):
            incomplete.append({"index":i,"reason":"Missing output-bound render/text layout, creator declaration, actual previews, or usable artwork measurements"})
        signature=technical["candidate"]["observations"].get("perceptual_signature",{})
        if isinstance(signature,dict) and signature.get("version")=="ret.perceptual.v1" and not signature.get("low_information"):
            try:
                signature_rows.append((i,int(signature["dhash_64"],16),int(signature["phash_64"],16)))
            except (KeyError,ValueError,TypeError):
                pass
        review=reviews.get(digest)
        if review is None:
            result["visual_review"]={"status":"missing"}
            incomplete.append({"index":i,"reason":"No observation-based visual review"})
        elif (review["preview_320_sha256"]!=previews["320"].get("sha256")
              or review["preview_160_sha256"]!=previews["160"].get("sha256")):
            result["visual_review"]={"status":"stale","reason":"Review preview hashes do not match actual preview files"}
            blocked.append({"index":i,"reason":"Visual review artifact binding mismatch"})
        elif not creator_key or review["reviewer_id"].strip().casefold()==creator_key:
            result["visual_review"]={"status":"not_independent"}
            blocked.append({"index":i,"reason":"Review must declare distinct creator and reviewer IDs"})
        else:
            statuses=[v["status"] for v in review["checks"].values()]
            status="fail" if "fail" in statuses else "unknown" if "unknown" in statuses else "pass"
            result["visual_review"]={"status":status,"declared_reviewer_id":review["reviewer_id"],
                                     "reviewed_at_utc":review["reviewed_at_utc"],"checks":review["checks"]}
            if status=="fail":
                blocked.append({"index":i,"reason":"Visual reviewer identified a failed rubric check"})
            elif status=="unknown":
                incomplete.append({"index":i,"reason":"Visual review left required questions unknown"})
        results.append(result)
    unused=sorted(set(reviews)-set(digests))
    if unused:
        blocked.append({"reason":"Stale visual review records for unrecognized candidate digests","sha256s":unused})
    duplicates=[{"sha256":digest,"count":n} for digest,n in sorted(Counter(digests).items()) if n>1]
    if duplicates:
        blocked.append({"reason":"Identical output bytes cannot count as distinct candidates","duplicates":duplicates})
    # Exact layout patterns and coarse repeated visual structure, assessed across the full batch.
    signals=[r.get("measured_signals",{}) for r in results]
    text=_dominance([s.get("declared_text_side") for s in signals],len(candidates))
    composition=_dominance([s.get("composition_bucket") for s in signals],len(candidates))
    tone=_dominance([s.get("nontext_tone_band") for s in signals],len(candidates))
    risks=[]
    if len(candidates)>=4 and text["fraction_of_all_candidates"]>=_DOMINANCE_FRACTION:
        risks.append("repeated_declared_text_alignment")
    if len(candidates)>=4 and composition["fraction_of_all_candidates"]>=_DOMINANCE_FRACTION:
        risks.append("repeated_text_and_structure_layout")
    if len(candidates)>=4 and tone["fraction_of_all_candidates"]>=.8 and text["fraction_of_all_candidates"]>=_DOMINANCE_FRACTION:
        risks.append("repeated_tone_and_title_alignment")
    similar=[]
    for a,b in combinations(signature_rows,2):
        dh=(a[1]^b[1]).bit_count()
        ph=(a[2]^b[2]).bit_count()
        if dh<=6 and ph<=8:
            similar.append({"candidate_indices":[a[0],b[0]],"dhash_distance":dh,"phash_distance":ph})
    if similar:
        risks.append("candidate_perceptual_similarity_requires_comparison")
    low_detail=[r["index"] for r in results if "low_detail_proxy_review_required" in r.get("review_flags",[])]
    if len(low_detail)>=math.ceil(len(candidates)/2):
        risks.append("frequent_low_detail_proxy")
    elif low_detail:
        risks.append("low_detail_proxy_present")
    studio_directions={}
    for r in results:
        studio=r.get("studio_binding",{})
        if studio.get("status")=="declared_valid":
            key=(" ".join(studio["topic"].casefold().split()),studio["direction_id"])
            studio_directions.setdefault(key,[]).append(r["index"])
    repeated_direction_groups=[{"topic":topic,"direction_id":direction,"candidate_indices":indices}
        for (topic,direction),indices in sorted(studio_directions.items()) if len(indices)>1]
    if repeated_direction_groups:
        risks.append("reused_studio_direction")
    affected = {r["index"]:r["sha256"] for r in results if "sha256" in r}
    index_sets={
        "repeated_declared_text_alignment": {r["index"] for r in results if r.get("measured_signals",{}).get("declared_text_side")==text["dominant"]},
        "repeated_text_and_structure_layout": {r["index"] for r in results if r.get("measured_signals",{}).get("composition_bucket")==composition["dominant"]},
        "repeated_tone_and_title_alignment": {r["index"] for r in results if r.get("measured_signals",{}).get("nontext_tone_band")==tone["dominant"] and r.get("measured_signals",{}).get("declared_text_side")==text["dominant"]},
        "candidate_perceptual_similarity_requires_comparison": {i for pair in similar for i in pair["candidate_indices"]},
        "frequent_low_detail_proxy":set(low_detail),
        "low_detail_proxy_present":set(low_detail),
        "reused_studio_direction":{i for group in repeated_direction_groups for i in group["candidate_indices"]},
    }
    risk_bindings={flag:sorted({affected[i] for i in index_sets[flag] if i in affected}) for flag in risks}
    review_summary=_batch_claims(batch_review,digests,creators,risk_bindings)
    if review_summary["status"] in {"fail","stale","not_independent"}:
        blocked.append({"reason":"Batch diversity review failed or is invalid"})
    elif review_summary["status"]!="pass":
        incomplete.append({"reason":"Missing or unresolved independent batch diversity review"})
    # Exact replicated story/material notes are not evidence of distinct visual decisions.
    for key in ("story_and_title","material_and_detail"):
        used={}
        for r in results:
            review=r.get("visual_review",{})
            if review.get("status") not in {"pass","unknown","fail"}:
                continue
            observation=" ".join(review["checks"][key]["observation"].lower().split())
            if observation in used:
                blocked.append({"reason":f"Repeated boilerplate {key} review across distinct candidates",
                                "candidate_indices":[used[observation],r["index"]]})
            else:
                used[observation]=r["index"]
    disposition="blocked" if blocked else "needs_review" if incomplete else "eligible_for_editorial_selection"
    return {
        "disposition":disposition,"candidate_count":len(candidates),"decoded_candidate_count":len(digests),
        "distinct_candidate_count":len(set(digests)),"reference_image_identity_count":reference_identity_count,
        "reference_coverage":reference_coverage,"require_studio":require_studio,
        "candidate_results":results,"blocking_reasons":blocked,"incomplete_reasons":incomplete,
        "batch_metrics":{"dominant_declared_text_alignment":text,"dominant_composition_proxy":composition,
                         "dominant_nontext_tone":tone,"low_detail_candidate_indices":low_detail,
                         "low_detail_proxy_count":len(low_detail),"risk_flags":risks,"risk_affected_candidate_sha256s":risk_bindings,
                         "perceptual_similarity_candidates":similar,"exact_duplicate_outputs":duplicates,
                         "repeated_studio_direction_groups":repeated_direction_groups},
        "batch_visual_review":review_summary,
        "limitations":list(_LIMITS),
    }
