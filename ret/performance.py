"""Matched, descriptive public-view cohort patterns; no CTR or causal estimates."""
from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from datetime import datetime, timezone

from .evidence import verify_evidence
from .patterns import discover_patterns

_SHA = re.compile(r"[0-9a-f]{64}")
_MAX_ROWS = 1000
_MAX_VIEWS = (1 << 63) - 1
_MAX_TAG_NAMES = 256
_MIN_SIDE = 5
_MIN_PEERS = 6
_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_LIMITS = [
    "This is descriptive public view-rate association, not impressions, CTR, watch time, attribution, a causal effect, or a predicted winner.",
    "Age and capture strata do not remove topic, seasonality, video format, title, channel audience, traffic source, distribution, promotion or historical thumbnail-change confounding.",
    "High means at least 2x the leave-one-out median lifetime views/day in the matched stratum; ordinary means 0.5x–1.5x inclusive. Other videos remain visible but are not compared.",
    "Each stratum fixes channel, supplied cohort, a seven-day capture bucket and approximately 1.5x publication-age band. Bucket boundaries can split nearby observations.",
    "Minimum group sizes are conservative descriptive safeguards, not statistical significance or a power calculation; no inference across strata or p-values.",
    "Explicitly observed tag presence and absence are required; omitted/unknown tags are not treated as absent. Supplied tags and metadata are not independently verified.",
    "All appearances of a thumbnail hash shared by multiple videos are excluded to avoid overweighting an image and to avoid arbitrary assignment to a single performance group.",
]


def _hash(value):
    return isinstance(value,str) and _SHA.fullmatch(value) is not None


def _date(value):
    if not isinstance(value,str):
        raise ValueError("date must be a string")
    dt=datetime.fromisoformat(value.replace("Z","+00:00"))
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _metadata(row):
    if not isinstance(row,dict):
        raise ValueError("row must be a mapping")
    sha=row["image_analysis"]["source"]["sha256"]
    if not _hash(sha):
        raise ValueError("missing valid thumbnail SHA")
    channel, video=row.get("channel"), row.get("video_id")
    if not isinstance(channel,str) or not channel.strip() or not isinstance(video,str) or not video.strip():
        raise ValueError("missing channel or video ID (folder-only data has no performance metadata)")
    cohort=row.get("cohort","")
    if not isinstance(cohort,str):
        raise ValueError("cohort must be a string")
    views=row.get("views")
    if type(views) is not int or not 0<=views<=_MAX_VIEWS:
        raise ValueError("views must be a nonnegative signed-64-bit integer")
    published=_date(row.get("published_at"))
    captured=_date(row.get("captured_at"))
    age=(captured-published).total_seconds()/86400
    if age<1:
        raise ValueError("publication age below one day or invalid")
    capture_bucket=math.floor((captured-_EPOCH).total_seconds()/(7*86400))
    # Publication-age bins deliberately narrow compared with the raw corpus.
    age_bucket=math.floor(math.log(age)/math.log(1.5))
    return {"sha256":sha,"video_id":video.strip(),"channel":channel.strip(),
            "cohort":cohort.strip(),"views":views,"age_days":age,
            "captured_at":captured.isoformat(),"published_at":published.isoformat(),
            "views_per_day":views/age,"capture_bucket":capture_bucket,"age_bucket":age_bucket}


def _families(corpus, record):
    if record is None:
        report=discover_patterns([corpus],groups=5)
        groups=report["groups"]
        origin={"kind":"computed numeric pixel families"}
    else:
        if not verify_evidence(record) or record["operation"] not in ("patterns","brief"):
            raise ValueError("family record must be verified patterns or brief evidence")
        groups=record["observations"].get("groups" if record["operation"]=="patterns" else "pattern_groups")
        origin={"kind":record["operation"],"evidence_id":record["evidence_id"]}
    if not isinstance(groups,list) or len(groups)>8:
        raise ValueError("family record requires at most eight groups")
    assignments={}
    names=set()
    for group in groups:
        name=group.get("group_id")
        members=group.get("member_sha256")
        if not isinstance(name,str) or not name or name in names or not isinstance(members,list):
            raise ValueError("invalid or duplicate visual-family ID")
        names.add(name)
        if len(members)>_MAX_ROWS:
            raise ValueError("family member count exceeds supported bound")
        for sha in members:
            if len(assignments)>=_MAX_ROWS:
                raise ValueError("total family member count exceeds supported bound")
            if not _hash(sha) or sha in assignments:
                raise ValueError("invalid or multiply assigned family-member SHA")
            assignments[sha]=name
    return assignments, names, origin


