# Reverse Engineer Thumbnail (RET)

**Version 2 studio workflow (separate development branch).** Start with [V2-WORKFLOW.md](docs/V2-WORKFLOW.md) and [V2-ART-DIRECTION.md](docs/V2-ART-DIRECTION.md) plus the [reference playbook](docs/V2-REFERENCE-PLAYBOOK.md), then use the evidence-bound studio-plan and independent batch-quality commands. The original local three-layout renderer is retained for rapid drafts, not finished cinematic art. See [V2-EVALUATION.md](docs/V2-EVALUATION.md) for actual visual evaluation and revision criteria. Version 1 remains on main. Use the [ready-to-copy ChatGPT/Codex V2 prompt](docs/CHATGPT-V2-PROMPT.md).

**Turn a large collection of reference thumbnails into evidence-backed, original new designs.** RET runs locally and is designed for coding agents such as Codex. It independently adapts the investigative architecture of [REA (Reverse Engineer Anything)](https://github.com/morluto/rea), not its software/binary analyzers.

- Accepts a folder of **400–500 images**, up to 1,000 eligible inputs, or a CSV manifest with optional real public metadata.
- Measures colors, contrast, luminance, saturation, spatial composition, edge detail, and mobile geometry.
- Prepares numbered review sheets so a visual agent can actually inspect each reference and record observed visual regions, tags, uncertainty and coverage.
- Discovers numerical style families and aggregates actual visual tags, with exact duplicates, candidate perceptual near-duplicates and corrupt inputs explicitly recorded.
- Plans multiple evidence-linked creative directions and retains three fast draft layouts; renders native 1280×720 drafts or 3840×2160 high-resolution candidates.
- Uses a flexible JSON layer renderer for bespoke designs, independently sourced authentic subject imagery and original lighting/composition.
- Retains content-addressed evidence, compares candidate measurements with reference families, and audits parent relationships and source hashes.

**Important:** computational image measurements are not semantic visual inspection. RET does not promise CTR, train an image-generation model, reproduce original layer files, or measure audience response. It is an agent-assisted workflow: Codex should actually inspect the images, study style and source relevant rights-cleared assets, then compose and critique original candidates.

For Philority: **every visible word on a generated thumbnail must be English only**, even if the video narration is Hindi. This includes labels already embedded in sourced artwork. The automatic Latin-script guard is not a language classifier; the agent must review actual English wording and sourced imagery. References may be multilingual. Do not generate humans, impersonate philosophers, copy competitor artwork, or upload anything without authorization.

## Use with Codex

Open this repository in Codex and give it your reference-folder path and video topic. For example:

> Use RET to analyze all the thumbnails in my reference folder. Actually inspect each eligible distinct image, explain what styles recur, then produce three original thumbnails for my topic. Choose an appropriate English-only caption and authentic rights-cleared assets. Show me the generated candidates and actual mobile previews, tell me any failed quality checks, and recommend the strongest one.

The project skill guides Codex through the research, annotation, original asset selection, flexible design, generation and QA. You do not have to hand-write a recipe or annotation file yourself when using a capable vision-enabled agent. If a reference is corrupted, missing, or inaccessible, report it and repair/exclude it transparently or use explicit draft mode.

## Quick start

Requires Python 3.12+, Pillow, NumPy. No subscription, paid API key, third-party REA installation, or network connection is needed for the local commands. If dependencies are missing, ask before installing. Run from this directory. Use `python -m ret --help` for exact options.

### 1. Analyze your references

Place your images in a local folder. Use a separate, existing output parent directory. The tool never overwrites existing output files.

```powershell
python -m ret doctor
python -m ret corpus "references" --out "corpus.json"
python -m ret review "references" --output-dir "review-pages"
python -m ret patterns --evidence "corpus.json" --out "patterns.json"
python -m ret dedup --evidence "corpus.json" --out "dedup.json"
```

Use the project-local [Codex skill](.agents/skills/reverse-engineer-thumbnail/SKILL.md) to actually view every eligible distinct image in manageable batches. The review manifest maps each tile to the source SHA-256. Decode coverage and visually inspected coverage are tracked separately. Create a `visual-notes.json` file with observed regions and optional concrete tags, linked to the exact SHA-256. See the skill for the schema.

```powershell
python -m ret annotations --evidence "corpus.json" --input "visual-notes.json" --out "annotations.json"
python -m ret semantics --annotations "annotations.json" --patterns "patterns.json" --out "semantic-patterns.json"
```

### 2. Render a rapid draft or bespoke thumbnail

**V2 production:** follow [the studio workflow](docs/V2-WORKFLOW.md) and bind each bespoke compose to its studio plan and direction. The commands immediately below are retained as a V1-compatible draft workflow.

Give Codex a topic, a short English caption, and, when relevant, rights-cleared authentic subject and background assets. It should choose visual mechanisms based on actual reference evidence, not reuse reference images.

```powershell
python -m ret brief "Plato and the Ring of Gyges" --title "WHO ARE YOU REALLY?" --evidence "corpus.json" --annotations "annotations.json" --out "brief.json"
python -m ret render "Plato and the Ring of Gyges" --title "WHO ARE YOU REALLY?" --brief "brief.json" --subject "assets/cleared-portrait.png" --out "variant-0.jpg" --variant 0 --record "render-0.json"
python -m ret quality "variant-0.jpg" --evidence "corpus.json" "patterns.json" --render-record "render-0.json" --out "quality-0.json"
python -m ret inspect "variant-0.jpg" --out "candidate-inspect.json" --preview "candidate-mobile.png"
```

Repeat with variants 1 and 2. The 1280×720 default is a draft; choose `--width 3840` for a 3840x2160 composition export; source artwork may be enlarged, and its native dimensions and scaling are disclosed separately. YouTube's [current long-form thumbnail guidance](https://support.google.com/youtube/answer/72431) recommends 3840×2160, and its [A/B tool](https://support.google.com/youtube/answer/16391400) evaluates actual watch-time share. Do not confuse a conservative 2 MiB project check with current YouTube upload limits.

For an original custom composition, use the [editable layer recipe](docs/LAYER-RECIPES.md) command:

```powershell
python -m ret compose "recipe.json" --brief "brief.json" --asset-root "assets" --out "bespoke.jpg" --record "bespoke.json"
```

One-command three-candidate generation after visual notes are available:

```powershell
python -m ret generate "Plato and the Ring of Gyges" --title "WHO ARE YOU REALLY?" --references "references" --annotations-json "visual-notes.json" --subject "assets/cleared-portrait.png" --output-dir "runs/gyges"
```

Use a new, existing-parent path for `--output-dir`. For a computational-only or partial-review **draft**, explicitly add `--draft` (annotations may be omitted). Add `--review-sheets` to produce numbered sheets. The run manifest and render evidence distinguish draft/complete structural reference coverage; every preset render and generate output is explicitly a rapid_layout_sketch, production_ready=false, and requires the V2 studio path for serious creative delivery. Each generated candidate retains a technical QA report and actual 320/160-pixel preview files. A successful command means candidate files were rendered, not that technical or visual checks all passed; inspect each candidate's technical_failure_count in the run manifest.

### 3. Verify and improve

```powershell
python -m ret verify "brief.json"
python -m ret audit --evidence "corpus.json" "patterns.json" "annotations.json" "semantic-patterns.json" "brief.json" "render-0.json" "quality-0.json" --out "audit.json"
```

Hash integrity protects a record from undetected content changes; it does not establish factual truth, copyright permission, or artistic quality. Auditing reports missing parent links and unverified sources. It does not confer publication readiness. Actual visual review at 320×180 and 160×90 (and optional 120px), several distinct concepts and genuine audience experiments are still necessary. See [validation protocol](docs/VALIDATION-PROTOCOL.md).

### Optional public performance evidence

A CSV manifest has columns `image,video_id,channel,title,published_at,views,captured_at,cohort` (cohort optional). Image paths must be local and relative to the manifest folder. Use real metadata only. RET compares comparable within-channel/cohort age/capture-time groups, and reports descriptive associations. Public views cannot establish CTR or a causal design effect.

```powershell
python -m ret corpus "references/catalog.csv" --out "catalog-corpus.json"
python -m ret performance --corpus "catalog-corpus.json" --out "public-view-cohorts.json"
```

### Optional local MCP server

```text
python -m ret.mcp_server --workspace PATH_TO_YOUR_APPROVED_WORKSPACE
```

The workspace-confined stdio adapter exposes studio-plan, compose and strict batch-quality along with the bounded inspection primitives to compatible clients, with both MCP 2025-11-25 and 2026-07-28 flows tested locally. No global Codex settings are changed automatically. The CLI and skill work without MCP registration.

## What was tested

- Full tree inventory of upstream REA: all 11,747 archive files hashed; selected architecture/source/tests examined in detail. This is not a claim of fully reading all nearly four million physical lines.
- Synthetic stress test: 500 full-size files including 15 exact duplicate occurrences and five malformed images; 495 readable, 480 unique, 31 review sheets; three actual JPEG renders. None counted as real competitor visual reviews.
- Real-asset proof: a public-domain photograph of a Roman copy of Plato's portrait, layered into an independent original design (full and mobile size reviewed). The initial engineering tests used synthetic fixtures; the separately [collected reference dataset](references/README.md) has since been added with confirmed public-sharing permission.
- Regression tests for evidence, coverage, duplicate/failure handling, compositing, output-reference exclusions, 4K, command integration and MCP.

Detailed architecture: [REA-ARCHITECTURE.md](docs/REA-ARCHITECTURE.md).

```text
python -m unittest discover -s tests -v
```

All references, credentials, sourced imagery, user data and generated outputs remain local unless explicitly authorized. The public repository includes the specifically authorized 420-image [reference collection](references/README.md); private generated output, credentials and research runs are excluded.
