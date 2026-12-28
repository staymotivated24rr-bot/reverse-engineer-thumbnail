# Version 2: evidence-driven thumbnail studio

Version 1 is retained on main. V2 is a creative quality workflow, not a numerical promise of 10/10. It fixes the gap between reference evidence, art direction, artwork, composition and editorial review. Fully automated local rendering is a layout sketch, not an autonomous visual artist. The project does not train a model, claim CTR, or guarantee artistic quality.

## Production procedure

1. Inspect the actual reference collection, not just metadata. The owner confirmed creator permission to share these specific 420 reference files; that is not a downstream reuse license; retain six-channel distinctions, original source metadata and exact SHA-bound visual notes. Machine decoding is not visual review. Record missing images and uncertainty.
2. Build the corpus, validate annotations, then create a topic-specific brief. Inspect each direction's actual reference hits and explain its adaptation mechanism. Avoid simply copying a thumbnail's composition, palette or asset. Use several references and contrast examples in the [reference playbook](V2-REFERENCE-PLAYBOOK.md), and reject weak matches.
3. Create a studio-plan for the requested candidate count (default 3; up to 10). It reports fewer candidates and exits nonzero if distinct evidence-linked mechanisms are insufficient. Collect additional relevant visual evidence rather than silently inventing matches. For a ten-design set, deliberately vary visual medium, subject/action, staging, light and typography; see V2-ART-DIRECTION.md.
4. Prepare original artwork before composing type. When the task is about a person, use authentic rights-cleared photos, archival illustrations or historical artworks verified at their independent source. Never create synthetic humans, including misleading generated historical likenesses. Search for real activity/environment, not just isolated headshots. For nonhuman scenes, use a capable authorized image-generation facility where available, or detailed original procedural/photographic artwork. The original source artwork is text-free when practical; independently compose the English headline in a layered recipe. Do not copy any reference thumbnail pixels. Document source URL/creator/permission/render process and hash each asset; retain full local artwork and versions. Do not upload reference collections, private data or assets to an unapproved service. No paid API or dependency installation without approval.
5. Compose each bespoke candidate with the existing layer renderer and verify the actual 1280x720 or 3840x2160 output. Rich details need to communicate at phone size (texture, purposeful interaction, coherent light and shadows, perspective and spatial depth). Distinct backgrounds are not a substitute for distinctive visual mechanism. If a simple editorial design intentionally avoids fine texture, give the reason rather than artificially adding noise. Keep titles short and English-only, including all embedded words. Do not enlarge low-resolution source art without reporting the native source size.
6. Make actual 320px and 160px previews from the final candidate JPEG. An independent reviewer (not the declared creator) must inspect each full-size and preview artifact, document concrete pass/fail/unknown observations and batch variety. The batch-quality gate binds actual bytes, preview pixels, render evidence and reviewer notes. Resolve any flagged repetition or low-detail risk with candidate-specific rationale or a targeted revision. A passed technical or reviewer declaration cannot independently prove rights, review truth, CTR or perfect artistic quality.
7. Revise actual weaknesses, preserving prior outputs, and re-run the gates on revised bytes. Fix rights, misleading identity, non-English text and mobile legibility hard blockers before recommending any candidate. Use the rubric in V2-EVALUATION.md and compare the same topic and same scale against V1 and other results. Never publish without authorization.

## Commands (local or Codex)

Reuse verified evidence only when the same references and visual notes are applicable. Generate new evidence for changed inputs.

```powershell
python -m ret brief "How to overcome distractions and stay disciplined" --title "BREAK FREE" --evidence "corpus.json" --annotations "annotations.json" --out "brief-v2.json"
python -m ret studio-plan --brief "brief-v2.json" --count 10 --out "studio-v2.json"
python -m ret compose "recipe.json" --brief "brief-v2.json" --asset-root "assets" --out "candidate.jpg" --record "candidate-render.json" --studio-plan "studio-v2.json" --direction "object-event" --art-direction-note "The original artwork adapts the reference mechanism into a concrete story-specific physical event."
python -m ret quality "candidate.jpg" --evidence "corpus.json" --render-record "candidate-render.json" --out "candidate-quality.json"
python -m ret inspect "candidate.jpg" --out "candidate-inspect.json" --preview "candidate-320.png"
python -c "from ret.metrics import make_preview; make_preview('candidate.jpg','candidate-160.png',160)"
python -m ret batch-quality --manifest "batch-manifest.json" --evidence "corpus.json" "patterns.json" "annotations.json" --visual-reviews "visual-reviews.json" --batch-review "batch-review.json" --source-map "source-map.json" --require-studio --out "batch-quality.json"
python -m ret verify "studio-v2.json"
python -m ret verify "batch-quality.json"
```