def _tags(tag_record):
    if tag_record is None:
        return {},set(),None
    if not verify_evidence(tag_record) or tag_record["operation"] not in ("annotations","semantic_tags"):
        raise ValueError("tag record must be verified annotations or semantic_tags evidence")
    observations=tag_record["observations"]
    raw=observations.get("annotations",observations.get("tags"))
    if not isinstance(raw,list) or len(raw)>_MAX_ROWS:
        raise ValueError("tag record requires up to 1000 annotations or tags entries")
    tags={}
    names=set()
    for entry in raw:
        sha=entry.get("image_sha256")
        if not _hash(sha) or sha in tags:
            raise ValueError("tag entry requires unique valid image_sha256")
        values=entry.get("tag_values",entry.get("tags",{}))
        if isinstance(values,list):
            # A list means observed present only; missing labels stay unknown.
            if any(not isinstance(v,str) or not v.strip() for v in values):
                raise ValueError("tag lists require nonempty strings")
            values={v:"present" for v in values}
        if not isinstance(values,dict):
            raise ValueError("tag_values must map tags to explicit present/absent/unknown")
        clean={}
        for name,status in values.items():
            if not isinstance(name,str) or not name.strip() or status not in ("present","absent","unknown"):
                raise ValueError("tag_values must map nonempty labels to present/absent/unknown")
            clean[name]=status
            names.add(name)
        # Standard annotation regions carry positive-only observed tag slugs.
        # Missing tags are unknown: one region does not certify full coverage.
        for region in entry.get("regions", []):
            if not isinstance(region,dict) or not isinstance(region.get("tags",[]),list):
                raise ValueError("annotation regions require a tag list when supplied")
            for name in region.get("tags",[]):
                if not isinstance(name,str) or not name.strip():
                    raise ValueError("region tags require nonempty labels")
                if clean.get(name)=="absent":
                    raise ValueError("conflicting explicit absence and observed presence")
                clean[name]="present"
                names.add(name)
        if len(names)>_MAX_TAG_NAMES:
            raise ValueError("more than 256 distinct tag names; supply a narrower controlled vocabulary")
        tags[sha]=clean
    return tags,names,tag_record["evidence_id"]


def _frequency(name,kind,high,ordinary,predicate):
    def side(rows):
        present,absent,unknown=[],[],[]
        for row in rows:
            status=predicate(row["sha256"])
            (present if status=="present" else absent if status=="absent" else unknown).append(row["sha256"])
        n=len(present)+len(absent)
        return {"present_count":len(present),"absent_count":len(absent),"unknown_count":len(unknown),
                "known_count":n,"known_coverage_fraction":n/len(rows) if rows else 0.0,
                "known_image_sha256":sorted(present+absent),
                "present_image_sha256":sorted(present),"unknown_image_sha256":sorted(unknown),
                "present_fraction":len(present)/n if n>=_MIN_SIDE else None}
    h,o=side(high),side(ordinary)
    available=h["present_fraction"] is not None and o["present_fraction"] is not None
    # Positive-only notes with omissions cannot support presence/absence
    # comparisons even when enough positive instances were recorded.
    positive_only_incomplete=(h["absent_count"]+o["absent_count"]==0 and h["unknown_count"]+o["unknown_count"]>0)
    available=available and not positive_only_incomplete
    return {"kind":kind,"name":name,"high":h,"ordinary":o,
            "fraction_difference_high_minus_ordinary":h["present_fraction"]-o["present_fraction"] if available else None,
            "status":"descriptive comparison available" if available else "insufficient explicitly known observations",
            "coverage_caution":"Comparison is restricted to explicitly known observations; omissions may be nonrandom." if h["unknown_count"]+o["unknown_count"] else None}


