# First release verification (2026-12-28)

This is an engineering verification report for the initial private implementation. It does **not** claim that a real set of Philority competitor thumbnails was supplied or that audience performance was measured.

## Upstream REA research

The complete public REA source archive at commit `a6127362aa1358a3c620d1f868a5fdf5d0338f9f` was inventoried and its 11,747 member files hashed. The archive contains 11,705 UTF-8 text files and 3,990,220 physical lines (including tests, fixtures, documentation and generated/localized material), with 34 binary members and eight excluded third-party paths. Five submodule gitlinks were not fetched. All member blob identities reconciled with the Git tree (three Windows CMD files require repository-declared CRLF normalization).

The independent research team structurally sampled 68 source subsystems, deeply reviewed selected evidence, CLI/MCP, coverage, comparison, reconstruction and verification routines, and examined relevant test cases. It did not semantically read every line. No upstream code was installed or executed. See [the detailed architecture review](REA-ARCHITECTURE.md).

## Automated local tests

On Windows, Python 3.13, Pillow 13.0.0 and NumPy 2.5.5, the final local suite executed **149 tests** in 83.184 seconds: **147 passed, two skipped, zero failures**. Both skipped cases attempted to create symlink fixtures but Windows denied the fixture operation. The suite separately tests path syntax, mapped-drive/junction handling and confinement with local/mock fixtures.

Coverage includes evidence integrity and source recheck, typed annotation coverage and tags, folder and bounded CSV processing, near-duplicate hints, style-family discovery, matched public-view cohorts, native 4K, custom layer compositions, English-only visible caption guard, output preservation, semantic and quality evidence, audit closure, and real local MCP protocol subprocess requests. Successful structural verification does not prove visual truth, provenance, author identity, rights, or audience response.

## Synthetic scale tests

All image sets were generated for software testing, not scraped or presented as actual competitor references.

- Full-size 500-file mixed corpus: 495 readable files, 480 distinct hash identities, 15 exact duplicate occurrences, and five malformed inputs correctly reported; 31 review sheets and three separately hashed 1280×720 drafts. In that test the corpus phase took 52.73s, review-sheet phase 30.33s, and full test 124.02s (including fixture creation).
- Final perceptual-signature benchmark: 450 original synthetic designs, 25 resized/re-encoded versions, 20 exact copies, five malformed files, 495 readable, 475 distinct hashes. Actual image analysis took 60.689s and candidate grouping 0.154s. All 25 known re-encode pairs were found. Ten other suggested pairs involved deliberately similar but independently labeled alternatives, demonstrating why perceptual matches never justify automatic deletion or claims of identical visual design.
- Final frozen-code one-command generation: `generate --draft --review-sheets` on 500 full-size synthetic files completed in 92.02s (139.07s with fixture construction and independent checks). It retained 495 readable/480 unique, 15 duplicate occurrences and five malformed sources, made 31 numbered sheets, three distinct actual JPEGs and six actual 320/160-pixel PNG previews. All nine generated/supplemental evidence records and image/preview hashes were verified. Each candidate had zero technical failures and seven explicit manual/unknown checks; the audit correctly marked the graph complete, pipeline incomplete and not ready to publish because actual visual annotations were absent.
- Local MCP tests processed 500 separate synthetic pictures and supplied synthetic fixture notes in bounded evidence artifacts while returning compact protocol responses. Fixture notes are not real visual review.

## Creative proof and limitations

The generic initial templates were visually too repetitive. The integrated renderer was improved with data-driven family palettes/layouts, alpha-aware optical depth, native 4K, and a flexible original layer-recipe compositor. Separate actual English-only proof compositions were made using original nonhuman visuals and a public-domain photograph of a historical sculpture ([photo and rights](https://commons.wikimedia.org/wiki/File:Plato_Silanio_Louvre_Ma3654.jpg)), then visually reviewed at full size and 320/160 pixels. The image itself and local fonts are not committed here.

Quality gates explicitly preserve unknowns rather than make an arbitrary artwork or CTR claim. The next meaningful validation is the user's supplied 400–500 real thumbnail corpus, visual review of every eligible unique reference, and three independently sourced, topic-specific original candidates. See [holdout and audience-validation protocol](VALIDATION-PROTOCOL.md).