The batch manifest lives next to the verified output files (or their subdirectories) and contains:

```json
{
  "candidates": [
    {
      "path": "proofs/candidate-01.jpg",
      "preview_320": "previews/candidate-01-320.png",
      "preview_160": "previews/candidate-01-160.png",
      "render_record": "records/candidate-01-render.json",
      "brief": "briefs/candidate-01-brief.json",
      "studio_plan": "briefs/candidate-01-plan.json",
      "creator_id": "actual-candidate-creator"
    },
    {
      "path": "proofs/candidate-02.jpg",
      "preview_320": "previews/candidate-02-320.png",
      "preview_160": "previews/candidate-02-160.png",
      "render_record": "records/candidate-02-render.json",
      "brief": "briefs/candidate-02-brief.json",
      "studio_plan": "briefs/candidate-02-plan.json",
      "creator_id": "actual-candidate-creator"
    }
  ]
}
```

All candidate paths are relative to the manifest directory, with no traversal or absolute paths. Visual review files contain a list of exact output/preview SHA-256s, reviewer identity (declared independently), review timestamp and concrete checks. The batch review supplies the exact candidate SHA list, independent reviewer, timestamp, and diversity observations. A risk resolution identifies the exact affected SHA list and specific accepted-intentional/needs-revision/unknown rationale. See the review schema below; studio bindings must be present for V2 selection. A declaration of review is not independent evidence that a person or agent really saw the image. Use the command without manual notes initially to find actual risk flags. A nonzero exit with an emitted record means blocked or review still needed; don't erase that evidence. The final disposition is eligibility for editorial selection, not approval to publish. The graph audit now also validates studio-plan linkage and render studio contracts. The terminal batch-quality report can be hash-verified with verify; a recomputed signature is not an independent audit of artistic claims. Strict V2 batch mode verifies every candidate-specific brief, studio plan and rendered file, confirms all candidate topics agree, and requires complete annotation ancestry for every candidate. Supply only the relevant corpus/annotation/pattern roots as --evidence. For strict eligibility a complete source map is also required: map every expected SHA-256 to its actual local reference/annotation input, recipe, studio plan, asset and JPEG. Review the resulting studio_source_verification_complete flag and source audit. Missing mappings leave review pending; stale or unreadable supplied files block selection. Source checks authenticate bytes, not authorship or permission. A record with missing ancestry, changed bytes or a different plan cannot clear the gate.

### Review receipt schema (not a template to rubber-stamp)

For every current candidate, record an array entry with exact candidate SHA-256, exact 320/160 preview SHA-256s, actual independent reviewer ID, UTC ISO timestamp, and a checks object that has exactly these keys: mobile_readability, english_text, story_and_title, visual_hierarchy, material_and_detail, originality, reference_fit, rights_and_identity. Each value has {"status":"pass|fail|unknown","observation":"specific visible evidence or reason for unresolved question"}. Do not supply invented receipts.

For the whole set, record candidate_sha256s (all actual current output SHA-256s), reviewer_id and reviewed_at_utc, and checks with concept_variety, composition_variety and material_variety. The same exact status/observation objects apply. Read batch_metrics.risk_affected_candidate_sha256s from the first strict run. If risks appear, add risk_resolutions keyed by risk flag; each entry has candidate_sha256s (exact affected hashes), status (accepted_intentional, needs_revision or unknown), and an actual individualized observation explaining why. Intentional clean editorial or shallow-focus imagery can legitimately have low detail-proxy values. Do not manufacture high-frequency noise to satisfy a metric. Reviewers are declared identifiers, not independently authenticated identities.

### Optional MCP

The local stdio adapter exposes studio-plan, compose and batch-quality, in addition to existing inspection primitives. No global client settings are changed; explicitly start it within the approved workspace. Batch MCP defaults to strict studio mode, validates all nested manifest paths for containment, and caps input sizes. For genuinely larger batches, use the local CLI rather than bypassing the bound. The tool returns compact status and paths to evidence files instead of claiming artistic quality.

## Synchronize without overwriting Version 1

Git does not synchronize uncommitted edits. On the desktop first verify the current branch and status, review and commit intended files, then push the same version-2 branch. To retrieve remote changes, fetch and inspect them, then fast-forward pull when clean; stop on conflicts, never force-push or discard local work. Keep all generated artwork, source downloads, research runs, tokens and machine-specific files out of public commits. The 420 existing tracked, explicitly authorized reference images stay unchanged. Use git rev-parse HEAD and git ls-remote --heads origin version-2 to confirm exact commit parity. main is Version 1, preserved separately; do not merge without explicit request.

A fresh clone can inspect Version 2 with git clone --branch version-2 https://github.com/staymotivated24rr-bot/reverse-engineer-thumbnail.git.
