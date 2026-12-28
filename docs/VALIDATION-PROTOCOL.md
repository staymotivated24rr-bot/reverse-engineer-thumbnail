# Validation protocol: from measured evidence to honest audience testing

**Status:** local software conformance has been exercised on synthetic fixtures, not on a real 400–500-thumbnail reference collection. The real-corpus holdout, independent editorial scoring, and audience experiment below are recipes for future authorized runs. They have not yet been executed. No competitor CTR is claimed.

This protocol keeps four questions separate:

1. Do the CLI, image analysis, source fingerprints, coverage and rendering behave correctly?
2. Do the measured and visually observed patterns generalize to unseen references?
3. Are the newly designed candidates clear, original and appropriate for the episode?
4. Which candidate actually works better with the intended YouTube audience?

Passing (1) does not establish (2), (3) or (4). A cryptographic evidence ID detects data mutation; it cannot prove that a person looked at an image, that an asset license is valid, or that an artistic explanation is right. This follows the evidence/verification separation of [REA reconstruction-readiness](https://github.com/morluto/rea/blob/main/docs/development/reconstruction-readiness.md) and its [obligation ledgers](https://github.com/morluto/rea/blob/main/docs/reference/reconstruction-obligation-ledgers.md).

## 1. Reproducible software verification

From the project root:

```powershell
python -m unittest discover -s tests -v
python -B tests/run_scale.py --report-dir validation/scale-500-new-run
```

The scale script writes to a **new** report folder; the synthetic source images live in a temporary folder and are cleaned up afterwards. Do not run it over an existing report folder. The earlier executed run is recorded in `validation/scale-500/scale-summary.json` with the original test brief, three original ring render variants, render evidence records, and a mobile comparison sheet.

### Actual earlier run (not real references)

| Check | Observed result |
|---|---:|
| Candidate files | 500 |
| Valid full-HD images | 495 |
| Unique exact SHA-256 image hashes | 480 |
| Exact duplicate files | 15 |
| Intentionally malformed images rejected | 5 |
| Non-image note skipped | 1 |
| Synthetic visual families | 8 |
| Contact sheets generated | 31 |
| Valid visual annotations | 0 of 480; incomplete |
| Brief unique-image measurement sample | 480 |
| Independent draft exports | 3 distinct 1280 × 720 JPEGs, verified output digests |
| Reference-pixel reuse test | Exact source asset rejected |

Generation: 35.76 s; corpus analysis: 52.73 s; contact sheets: 30.33 s; complete scripted path: 124.02 s. These are one machine's measured runtimes, not a speed warranty. The fixture was 22.8 MB; 500 independently sourced full-resolution photographs may be significantly larger. The engine decoded and measured full-HD originals using a bounded downsample where specified by the metric. It did not visually inspect 480 input images. No audience experiment has occurred.

Independent visual QA of the **three exported synthetic candidates**, full size and simulated mobile widths:

- Variant 0: large multi-line title on the right with a gold ring on the left; readable at 320 and 160 px.
- Variant 1: centered ring and one-line bottom title; still visible at 320 px but notably less legible at 160 px.
- Variant 2: a mirrored lateral composition with warmer background; title readable at 160 px, but concept not substantially different from variant 0.
- Earlier renderer highlighted the transparent circular subject with a blurred rectangle, which looked like a muddy square instead of natural optical illumination. This prompted an improvement request to use alpha-derived glow. Re-review subsequent renders rather than assuming that a code change fixes the artistic result.
- These were functional synthetic demonstrations; the generic illustrated ring artwork is not a sufficient publication visual for Philority.

The scale report describes the exact software snapshot run at that time. Re-run the test after implementation changes; a past report is not proof that the new code passes. The focused CLI tests also verify altered evidence rejection, mismatched source-byte rejection, refusal to overwrite, malformed input, parent linkage, and blocking reuse of exact reference bytes.

## 2. Build a legitimate actual 400–500-image reference corpus

Use images the operator has supplied or can lawfully study. Do not automatically reuse reference art in production, upload references elsewhere, or assume a public thumbnail grants a reuse license. Prefer a balanced corpus rather than only viral successes.

### Manifest and rights ledger

Maintain the minimum existing corpus CSV fields:

```text
image,video_id,channel,title,published_at,views,captured_at,cohort
```

Keep additional research metadata in a separate ledger or additional CSV fields: canonical source URL, stable channel ID, topic, duration/format, language, creator and rights status, actual capture timestamp, SHA-256, duplicate-cluster ID, split assignment, and reviewer ID. Store unknowns as unknown; do not invent views, identity, dates, rights or labels to fill a table. Folder mode is appropriate without complete video metadata. Separate short-form from long-form, and separate modern render, photography, archival artwork and illustration cohorts when useful.

Target at least 8–10 genuinely relevant creators or distinct channels if there are enough; limit over-representation by any one creator. Include both ordinary and unusually viewed uploads within each channel/topic/format, using a predeclared sampling window so the skill does not select favorable examples after measuring them.

### Remove leakage before dividing the corpus

- Deduplicate exact SHA-256 repeats. Check alternate resolutions, re-encodes, crops, cloned channel templates, variants of the same original design and repeated portraits through a local perceptual-hash/visual near-duplicate pass. **A SHA-256 match detects exact file bytes only.** The existing project does not claim automatic near-duplicate recognition from SHA alone.
- Keep all close variants of one underlying thumbnail and all images from one video or reupload family together; otherwise the system might relearn a crop of a supposedly hidden image.
- Group by creator/channel for the primary evaluation. If a near-duplicate spans channels, keep those linked groups together or exclude that example and record why.
- Freeze a manifest of grouped development and test assignments before writing the style guide. Restrict the drafting agent to development images and their notes. The independent evaluator holds back the test references.

Recommended count targets **after de-duplication**:

| Usable unique references | Development (about 80%) | Blind holdout (about 20%) |
|---:|---:|---:|
| 400 | 320 | 80 |
| 450 | 360 | 90 |
| 500 | 400 | 100 |

Group constraints take priority over an exact percentage; report actual counts and excluded/duplicate files. Tune only on a further development-only split. With few creators, perform leave-one-channel-out checks on development groups and one pre-declared creator holdout; do not pretend random thumbnail-level splitting is independent. A secondary test can leave one topic, publication period or philosopher out while controlling channel identity, but explicitly label this as a different generalization question. If assignment leaves too few channels or a style category absent from training, report that limitation and gather more authorized references rather than cherry-picking.

Keep channel-level captions and source identities from the evaluation agent during scoring unless necessary to judge authenticity. Do not include the holdout data in a Codex memory/style guide, prompt, corpus aggregate, artifact search, or shared agent context before the outputs are frozen.

### Measurement and genuine image inspection

Run the evidence pipeline separately on each split and link resulting records:

```powershell
python -m ret corpus data/development --out runs/dev-corpus.json
python -m ret review data/development --output-dir runs/dev-review
python -m ret annotations --evidence runs/dev-corpus.json --input runs/dev-notes.json --out runs/dev-annotations.json
```

The evaluator may run the equivalent commands on the holdout later; keep those files outside generator access before output selection. The operator or vision reviewer inspects every unique source, including full-size views when a tile cannot establish details, and writes concrete region notes linked to image hashes. The annotation validator measures structural coverage; no contact-sheet computation counts by itself as visual inspection. Log per-image coverage, unresolved categories, failed images, and duplicate decisions. Do not claim all 500 inspected unless the count reflects actual review.

## 3. Blind tests of new thumbnail generation

### Experimental setup

Pre-register 12–20 unpublished, topic-relevant episode prompts (e.g., virtue, perception, identity, mortality, attention, desire, myth). Make them semantically independent of the precise reference compositions. Before scoring, fix prompts, titles, allowed subject assets and any time budget. To test whether reverse-engineering guidance helps:

- **Baseline:** produce three original candidates from the same episode prompt and rights-cleared assets using a generic, no-reference-informed approach.
- **Reference-informed:** produce three original candidates with the development-only evidence from this project. Keep time budget and asset availability comparable.
- Use the unseen holdout as a comparison sample of visual-language principles, not as artwork to copy. The production agents must not inspect it during creation.
- Freeze every candidate with ID, file hash, design brief, provenance and generation condition. Do not discard weaker variants to make the test look better.
- Randomize neutral labels/order per reviewer and obscure which condition, algorithm or model generated a candidate. Recruit preferably three independent reviewers familiar with the audience's language and the channel's tone; nobody who designed a candidate should be its only judge.
- Show all three alternatives, place them in approximate feed contexts, and have reviewers score independently before discussing a preferred thumbnail. Mix baseline and informed candidates in a randomized sequence. Include counterexamples and disagreeing ratings.

Use a rubric with 1–5 anchored scores (1 = clearly fails, 3 = adequate, 5 = convincing) and a brief explanation for each low score:

| Criterion | What to judge |
|---|---|
| Story/title accuracy | Visible idea corresponds to the episode; no misleading promise. |
| Subject and composition | Clear primary focus and coherent visual hierarchy. |
| Visual language | Lighting, color, depth, texture, typography and mood fit the reference-family principles without copying a design. |
| Mobile legibility | Short, readable title or unmistakable wordless message at feed/sidebar scale. |
| Originality / visual craft | New concept, clear asset provenance, no reference pixel reuse, no obvious artifacts. |
| Candidate distinctness | Alternative concepts differ in message, subject treatment or composition, not merely hues or mirrored positions. |

Separately record hard disqualifiers: unauthorized artwork, misidentified real person, generated human contrary to Philority policy, misleading typography or title, visible alignment/crop/artifact failures, inaccessible/undefined source. Hard disqualifiers cannot be offset by high numerical ratings.

Report each criterion's per-reviewer median and range, counts of usable candidates, pair preference, and disagreement. Set acceptance targets in advance (e.g., median >=4 on mobile and story accuracy, no disqualifier, at least two substantially distinct viable variants per episode). Treat targets as editorial goals, not statistical proof or CTR. Compare informed vs baseline per episode, not as hundreds of independent samples if multiple variations share a prompt; report the fraction of paired episode wins, draws and losses, as well as sample size. If reporting uncertainty, resample at episode/group level, not at image-level duplicate or variant count. Keep holdout scores untouched until first evaluation. If a revision is made based on holdout feedback, it is no longer blind; use a fresh future holdout for claims of generalization.

An example output acceptance sequence:

```powershell
python -m ret generate "Choice and identity" --title "Who is making your choices?" --references data/development --annotations-json runs/dev-notes.json --output-dir runs/choice-reviewed
```

If source coverage is missing and only a rough mechanical preview is desired:

```powershell
python -m ret generate "Choice and identity" --title "Who is making your choices?" --references data/development --draft --review-sheets --output-dir runs/choice-draft
```

Only the structural coverage gate is independently checked. The draft flag is explicit; **a non-draft output is not automatic publication approval**. Review all rendered outputs against the actual script and rights ledger before the video goes live.

## 4. Publication preflight and mobile presentation

As checked against [YouTube's current custom-thumbnail guidance](https://support.google.com/youtube/answer/72431?hl=en) on 2026-12-28, the platform recommends 3840 × 2160 for long-form video, 16:9, JPG or PNG, minimum width 640 px; desktop uploads are limited to 50 MB and require the relevant account eligibility. Treat the project's 1280 × 720 exports as review drafts or working proofs, not the recommended full-resolution final masters. For final production, re-render the composition and typography natively at 3840 × 2160 using rights-cleared high-resolution source imagery; do not enlarge a 720p image and call that native 4K. If the approved renderer cannot output native 4K yet, keep that limitation explicit. Check the live platform again before uploading; guidance can change.

Simulate 320 × 180 mobile cards, 160–168 px sidebar suggestions, approximately 88 × 50 tiny cards, and 480 px desktop thumbnails in both light and dark feed surroundings. Also inspect full resolution for warped edges, cutouts, blur boundaries, fake glow, text overlap and compression. Test duration overlay in lower-right, title and adjacent competitors, and aspect-preserving crops. Simulated layouts are approximate; actual responsive YouTube placements vary. Allow intentionally wordless design when its focal visual still communicates the episode. Text must be checked by an actual reader of the chosen language, especially if using Hindi lettering.

## 5. Real performance evidence (only when authorized)

Public view count is **not** thumbnail click-through rate. The [public video metadata API](https://developers.google.com/youtube/data/reference/rest/v3/videos) exposes views and thumbnail metadata; [owner Analytics/Reporting APIs](https://developers.google.com/youtube/reporting/guides/authorization) require authorized private access. [YouTube’s CTR help](https://support.google.com/youtube/answer/7628154?hl=en) also explains that impression CTR only represents views arising from eligible counted impressions. A public video with many views could have benefited from topic, title, audience, distribution, traffic source, publish age, or promotion. Downloading a present-day thumbnail cannot establish which historical image was shown when the views accrued. An outlier versus same-channel, similar-age/cohort median views per day is an exploratory lead, not an A/B estimate.

Use the native [YouTube Studio experiment](https://support.google.com/youtube/answer/16391400?hl=en) (checked 2026-12-28) for actual video-level comparison, rather than sequential replacement scripts:

1. Choose eligible long-form video and use desktop Studio with advanced features. Shorts, premieres before they finish, scheduled live streams, private, kids and age-restricted/mature content are not eligible; live archives can be eligible.
2. In a project's first experiment use thumbnail-only mode with a fixed title and same video. Upload up to three materially different original variants, and use native concurrent testing. If a title or thumbnail is changed manually while it is running, the test stops. Prefer older videos first to reduce risk to the channel.
3. Use highest available resolution for all variants: YouTube indicates that a below-720p (1280 × 720) entry forces all experiment thumbnails down to 480p (854 × 480). Native 3840 × 2160 finals are preferable.
4. Let the test finish naturally (several days through about two weeks). Platform-selected winner is based on watch-time share, not CTR alone. Equivalent or inconclusive outcomes are legitimate. Do not declare winners using early small samples. YouTube may exclude a small control group from experiment calculations.
5. Record the actual test result, date range, variant hashes, exact title, watch-time share/result, and authorized impression/CTR and traffic metrics if available; mark unavailable fields unknown. Do not make up per-variant CTR.
6. Repeat on several different eligible videos rather than treating a single winner as a universal rule. Update the project-local style guidance only when evidence supports a reusable mechanism. Maintain failed/inconclusive results alongside winners to avoid selection bias.

A useful local experiment log:
```text
test_id,video_id,video_topic,title,variant_hashes,design_axis,started_at,finished_at,
youtube_result,watch_time_share_if_reported,impressions_if_available,
ctr_if_available,traffic_source_context,chosen_variant,reviewer_notes
```

An offline model may be tested for descriptive ranking against an owner's independently shared data, for example [yt-thumbnail-ctr-bench](https://github.com/adamholter/yt-thumbnail-ctr-bench), but its cross-video historical analytics do not identify the causal lift of a thumbnail. An external model's estimated CTR is not audience evidence, and deploying paid external requests or sending private owner data requires separate approval.

**Never publish a result or launch an audience experiment just because an offline test passes. The project remains local and no live tests or uploads were performed for this validation.**