def compare_performance_cohorts(corpus_record:dict, pattern_record:dict|None=None,
                                tag_record:dict|None=None)->dict:
    """Compare visual-family presence and explicitly observed tag frequency
    only within narrow matched metadata strata from a verified local manifest.
    """
    if not verify_evidence(corpus_record) or corpus_record["operation"]!="corpus":
        raise ValueError("corpus_record must be verified corpus evidence")
    raw=corpus_record["observations"].get("rows")
    if not isinstance(raw,list) or len(raw)>_MAX_ROWS:
        raise ValueError("corpus observations require up to 1000 rows")
    # Always validate supplied digest envelopes even if metadata is absent.
    if pattern_record is not None and (not verify_evidence(pattern_record) or pattern_record["operation"] not in ("patterns","brief")):
        raise ValueError("family record must be verified patterns or brief evidence")
    if tag_record is not None and (not verify_evidence(tag_record) or tag_record["operation"] not in ("annotations","semantic_tags")):
        raise ValueError("tag record must be verified annotations or semantic_tags evidence")
    rows=[]
    exclusions=[]
    for index,row in enumerate(raw):
        try:
            rows.append(_metadata(row))
        except (ValueError,TypeError,KeyError,OverflowError,AttributeError) as exc:
            exclusions.append({"row_index":index,"error":str(exc)})
    hashes=Counter(r["sha256"] for r in rows)
    videos=Counter(r["video_id"] for r in rows)
    clean=[]
    for row in rows:
        if hashes[row["sha256"]]>1 or videos[row["video_id"]]>1:
            exclusions.append({"sha256":row["sha256"],"video_id":row["video_id"],
                               "error":"duplicate thumbnail hash or video ID; all duplicate occurrences excluded"})
        else:
            clean.append(row)
    result={
        "source_corpus_evidence_id":corpus_record["evidence_id"],
        "status":"no usable metadata",
        "input_row_count":len(raw),"eligible_unique_video_count":len(clean),
        "excluded_row_count":len(exclusions),"exclusions":exclusions,
        "thresholds":{"minimum_peers":_MIN_PEERS,"minimum_known_per_side":_MIN_SIDE,
                      "high_relative_views_per_day":2.0,"ordinary_relative_views_per_day":[0.5,1.5],
                      "capture_bucket_days":7,"publication_age_band_ratio":1.5},
        "pattern_source":None,"tag_source_evidence_id":None,
        "strata":[],"matched_strata_with_enough_videos":0,
        "limitations":list(_LIMITS),
    }
    if not clean:
        return result
    assignments,family_names,origin=_families(corpus_record,pattern_record)
    tag_values,tag_names,tag_id=_tags(tag_record)
    result["pattern_source"]=origin
    result["tag_source_evidence_id"]=tag_id
    strata=defaultdict(list)
    for row in clean:
        key=(row["channel"],row["cohort"],row["capture_bucket"],row["age_bucket"])
        strata[key].append(row)
    for key, members in sorted(strata.items()):
        members.sort(key=lambda r:r["sha256"])
        high,ordinary,other=[],[],[]
        # Calculate each leave-one-out median using a single deterministic
        # sorted rate list instead of re-sorting every peer list.
        ranked=sorted((row["views_per_day"],i) for i,row in enumerate(members))
        positions={index:pos for pos,(_,index) in enumerate(ranked)}
        peer_count=len(members)-1
        for index,row in enumerate(members):
            baseline=None
            if peer_count>=_MIN_PEERS:
                position=positions[index]
                def value_at(peer_index):
                    return ranked[peer_index+(peer_index>=position)][0]
                baseline=value_at(peer_count//2) if peer_count%2 else value_at(peer_count//2-1)/2+value_at(peer_count//2)/2
            row["peer_count"]=peer_count
            row["peer_median_views_per_day"]=baseline
            ratio=row["views_per_day"]/baseline if baseline else None
            row["relative_views_per_day"]=ratio
            if ratio is not None and ratio>=2:
                high.append(row)
                row["classification"]="high_relative_views"
            elif ratio is not None and 0.5<=ratio<=1.5:
                ordinary.append(row)
                row["classification"]="ordinary_relative_views"
            else:
                other.append(row)
                row["classification"]="unclassified" if ratio is None else "outside_comparison_bands"
        sufficient=len(high)>=_MIN_SIDE and len(ordinary)>=_MIN_SIDE
        frequencies=[]
        if sufficient:
            result["matched_strata_with_enough_videos"]+=1
            for name in sorted(family_names):
                frequencies.append(_frequency(name,"numeric_family",high,ordinary,
                    lambda sha:"unknown" if sha not in assignments else "present" if assignments[sha]==name else "absent"))
            for name in sorted(tag_names):
                frequencies.append(_frequency(name,"supplied_semantic_tag",high,ordinary,
                    lambda sha:tag_values.get(sha,{}).get(name,"unknown")))
        result["strata"].append({
            "channel":key[0],"cohort":key[1],"capture_bucket":key[2],"age_bucket":key[3],
            "capture_span_days":(_date(max(r["captured_at"] for r in members))-_date(min(r["captured_at"] for r in members))).total_seconds()/86400,
            "publication_age_ratio":max(r["age_days"] for r in members)/min(r["age_days"] for r in members),
            "sample_count":len(members),"high_count":len(high),"ordinary_count":len(ordinary),
            "other_count":len(other),"status":"comparison bands adequately populated" if sufficient else "insufficient matched comparison bands",
            "members":members,
            "pattern_frequencies":frequencies,
        })
    result["status"]="descriptive matched comparisons available" if any(
        f["status"]=="descriptive comparison available" for s in result["strata"] for f in s["pattern_frequencies"]
    ) else "insufficient matched samples or explicitly known patterns"
    return result
