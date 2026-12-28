"""Aggregate explicitly observed visual tags; never infer them from pixels."""
from collections import defaultdict, Counter
from itertools import combinations
from .evidence import verify_evidence


def summarize_tags(annotation_record, pattern_record=None):
    """Summarize unique-image tag mentions with category/group denominators."""
    if not verify_evidence(annotation_record) or annotation_record["operation"] != "annotations":
        raise ValueError("Expected verified annotations evidence")
    report=annotation_record["observations"]
    notes=report.get("annotations")
    if not isinstance(notes,list):
        raise ValueError("Annotation report has no normalized entries")
    group_members={}
    groups={}
    if pattern_record is not None:
        if not verify_evidence(pattern_record) or pattern_record["operation"]!="patterns":
            raise ValueError("Expected verified patterns evidence")
        if set(pattern_record["parents"]) != set(annotation_record["parents"]):
            raise ValueError("Pattern and annotation evidence must use the same parent references")
        for g in pattern_record["observations"].get("groups",[]):
            gid=g["group_id"]
            if gid in groups: raise ValueError("Duplicate visual family")
            members=set(g["member_sha256"])
            if any(x in group_members for x in members):
                raise ValueError("An image belongs to multiple visual families")
            groups[gid]=members
            for x in members:group_members[x]=gid
    eligible=report.get("expected_image_count")
    if type(eligible) is not int or eligible<0:
        raise ValueError("Invalid expected image count")
    categories=defaultdict(set);tagged=defaultdict(set);mentions=defaultdict(set)
    by_image={};unknown_notes=0
    for n in notes:
        sha=n["image_sha256"]
        if sha in by_image: raise ValueError("Duplicate image annotations")
        tags=set()
        if n.get("unknown"):unknown_notes+=1
        for region in n["regions"]:
            cat=region["category"]
            categories[cat].add(sha)
            if "tags" in region:
                tagged[cat].add(sha)
            for tag in region.get("tags",[]):
                mentions[(cat,tag)].add(sha)
                tags.add(f"{cat}:{tag}")
        by_image[sha]=tags
    if len(by_image)>eligible or report.get("reviewed_image_count")!=len(by_image):
        raise ValueError("Annotation coverage counts do not match normalized entries")
    result=[]
    for (cat,tag),ids in sorted(mentions.items(),key=lambda kv:(-len(kv[1]),kv[0])):
        row={"category":cat,"tag":tag,"mention_count":len(ids),"category_observed_count":len(categories[cat]),
             "category_tag_field_present_count":len(tagged[cat]),"eligible_unique_image_count":eligible,
             "share_of_all_eligible_lower_bound":len(ids)/eligible if eligible else None,
             "observed_source_sha256":sorted(ids)}
        if groups:
            row["visual_families"]=[{"group_id":gid,"member_count":len(members),
                                    "annotated_count":len(members & by_image.keys()),
                                    "tag_mention_count":len(members & ids)}
                                    for gid,members in sorted(groups.items()) if members & ids]
        result.append(row)
    common=[f"{r['category']}:{r['tag']}" for r in result[:20]]
    common_set=set(common);pairs=Counter()
    for tags in by_image.values():
        for pair in combinations(sorted(tags & common_set),2):
            pairs[pair]+=1
    return {"eligible_unique_image_count":eligible,"annotation_count":len(notes),
            "images_with_any_tag":sum(bool(t) for t in by_image.values()),
            "images_with_explicit_unknowns":unknown_notes,
            "annotation_evidence_id":annotation_record["evidence_id"],
            "pattern_evidence_id":pattern_record["evidence_id"] if pattern_record else None,
            "tag_mentions":result,
            "frequent_tag_pairs":[{"tags":list(pair),"mention_count":n} for pair,n in pairs.most_common(50) if n>=2],
            "limitations":["A mention is an explicit reviewer-supplied tag, not an automatic classification.",
                           "A missing tag is unknown, not evidence that the trait was absent.",
                           "Category/group denominators describe reviewed source coverage; small groups are exploratory.",
                           "Tag patterns are descriptive design evidence, not evidence of CTR, causation or visual copying."]}
