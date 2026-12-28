"""Command line interface. No network or credentials required."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path
from . import __version__
from .evidence import make_evidence, read_evidence, verify_evidence, write_evidence, read_json_document, _validate_local_path_syntax, _assert_local_drive
from .text_rules import validate_english_caption


def emit(obj):
    print(json.dumps(obj, ensure_ascii=True, indent=2, allow_nan=False))


def inspect(path):
    from .metrics import analyze_image
    result = analyze_image(path)
    return make_evidence("inspect", result["source"], result["observations"], result["limitations"])


def guard_path(path):
    p=Path(path)
    _validate_local_path_syntax(str(p))
    _assert_local_drive(p)
    if os.name=="nt":
        # Inspect the explicit path's own ancestors before resolving reparse points.
        for component in (p.absolute(),*p.absolute().parents):
            if component.is_symlink() or component.is_junction():
                raise ValueError("Use the actual local path, not a symlink or junction")
    return p


def guard_arguments(args):
    for value in vars(args).values():
        if isinstance(value,Path):
            guard_path(value)
        elif isinstance(value,list):
            for item in value:
                if isinstance(item,Path):
                    guard_path(item)


def input_json(path, limit=32*1024*1024):
    return read_json_document(guard_path(path), max_bytes=limit)


def image_or_evidence(path):
    return read_evidence(path) if Path(path).suffix.lower() == ".json" else inspect(path)


def require_new(path):
    if path is None:
        return
    p=guard_path(path)
    if p.exists():
        raise FileExistsError(f"Refusing to overwrite: {path}")
    if not p.parent.is_dir():
        raise FileNotFoundError(f"Output parent directory does not exist: {p.parent}")


def sha_file(path):
    with open(guard_path(path), "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def parser():
    p = argparse.ArgumentParser(prog="ret", description="Reverse Engineer Thumbnail: local evidence-first design research")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("inspect", help="Measure one local reference image")
    s.add_argument("image", type=Path)
    s.add_argument("--out", type=Path, required=True)
    s.add_argument("--preview", type=Path)
    c = sub.add_parser("compare", help="Compare two image files or saved inspect evidence")
    c.add_argument("a", type=Path)
    c.add_argument("b", type=Path)
    c.add_argument("--out", type=Path, required=True)
    co = sub.add_parser("corpus", help="Analyze a local folder or CSV manifest (up to 1000)")
    co.add_argument("source", type=Path)
    co.add_argument("--out", type=Path, required=True)
    r = sub.add_parser("review", help="Prepare numbered contact sheets for actual visual review")
    r.add_argument("folder", type=Path)
    r.add_argument("--output-dir", type=Path, required=True)
    r.add_argument("--columns", type=int, default=4)
    r.add_argument("--rows", type=int, default=4)
    r.add_argument("--tile-width", type=int, default=320)
    a = sub.add_parser("annotations", help="Validate evidence-linked visual observations and coverage")
    a.add_argument("--evidence", nargs="+", required=True, type=Path)
    a.add_argument("--input", required=True, type=Path)
    a.add_argument("--out", required=True, type=Path)
    b = sub.add_parser("brief", help="Develop three original topic-specific design concepts")
    b.add_argument("topic")
    b.add_argument("--title", required=True)
    b.add_argument("--evidence", nargs="+", required=True, type=Path)
    b.add_argument("--annotations", type=Path)
    b.add_argument("--out", type=Path, required=True)
    g = sub.add_parser("render", help="Create a local original 1280x720 or native 4K thumbnail from a saved brief")
    g.add_argument("topic")
    g.add_argument("--title", required=True)
    g.add_argument("--brief", type=Path, required=True)
    g.add_argument("--subject", type=Path)
    g.add_argument("--background", type=Path)
    g.add_argument("--font", type=Path)
    g.add_argument("--out", type=Path, required=True)
    g.add_argument("--variant", type=int, choices=range(3), default=0)
    g.add_argument("--width", type=int, choices=(1280,3840), default=1280)
    g.add_argument("--record", type=Path)
    v = sub.add_parser("verify", help="Verify a saved evidence file's integrity")
    v.add_argument("file", type=Path)
    v.add_argument("--source", type=Path, help="Recheck the exact bytes of an inspect source")
    pa = sub.add_parser("patterns", help="Discover numeric visual families across evidence")
    pa.add_argument("--evidence", nargs="+", required=True, type=Path)
    pa.add_argument("--groups", type=int, default=5)
    pa.add_argument("--out", required=True, type=Path)
    au = sub.add_parser("audit", help="Verify a chain of evidence records, including missing parents")
    au.add_argument("--evidence", nargs="+", required=True, type=Path)
    au.add_argument("--source-map", type=Path, help="JSON map from expected SHA-256 to local file path")
    au.add_argument("--out", required=True, type=Path)
    n = sub.add_parser("generate", help="Analyze references and make three original topic-specific thumbnail drafts")
    n.add_argument("topic")
    n.add_argument("--title", required=True)
    n.add_argument("--references", required=True, type=Path)
    n.add_argument("--output-dir", required=True, type=Path)
    n.add_argument("--subject", type=Path)
    n.add_argument("--background", type=Path)
    n.add_argument("--font", type=Path)
    n.add_argument("--width", type=int, choices=(1280,3840), default=1280)
    n.add_argument("--annotations-json", type=Path, help="Actual visual reviewer annotations, linked by source SHA")
    n.add_argument("--draft", action="store_true", help="Explicitly allow measurable-only or partial visual review for drafts")
    n.add_argument("--review-sheets", action="store_true", help="Also produce numbered contact sheets")
    q = sub.add_parser("quality", help="Verify a thumbnail candidate's measurable technical/style characteristics")
    q.add_argument("image", type=Path)
    q.add_argument("--evidence", nargs="+", required=True, type=Path)
    q.add_argument("--render-record", type=Path)
    q.add_argument("--out", required=True, type=Path)
    l = sub.add_parser("compose", help="Render an original editable JSON layer recipe")
    l.add_argument("recipe", type=Path)
    l.add_argument("--brief", required=True, type=Path)
    l.add_argument("--asset-root", required=True, type=Path)
    l.add_argument("--out", required=True, type=Path)
    l.add_argument("--record", required=True, type=Path)
    l.add_argument("--studio-plan", type=Path, help="Bind production candidate to its exact V2 studio plan")
    l.add_argument("--direction", help="Select a verified studio-plan direction ID")
    l.add_argument("--art-direction-note", help="Describe how the actual new candidate adapts its direction")
    sem = sub.add_parser("semantics", help="Aggregate explicit visual tags by source and visual family")
    sem.add_argument("--annotations", required=True, type=Path)
    sem.add_argument("--patterns", type=Path)
    sem.add_argument("--out", required=True, type=Path)
    perf = sub.add_parser("performance", help="Describe matched public-view cohorts; never predicts CTR")
    perf.add_argument("--corpus", required=True, type=Path)
    perf.add_argument("--patterns", type=Path)
    perf.add_argument("--annotations", type=Path)
    perf.add_argument("--out", required=True, type=Path)
    du = sub.add_parser("dedup", help="Retain exact duplicate groups and flag candidate near-duplicates")
    du.add_argument("--evidence", nargs="+", required=True, type=Path)
    du.add_argument("--dhash-threshold", type=int, default=8)
    du.add_argument("--phash-threshold", type=int, default=10)
    du.add_argument("--out", required=True, type=Path)
    st = sub.add_parser("studio-plan", help="Plan original detailed artwork from an evidence-backed V2 brief")
    st.add_argument("--brief", type=Path, required=True)
    st.add_argument("--count", type=int, default=3)
    st.add_argument("--out", type=Path, required=True)
    bq = sub.add_parser("batch-quality", help="Review actual candidates, previews, and independent editorial observations")
    bq.add_argument("--manifest", type=Path, required=True)
    bq.add_argument("--evidence", nargs="+", type=Path, required=True)
    bq.add_argument("--visual-reviews", type=Path)
    bq.add_argument("--batch-review", type=Path)
    bq.add_argument("--source-map", type=Path, help="Exact SHA-to-local-path mapping for strict V2 source verification")
    bq.add_argument("--require-studio", action="store_true", help="Require verified candidate-specific V2 plans and complete reference graph")
    bq.add_argument("--out", type=Path, required=True)
    sub.add_parser("doctor", help="Check local dependency availability")
    return p


def generate(args):
    from .corpus import analyze_corpus, analyze_folder
    from .brief import build_brief
    from .render import render_thumbnail
    from .annotations import validate_annotations
    from .review import build_contact_sheets
    from .quality import review_candidate
    from .metrics import make_preview
    src = args.references.resolve()
    out = args.output_dir.resolve()
    require_new(out)
    if not args.draft and not args.annotations_json:
        raise ValueError("Provide actual visual annotations, or use --draft to explicitly mark computational-only drafts")
    if src.is_dir() and (out == src or src in out.parents):
        raise ValueError("Output directory must be outside the reference folder")
    is_dir = src.is_dir()
    if args.review_sheets and not is_dir:
        raise ValueError("--review-sheets requires a reference folder")
    result = analyze_folder(src) if is_dir else analyze_corpus(src)
    source = {"kind": "local-folder" if is_dir else "csv-manifest", "name": src.name}
    if not is_dir:
        source["sha256"] = sha_file(src)
    corpus = make_evidence("corpus", source, result, result.get("limitations", []))
    if not any(row.get("image_analysis") for row in result.get("rows", [])):
        raise ValueError("No readable reference images")
    report = None
    annotation_record = None
    if args.annotations_json:
        data = input_json(args.annotations_json)
        notes = data if isinstance(data, list) else data["annotations"]
        report = validate_annotations([corpus], notes)
        if not report["complete"] and not args.draft:
            raise ValueError("Reference review coverage is incomplete; use --draft or supply missing annotations")
        annotation_record = make_evidence("annotations", {"annotation_file_sha256": sha_file(args.annotations_json)}, report,
            ["Structural validation is not independent proof of actual visual inspection."], [corpus["evidence_id"]])
    brief_data = build_brief([corpus], args.topic, args.title, report["annotations"] if report else None)
    draft_only = bool(args.draft or not report or not report["complete"])
    brief_data["workflow_disposition"] = {"draft_only":draft_only,"candidate_pending_review":True,
        "visual_review_structurally_complete":bool(report and report["complete"])}
    brief = make_evidence("brief", {"topic": args.topic, "title": args.title}, brief_data,
        ["Design hypotheses are not CTR predictions; images are reference-only."],
        [corpus["evidence_id"]] + ([annotation_record["evidence_id"]] if annotation_record else []))
    out.mkdir(parents=False, exist_ok=False)
    with (out/"run-start.json").open("x",encoding="utf-8") as f:
        json.dump({"status":"started","completion_manifest":"run-manifest.json","candidate_pending_review":True},f,indent=2)
    write_evidence(out / "corpus.json", corpus)
    if annotation_record:
        write_evidence(out / "annotations.json", annotation_record)
    write_evidence(out / "brief.json", brief)
    if args.review_sheets:
        build_contact_sheets(src, out / "review-pages")
    renders = []
    (out/"previews").mkdir(exist_ok=False)
    for variant in range(3):
        path = out / f"thumbnail-{variant + 1}.jpg"
        result = render_thumbnail(path, args.topic, args.title, brief_data,
                                  args.subject, args.background, args.font, variant, args.width)
        result = dict(result)
        result.update({"output_name":path.name,"draft_only":draft_only,"candidate_pending_review":True,
                       "artwork_level":"rapid_layout_sketch","production_ready":False,"requires_studio_plan":True})
        source = {"output_sha256": sha_file(path), "name": path.name}
        record = make_evidence("render", source, result,
            ["Render is a candidate, not proof of audience preference or license."], [brief["evidence_id"]])
        write_evidence(out / f"thumbnail-{variant + 1}.json", record)
        quality=review_candidate(path,[corpus,brief],record)
        qrecord=make_evidence("quality",{"candidate_sha256":quality["candidate"]["source"]["sha256"]},quality,quality.get("limitations",[]),
                              [corpus["evidence_id"],brief["evidence_id"],record["evidence_id"]])
        write_evidence(out/f"thumbnail-{variant+1}-quality.json",qrecord)
        previews=[]
        for w in (320,160):
            preview=out/"previews"/f"thumbnail-{variant+1}-{w}.png"
            make_preview(path,preview,w)
            previews.append({"path":str(preview.relative_to(out)),"sha256":sha_file(preview)})
        renders.append({"image":path.name,"sha256":source["output_sha256"],"evidence_id":record["evidence_id"],
            "quality_evidence_id":qrecord["evidence_id"],"technical_failure_count":quality["technical_failure_count"],"previews":previews})
    manifest={"status":"candidate_images_rendered","candidate_pending_review":True,
        "artwork_level":"rapid_layout_sketch","production_ready":False,"requires_studio_plan":True,
        "output_dir":str(out),"corpus_evidence_id":corpus["evidence_id"],
        "brief_evidence_id":brief["evidence_id"],"visual_review_structurally_complete":bool(report and report["complete"]),
        "draft_only":draft_only,"thumbnails":renders,
        "note":"Review actual images at mobile size and independently verify all source rights."}
    with (out/"run-manifest.json").open("x",encoding="utf-8") as f:
        json.dump(manifest,f,indent=2,allow_nan=False)
    emit(manifest)
    return 0


def run(args):
    guard_arguments(args)
    if args.cmd in ("generate","brief","render"):
        validate_english_caption(args.title)
    if args.cmd == "generate":
        return generate(args)
    if args.cmd == "doctor":
        import PIL
        import numpy
        emit({"version": __version__, "pillow": PIL.__version__, "numpy": numpy.__version__, "network_required": False})
        return 0
    if args.cmd == "verify":
        record = read_evidence(args.file)
        if not verify_evidence(record):
            raise ValueError("Evidence integrity check failed")
        if args.source is not None:
            if record["operation"] != "inspect":
                raise ValueError("--source currently supports inspect evidence only")
            if sha_file(args.source) != record["source"]["sha256"]:
                raise ValueError("Source bytes no longer match the recorded SHA-256")
        emit({"valid": True, "source_rechecked": args.source is not None, "evidence_id": record["evidence_id"], "operation": record["operation"], "limits": "Hash integrity only; not proof of factual accuracy or manual inspection."})
        return 0
    if args.cmd == "review":
        from .review import build_contact_sheets
        result = build_contact_sheets(args.folder, args.output_dir, args.columns, args.rows, args.tile_width)
        emit({"output_dir": str(args.output_dir), "coverage": result["coverage"], "manifest": str(args.output_dir / "manifest.json")})
        return 0 if not result["coverage"]["failures"] else 2
    require_new(args.out)
    if args.cmd == "inspect":
        from .metrics import make_preview
        require_new(args.preview)
        record = inspect(args.image)
        if args.preview:
            if args.preview.resolve() == args.out.resolve():
                raise ValueError("Preview and evidence paths must differ")
            make_preview(args.image, args.preview)
    elif args.cmd == "compare":
        from .compare import compare_records
        record = compare_records(image_or_evidence(args.a), image_or_evidence(args.b))
    elif args.cmd == "corpus":
        from .corpus import analyze_folder, analyze_corpus
        is_dir = args.source.is_dir()
        result = analyze_folder(args.source) if is_dir else analyze_corpus(args.source)
        source = {"kind": "local-folder" if is_dir else "csv-manifest", "name": args.source.name}
        if not is_dir:
            source["sha256"] = sha_file(args.source)
        record = make_evidence("corpus", source, result, result.get("limitations", []))
    elif args.cmd == "patterns":
        from .patterns import discover_patterns
        records = [read_evidence(p) for p in args.evidence]
        result = discover_patterns(records, args.groups)
        record = make_evidence("patterns", {"groups_requested": args.groups}, result, result.get("limitations", []), [r["evidence_id"] for r in records])
    elif args.cmd == "audit":
        from .audit import audit_records
        records = [read_evidence(p) for p in args.evidence]
        sources = None
        if args.source_map:
            sources = {k: Path(v) for k, v in input_json(args.source_map).items()}
        result = audit_records(records, sources)
        record = make_evidence("audit", {"record_count": len(records)}, result, ["Audit verifies declared records and sources, not visual truth or rights."], [r["evidence_id"] for r in records])
    elif args.cmd == "annotations":
        from .annotations import validate_annotations
        records = [read_evidence(p) for p in args.evidence]
        data = input_json(args.input)
        annotations = data if isinstance(data, list) else data["annotations"]
        report = validate_annotations(records, annotations)
        record = make_evidence("annotations", {"annotation_file_sha256": sha_file(args.input)}, report,
                               ["Structural validation cannot establish that a person or model actually viewed the images."],
                               [r["evidence_id"] for r in records])
    elif args.cmd == "brief":
        from .brief import build_brief
        records = [read_evidence(p) for p in args.evidence]
        ann = None
        if args.annotations:
            existing = read_evidence(args.annotations)
            if existing["operation"] != "annotations":
                raise ValueError("--annotations requires validated annotations evidence")
            if not set(existing.get("parents", [])).issubset({r["evidence_id"] for r in records}):
                raise ValueError("Annotation evidence was built from a different reference set; provide its parents as --evidence")
            ann = existing["observations"].get("annotations")
        result = build_brief(records, args.topic, args.title, ann)
        record = make_evidence("brief", {"topic": args.topic, "title": args.title}, result,
                               ["Design hypotheses are not measured CTR or causal conclusions.",
                                "Reference images are for study, not reusable artwork."],
                               [r["evidence_id"] for r in records] + ([existing["evidence_id"]] if args.annotations else []))
    elif args.cmd == "dedup":
        from .dedup import cluster_duplicates
        records=[read_evidence(p) for p in args.evidence]
        result=cluster_duplicates(records,args.dhash_threshold,args.phash_threshold)
        record=make_evidence("dedup",{"dhash_threshold":args.dhash_threshold,"phash_threshold":args.phash_threshold},result,result.get("limitations",[]),[r["evidence_id"] for r in records])
    elif args.cmd == "performance":
        from .performance import compare_performance_cohorts
        corpus = read_evidence(args.corpus)
        pat = read_evidence(args.patterns) if args.patterns else None
        ann = read_evidence(args.annotations) if args.annotations else None
        result = compare_performance_cohorts(corpus, pat, ann)
        record = make_evidence("performance", {"corpus_evidence_id": corpus["evidence_id"]}, result, result.get("limitations", []),
            [r["evidence_id"] for r in (corpus,pat,ann) if r is not None])
    elif args.cmd == "semantics":
        from .semantics import summarize_tags
        ann = read_evidence(args.annotations)
        pat = read_evidence(args.patterns) if args.patterns else None
        result = summarize_tags(ann, pat)
        record = make_evidence("semantics", {"annotation_evidence_id": ann["evidence_id"]}, result, result["limitations"],
            [ann["evidence_id"]] + ([pat["evidence_id"]] if pat else []))
    elif args.cmd == "studio-plan":
        from .studio import build_studio_plan
        brief = read_evidence(args.brief)
        result = build_studio_plan(brief, args.count)
        record = make_evidence("studio-plan", {"brief_evidence_id": brief["evidence_id"], "count": args.count}, result,
            ["A plan is only a hypothesis, not generated art or evidence of creative success."], [brief["evidence_id"]])
    elif args.cmd == "batch-quality":
        from .batch_quality import review_batch, MAX_BATCH
        records = [read_evidence(p) for p in args.evidence]
        manifest = input_json(args.manifest)
        candidates = manifest["candidates"]
        if not isinstance(candidates, list) or not 2 <= len(candidates) <= MAX_BATCH:
            raise ValueError(f"Manifest must contain 2 through {MAX_BATCH} candidates")
        parent = args.manifest.resolve().parent
        candidate_records = []
        for row in candidates:
            if not isinstance(row, dict):
                raise ValueError("Each manifest candidate must be an object")
            record_paths = {}
            for field in ("path", "preview_320", "preview_160", "render_record", "brief", "studio_plan"):
                if row.get(field) is None:
                    continue
                rel = Path(row[field])
                if rel.is_absolute() or rel.drive or ".." in rel.parts:
                    raise ValueError("Candidate paths must be relative to the manifest directory")
                path = guard_path(parent / rel).resolve(strict=True)
                if not path.is_relative_to(parent):
                    raise ValueError("Candidate path escapes manifest directory")
                if field in ("render_record", "brief", "studio_plan"):
                    value = read_evidence(path)
                    record_paths[field] = path
                    row[field] = value
                    candidate_records.append(value)
                else:
                    row[field] = path
            brief = row.pop("brief", None)
            plan = row.pop("studio_plan", None)
            if args.require_studio:
                if not brief or not plan or not row.get("render_record"):
                    raise ValueError("V2 manifest candidate requires brief, studio_plan and render_record")
                from .studio import bind_studio_direction
                render = row["render_record"]
                contract = render["observations"].get("studio_contract", {})
                if render["operation"] != "render" or not isinstance(contract, dict):
                    raise ValueError("V2 candidate does not provide valid render evidence and contract")
                if render["parents"] != [brief["evidence_id"], plan["evidence_id"]] or render["source"].get(
                    "studio_plan_sha256") != sha_file(record_paths["studio_plan"]):
                    raise ValueError("V2 manifest render does not bind the actual brief and studio plan")
                if bind_studio_direction(brief, plan, contract.get("direction_id"), contract.get("declared_adaptation")) != contract:
                    raise ValueError("V2 manifest render has invalid studio contract")
        visual = input_json(args.visual_reviews) if args.visual_reviews else None
        batch = input_json(args.batch_review) if args.batch_review else None
        result = review_batch(candidates, records, visual, batch, require_studio=args.require_studio)
        if args.source_map and not args.require_studio:
            raise ValueError("--source-map is supported with --require-studio")
        if args.require_studio:
            topics = {" ".join(r["observations"].get("topic", "").split()).casefold()
                      for r in candidate_records if r["operation"] == "render"}
            if len(topics) != 1 or not next(iter(topics), ""):
                result["blocking_reasons"].append({"reason":"V2 candidate selection must refer to the same topic"})
                result["disposition"] = "blocked"
            from .audit import audit_records
            source_map = None
            if args.source_map:
                declared = input_json(args.source_map)
                if not isinstance(declared, dict) or len(declared) > 5000 or any(not isinstance(v, str) for v in declared.values()):
                    raise ValueError("Source map must be a bounded digest-to-path object")
                source_map = {k: Path(v) for k, v in declared.items()}
            chain = audit_records(list({r["evidence_id"]: r for r in records + candidate_records}.values()), source_map)
            result["studio_source_verification_complete"] = chain["source_verification_complete"]
            if not chain["source_verification_complete"]:
                mismatch = any(c["status"] in {"stale", "unavailable", "error"} for c in chain.get("source_checks", []))
                if mismatch:
                    result["blocking_reasons"].append({"reason":"Actual source file bytes stale or unreadable"})
                    result["disposition"] = "blocked"
                else:
                    result["incomplete_reasons"].append({"reason":"Strict V2 source verification requires a complete --source-map and matching files"})
                    if result["disposition"] != "blocked":
                        result["disposition"] = "needs_review"
            result["studio_graph_complete"] = chain["graph_complete"]
            result["studio_annotation_coverage_complete"] = chain["annotation_coverage_complete"]
            candidate_render_ids = {r["evidence_id"] for r in candidate_records if r["operation"] == "render"}
            covered_render_ids = {r["evidence_id"] for r in chain.get("render_coverage", [])
                if r.get("annotation_coverage_complete")}
            result["studio_all_candidate_renders_covered"] = candidate_render_ids == covered_render_ids
            if not chain["graph_complete"] or not chain["annotation_coverage_complete"] or candidate_render_ids != covered_render_ids:
                result["blocking_reasons"].append({"reason":"V2 reference/annotation/brief/studio/render graph incomplete for one or more candidates"})
                result["disposition"] = "blocked"
        source = {"manifest_sha256": sha_file(args.manifest)}
        if args.visual_reviews:
            source["reviews_sha256"] = sha_file(args.visual_reviews)
        if args.batch_review:
            source["batch_review_sha256"] = sha_file(args.batch_review)
        if args.source_map:
            source["source_map_sha256"] = sha_file(args.source_map)
        record = make_evidence("batch-quality", source, result, result["limitations"],
            sorted({r["evidence_id"] for r in records + candidate_records}))
    elif args.cmd == "quality":
        from .quality import review_candidate
        records = [read_evidence(p) for p in args.evidence]
        render_record = read_evidence(args.render_record) if args.render_record else None
        result = review_candidate(args.image, records, render_record)
        record = make_evidence("quality", {"candidate_sha256": result["candidate"]["source"]["sha256"]}, result,
            ["Numerical fit and technical checks are not semantic equivalence, artistic quality, or CTR."],
            [r["evidence_id"] for r in records] + ([render_record["evidence_id"]] if render_record else []))
    elif args.cmd == "compose":
        from .compositor import render_recipe
        require_new(args.record)
        if args.record.resolve() == args.out.resolve():
            raise ValueError("Image and evidence paths must differ")
        brief = read_evidence(args.brief)
        if brief["operation"] != "brief":
            raise ValueError("--brief requires brief evidence")
        recipe = input_json(args.recipe,1024*1024)
        if any(recipe.get(k) != brief["source"].get(k) for k in ("topic","title")):
            raise ValueError("Recipe topic/title must match the brief")
        contract = None
        studio = None
        studio_args = (args.studio_plan, args.direction, args.art_direction_note)
        if any(studio_args):
            if not all(studio_args):
                raise ValueError("Supply studio-plan, direction, and art-direction-note together")
            from .studio import bind_studio_direction
            studio = read_evidence(args.studio_plan)
            contract = bind_studio_direction(brief, studio, args.direction, args.art_direction_note)
        result = render_recipe(recipe, args.asset_root, args.out, brief["observations"])
        source = {"output_sha256": sha_file(args.out), "name": args.out.name, "recipe_sha256": sha_file(args.recipe)}
        if contract:
            result["studio_contract"] = contract
            source["studio_plan_sha256"] = sha_file(args.studio_plan)
        record = make_evidence("render", source, result, result["limitations"],
                               [brief["evidence_id"]] + ([studio["evidence_id"]] if studio else []))
        write_evidence(args.record, record)
        emit({"image": str(args.out), "record": str(args.record), "sha256": source["output_sha256"], "evidence_id": record["evidence_id"]})
        return 0
    elif args.cmd == "render":
        from .render import render_thumbnail
        require_new(args.record)
        if args.record and args.record.resolve() == args.out.resolve():
            raise ValueError("Image and evidence paths must differ")
        brief = read_evidence(args.brief)
        if brief["operation"] != "brief":
            raise ValueError("--brief requires brief evidence")
        if brief["source"].get("topic") != args.topic or brief["source"].get("title") != args.title:
            raise ValueError("Render topic/title must match the verified brief; regenerate the brief for a new topic")
        result = render_thumbnail(args.out, args.topic, args.title, brief["observations"], args.subject,
                                  args.background, args.font, args.variant, args.width)
        source = {"output_sha256": sha_file(args.out), "name": args.out.name}
        result = dict(result)
        result["output_name"] = args.out.name
        result.update({"artwork_level":"rapid_layout_sketch","production_ready":False,"requires_studio_plan":True})
        record = make_evidence("render", source, result, ["Rendered locally. This is not evidence of audience preference."], [brief["evidence_id"]])
        if args.record:
            write_evidence(args.record, record)
        emit({"image": str(args.out), "sha256": source["output_sha256"], "result": result, "evidence_id": record["evidence_id"]})
        return 0
    else:
        raise ValueError("Invalid command")
    write_evidence(args.out, record)
    obs = record.get("observations", {})
    summary = {"evidence_id": record["evidence_id"], "operation": record["operation"], "out": str(args.out)}
    if args.cmd == "corpus":
        summary["coverage"] = {k: obs[k] for k in ("row_count", "candidate_image_count", "failed_image_count", "success_count", "failure_count", "coverage") if k in obs}
    if args.cmd == "annotations":
        summary["coverage"] = {k: obs[k] for k in ("expected_image_count", "reviewed_image_count", "coverage_percent", "complete") if k in obs}
    if args.cmd == "audit":
        summary["status"]=obs.get("status")
        summary["pipeline_complete"]=obs.get("pipeline_complete",False)
        summary["ready_for_publish"]=False
    if args.cmd == "quality":
        summary["technical_failure_count"]=obs.get("technical_failure_count")
        summary["unknown_check_count"]=obs.get("unknown_check_count")
    if args.cmd in ("studio-plan", "batch-quality"):
        summary["disposition"] = obs.get("disposition")
        summary["candidate_count"] = obs.get("candidate_count", obs.get("planned_count"))
    emit(summary)
    if args.cmd == "batch-quality":
        return 0 if obs.get("disposition") == "eligible_for_editorial_selection" else 2
    if args.cmd == "studio-plan":
        return 0 if obs.get("disposition") == "actionable_hypotheses" else 2
    return 2 if args.cmd == "quality" and obs.get("technical_failure_count",0)>0 else 0


def main():
    try:
        return run(parser().parse_args())
    except (ValueError, OSError, KeyError, TypeError, ImportError) as exc:
        print(f"ret: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
