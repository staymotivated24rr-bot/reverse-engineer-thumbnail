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


# V2: bounded retrieval of observable mechanisms, not an aesthetic or CTR model.
# Terms are an explicit, inspectable vocabulary; a hit is a lexical clue only.
_STOP = {"a","an","the","and","or","to","of","in","on","it","is","are","as",
         "by","be","you","your","how","what","why","when","with","for","from",
         "that","this","can","could","will","should","do","does","stay","get","no","not","without",
         "who","were","would","if","nobody","thing","change","overcome","embrace","one","new","really","make","way","best","act"}

def _words(value):
    tokens = re.findall(r"[a-z0-9]+", str(value).lower())
    result = set()
    for token in tokens:
        if len(token) > 4 and token.endswith("ies"):
            token = token[:-3] + "y"
        elif len(token) > 4 and token.endswith("s") and not token.endswith("ss"):
            token = token[:-1]
        if token in {"disciplined", "disciplining"}:
            token = "discipline"
        if token in {"distracted", "distracting"}:
            token = "distraction"
        if token in {"morally", "morality"}:
            token = "moral"
        if token in {"invisible", "unseen"}:
            token = "invisibility"
        if token in {"lonely"}:
            token = "loneliness"
        if token in {"alone", "solitary"}:
            token = "solitude"
        if token not in _STOP and len(token) > 1:
            result.add(token)
    return result

def _observable_phrase(region):
    """Exclude short explicit negations from positive lexical retrieval.

    This deliberately errs toward lower recall and is not natural-language
    understanding. Literal notes remain untouched as evidence.
    """
    literal = str(region.get("literal_content", ""))
    literal = re.sub(r"(?i)\b(?:no|without|not)\s+(?:[a-z]+[- ]+){0,2}[a-z]+", " ", literal)
    literal = re.sub(r"(?i)\b[a-z]+\s+(?:not visible|absent|missing)\b", " ", literal)
    positive_tags = [tag for tag in region.get("tags", [])
                     if not tag.startswith(("no-", "without-")) and not tag.endswith("-free")]
    return literal + " " + " ".join(positive_tags)


_THEMES = (
    ("gyges", "gyges invisibility invisible unseen moral ring",
     "ring shadow hidden reflection witness choice temptation moral conscience gold",
     "The thought experiment asks whether a person chooses right action when no one can see. Make invisibility and the moral choice distinct, not an unrelated magical ring."),
    ("solitude", "solitude loneliness lonely solitary alone isolation",
     "solitude loneliness isolated quiet empty chair bench window reader reading crowd companionship",
     "Distinguish chosen, meaningful solitude from unwanted loneliness. Do not equate being alone with misery."),
    ("attention", "attention distraction discipline focus habit productivity procrastination scroll concentration",
     "phone notification screen work task reading book desk time control signal noise routine concentration lens",
     "A real task competing with interruption; the ability to direct attention, not merely a decorative device."),
    ("identity", "identity self ego consciousness personality authenticity",
     "mirror reflection face mask portrait crowd shadow self awareness",
     "A visible difference between how a person appears and what the story reveals."),
    ("knowledge", "truth knowledge reality perception wisdom rationalism philosophy plato cave illusion",
     "eye mirror light book shadow portrait question maze proof illusion image",
     "An observable tension between what seems true and what can be understood."),
    ("agency", "freedom control choice influence manipulation autonomy power",
     "chains puppet hands door path choice barrier crowd clock control",
     "A concrete moment of constraint or deliberate choice rather than generic power imagery."),
    ("time", "time death mortality aging immortality life eternity",
     "clock hourglass ageing stages calendar lifetime candle sand",
     "Time or change made tangible with a specific physical event."),
    ("emotion", "anxiety fear stress pain depression trauma emotion loneliness",
     "face expression isolation crowd shadow hands room light calm",
     "A relatable, specific emotional state conveyed through action and environment."),
    ("ethics", "ethics virtue morality justice good evil courage aristotle",
     "choice action hand person balance scale dilemma reward consequence",
     "A meaningful action with a visible consequence rather than a moralizing icon."),
    ("meaning", "meaning purpose nihilism existential happiness suffering desire",
     "person isolation space path question object choice crowd emptiness",
     "The central question made concrete by an identifiable situation."),
)

# The proposals vary in shot structure, material, depth, and visual hierarchy,
# not merely in accent colors or a different noun in the same template.
_MECHANISMS = (
    ("documentary-action", "Documentary decision in motion",
     "hand hands reading writing desk working phone laptop portrait closeup realistic photograph human face expression action gesture",
     "A genuine human action dominates the near foreground; use a motivated over-the-shoulder or tight side angle. Keep the competing cue smaller, out of focus or just outside the action.",
     "Tactile real-world material, skin and paper texture only from an independently rights-cleared photograph; believable practical light, directional shadow and a clear silhouette.",
     "Short bold or restrained editorial type in an actual quiet part of the photo; do not force a giant title block.",
     "Do not use a generic stock person posing at camera or a separate icon floating beside the photo."),
    ("visual-dilemma", "Two competing visual worlds",
     "split comparison mirror reflection before after opposing opposite transformation dilemma transition",
     "Use a contrast in space, lighting or action that is physically intelligible across the canvas. Balance two visual states with a clear connecting boundary; do not require a centered divider.",
     "Two deliberately distinct material/light states; consistent perspective or action across the transition so the opposition feels motivated.",
     "Let the visual contrast do the explanation, and place a concise readable caption in an unused strip or corner.",
     "Avoid a generic before/after template, a merely recolored pair of identical objects or fake data."),
    ("object-event", "Physical metaphor with a visible event",
     "object brain clock hourglass lens prism glass sphere device mechanism light rays energy glowing macro",
     "Stage one unmistakable nonhuman hero undergoing an event: opening, resisting, focusing, breaking or transforming. Include visual consequence and a grounded foreground/background relationship.",
     "Use tangible material, accurate shape, depth and physically motivated reflected light; macro focus on the actual event, not a flat floating symbol.",
     "Choose bold compact type only where the event remains unobscured; one word may be given contrast.",
     "Avoid an isolated icon, random particles, featureless plastic geometry or a decorative glowing orb with no narrative event."),
    ("pattern-break", "The exception in a repeated field",
     "crowd repeated repetition isolated outsider alone pattern break row swarm faceless many",
     "Build a field of repeated forms or contexts with one obvious break in color, orientation or action. Use diagonal or centered repetition; the exception should be instantly legible.",
     "Use a coherent repeating world with one intentional contrast and depth ordering. If people are present, use existing rights-cleared photos, never generated humans.",
     "Headline may sit above the field or use a text-light design; keep the visual exception independent of words.",
     "Avoid copying a creator's distinctive mannequin style, lineup, or exact repeated arrangement."),
    ("scale-enclosure", "Immersive miniature-versus-world",
     "tiny giant scale maze labyrinth tunnel depth receding perspective enclosure trap massive miniature beam",
     "Compose a wide spatial shot with one bright, smaller focal element within a larger physical world. Use occlusion, perspective and one legible route or aperture.",
     "Cinematic dimensional surfaces, motivated light shaft or aperture and graduated atmosphere; foreground, middle ground and background must be distinguishable.",
     "Use small or medium high-contrast text in the existing negative space, or a deliberate text-free visual if legible.",
     "Avoid a flat maze symbol or arbitrary cosmic scenery that does not communicate the story."),
    ("illustrated-diagram", "Handcrafted editorial explanation",
     "illustration illustrated sketch drawing ink paper whiteboard hand drawn painted engraving",
     "Use an original illustrated scene with one meaningful transformation or relationship. Let visual line weight, diagram flow and imperfect paper texture organize the story.",
     "Ink, pencil, gouache or engraved marks on textured paper, with one measured accent color. Shadows and tactile detail separate this from standard vector clip art.",
     "Bold compact title integrated into the reading order; short annotation arrows only if semantically useful.",
     "Avoid generic stock icons, sterile vector blocks or a reproduction of another creator's drawing."),
    ("cinematic-light", "Atmosphere as a story contrast",
     "spotlight rim backlight glow glowing luminous soft focus blur blurred haze mist fog bokeh shadow highlight beam",
     "Choose one motivated dramatic source of light that separates the important visual from competing cues; include a tangible subject/action, not atmosphere alone.",
     "Localized lens diffusion, believable shadow falloff, reflections and selective depth of field. The key subject remains sharp at small size.",
     "Caption can occupy an existing dim or bright negative-space region; avoid text over the lighting focal point.",
     "Do not blanket the canvas in bloom, rely on a token halo, or substitute atmospheric color for narrative meaning."),
    ("data-graphic", "One explanatory graphic with consequence",
     "chart graph diagram arrow pointer timer percentage labels scale tiers pyramid warning interface waveform",
     "Make one original demonstrative graphic with a clear state change or relation, anchored in the video's actual explanation. Arrange the visual in a top-to-bottom or diagonal reading order.",
     "Use a consistent documentary graphic system and measured edge/line weight; no fabricated percentages, timestamps, scores or claims.",
     "Use concise headline or label hierarchy; explanatory graphics should not need tiny unreadable annotations.",
     "Avoid fake statistics, cluttered dashboards or copying distinctive platform UI and logos."),
    ("mixed-media", "Editorial mixed-media tableau",
     "historical archival vintage painting artwork collage bust statue engraving parchment manuscript layered",
     "Build an original layered tableau from independently rights-cleared authentic art or objects, one sharp hero and softer evidence fragments with deliberate perspective.",
     "Tactile photographic paper, stone, painted surfaces or real historical texture; coherent light and restrained overlays. Verify identity of any named person.",
     "Choose editorial serif or bold sans treatment according to visual hierarchy; caption must sit away from artifact labels.",
     "Avoid a moodboard pasted into a thumbnail, false historical depiction or unauthorized portrait/asset reuse."),
    ("minimal-symbol", "Minimal editorial negative-space statement",
     "minimal negative space sparse blank plain quiet clean empty",
     "Use purposeful empty space and an unmistakable visual event or gesture; composition may be centered, top-weighted or asymmetric instead of text-left/object-right.",
     "A deliberately limited palette, subtle tactile material and one sharp focal edge; visual contrast must communicate without sparkle or confetti.",
     "One concise caption, preferably integrated with the object/action; preserve mobile clarity and badge zone.",
     "Avoid the repetitive navy gradient/amber icon formula or generic business presentation styling."),
)

_MECHANISM_CATEGORIES = {
    "documentary-action": {"subject", "composition", "background"},
    "visual-dilemma": {"composition", "graphics", "subject", "background"},
    "object-event": {"subject", "graphics", "effects"},
    "pattern-break": {"subject", "composition", "background"},
    "scale-enclosure": {"subject", "graphics", "composition", "background"},
    "illustrated-diagram": {"subject", "graphics", "background", "composition"},
    "cinematic-light": {"lighting", "effects", "background", "subject"},
    "data-graphic": {"graphics", "text", "composition"},
    "mixed-media": {"background", "graphics", "subject", "composition"},
    "minimal-symbol": {"composition", "background"},
}
_WEAK_RELATED_TERMS = {"screen", "time", "work", "control", "noise", "signal", "light", "object",
                       "face", "eye", "hand", "hands", "room", "shadow", "portrait", "crowd",
                       "ring", "gold", "choice", "chair", "window"}
_AMBIGUOUS_DIRECT_TERMS = {"ring", "light", "face", "eye", "hand", "shadow", "work", "time", "screen", "oil"}
_PRIMARY_FAMILIES = {
    "documentary-action": "action-and-light", "cinematic-light": "action-and-light",
    "object-event": "spatial-metaphor", "scale-enclosure": "spatial-metaphor", "pattern-break": "spatial-metaphor",
    "visual-dilemma": "editorial-relationship", "illustrated-diagram": "editorial-relationship",
    "data-graphic": "editorial-relationship", "mixed-media": "editorial-relationship",
    "minimal-symbol": "editorial-relationship",
}
_NONPHOTO_CUES = {"cartoon", "illustrated", "illustration", "mannequin", "sketch", "doodle", "animated"}
_ACTION_CUES = {"hand", "hands", "hold", "holds", "holding", "reading", "writing", "desk", "working", "phone", "laptop", "gesture", "posture", "action"}

_ATTENTION_SCENES = {
    "documentary-action":"A real hand moves a phone face-down while another opens a notebook under practical light; photograph the moment of choosing work.",
    "visual-dilemma":"Contrast an interrupted writing surface with the same tangible task continuing undisturbed; show the change in action, not only colors.",
    "object-event":"Make a physical optical lens gather scattered light into one sharp line across a page; stage the focus event with glass, texture and a visible consequence.",
    "pattern-break":"A single clearly illuminated task surface breaks a repetitive environment of competing screens or signal cards; depict repeated objects, not synthetic people.",
    "scale-enclosure":"A small purposeful work space or lit page sits within an oppressive environment of competing pathways; a coherent lit route makes escape legible.",
    "illustrated-diagram":"An original hand-drawn line emerges from dense tangled marks and continues to one completed task; use tactile paper and deliberate line density.",
    "cinematic-light":"Practical warm desk light illuminates a completed task while cool blurred interruptions remain in a separate plane; show believable light on the subject.",
    "data-graphic":"One completed action and many interrupted signals contrast using a truthful illustrative sequence; no invented screen-time figures.",
    "mixed-media":"A real marked book, notes, analog timer and silenced device form a coherent still life with visible change from interruption to a chosen task.",
    "minimal-symbol":"A single marked task or physical focal beam remains sharp while competing peripheral cues recede; use quiet editorial space instead of another isolated phone icon.",
}

_GYGES_SCENES = {
    "documentary-action": "Photograph genuine hands pausing over a small ring and an unattended object; show choice and restraint rather than an invented portrait or alleged historical scene.",
    "visual-dilemma": "Place the same physical ring and an everyday ethical choice in two conditions: witnessed and unwitnessed, with a clear contrast in shadows or visibility.",
    "object-event": "An original gold ring casts a tangible shadow as its owner remains absent; a small nearby object left untouched makes the question of unseen conduct legible.",
    "pattern-break": "Repeat ordinary social cues around one conspicuous empty place where a decision could be made unobserved; separate the symbol from a false depiction of historical events.",
    "scale-enclosure": "A tiny illuminated ring rests within a much larger shadowy space with two possible routes, expressing the moral choice rather than a generic cavern icon.",
    "illustrated-diagram": "Use original ink illustration of one ring and two possible choices, with an open/closed witness motif. Keep each branch legible without fake statistics.",
    "cinematic-light": "Stage a physical ring in a narrow shaft of practical light, with a sharply defined shadow and one untouched everyday object; make secrecy visible through light and occlusion.",
    "data-graphic": "Make an original explanatory comparison: the same ethical action with and without a visible witness. Use qualitative imagery, no invented percentages.",
    "mixed-media": "Use an independently verified rights-cleared historic portrait or bust of Plato only if relevant; juxtapose it with an original ring still life rather than pretending the ring is historical.",
    "minimal-symbol": "Isolate a physical ring and one unmistakable shadow or absent reflection as a concise metaphor for unseen choice; leave meaningful space around the event.",
}

_SOLITUDE_SCENES = {
    "documentary-action": "Source an authentic photograph of a lone reader or person deliberately enjoying a quiet window-side activity; show agency and calm rather than automatically depicting distress.",
    "visual-dilemma": "Contrast a room that feels neglected with the same quiet space deliberately occupied by a meaningful activity; use warm practical light and an observable choice, not a simplistic sad-versus-happy face.",
    "object-event": "Stage a single occupied reading place or cup beside an empty chair, with tactile evidence of intentional activity and a clear opening to the outside.",
    "pattern-break": "A quiet occupied place breaks a monotonous repeated social environment; make its calm distinct rather than representing every lone figure as abandoned.",
    "scale-enclosure": "Compose a broad room, bench or landscape with one genuine rights-cleared small person or tangible occupied place, using a bright open route and breathable space.",
    "illustrated-diagram": "Create original paper or ink illustration of a quiet island of purposeful activity separated from more crowded marks; depict the difference between chosen solitude and unwanted isolation.",
    "cinematic-light": "Warm window light falls onto a book and an occupied chair while the remaining room is gently dim; use quiet depth rather than ominous shadows alone.",
    "data-graphic": "Use a qualitative relational diagram contrasting chosen alone time and unwanted isolation, with distinct tangible situations and no fabricated wellness statistics.",
    "mixed-media": "Source independently rights-cleared authentic artwork or a real still life of solitary activity, using tactile paper and subtle light; avoid romanticizing distress.",
    "minimal-symbol": "One chair, open book and quiet window light communicate purposeful solitude; leave a generous calm field and keep the real focal object sharply readable.",
}

_GENERAL_ACTION = {
    "documentary-action": "Choose a single culturally appropriate real-world action showing the premise at its turning point; specify hand/subject/foreground interaction from the actual script.",
    "visual-dilemma": "Show two concrete alternative states of that premise linked by one repeated setting or gesture, with a distinct narrative consequence.",
    "object-event": "Select a tangible original nonhuman metaphor directly named or justified by the premise, and show it undergoing a meaningful physical event in a real material context.",
    "pattern-break": "Identify a repeated behavior or setting within the premise, then show one visible exception through different orientation, placement or action.",
    "scale-enclosure": "Identify the premise's larger environment or constraint and stage one smaller tangible subject in an intelligible spatial route, aperture or barrier.",
    "illustrated-diagram": "Create an original paper/ink illustration of one relationship or transition explicitly described by the premise rather than using a generic diagram.",
    "cinematic-light": "Stage a tangible subject or action central to the premise in practical directional light, with depth and a motivated revelation of its surroundings.",
    "data-graphic": "Identify an actual qualitative sequence, comparison or relationship from the premise; make one clearly explained visual link without invented numerical claims.",
    "mixed-media": "Identify a verified authentic object, photograph or historical artwork directly related to the premise and layer only a few relevant independent materials.",
    "minimal-symbol": "Choose the premise's most specific tangible cue and one visible consequence; eliminate any object or decoration not necessary to explain it.",
}

def _source_context(input_records):
    result = {}
    for record in input_records:
        if not isinstance(record, dict):
            continue
        rows = record.get("observations", {}).get("rows", [])
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("image_analysis"), dict):
                continue
            sha = row["image_analysis"].get("source", {}).get("sha256")
            if not isinstance(sha, str):
                continue
            label = row.get("image")
            # Folder grouping is a user-supplied path label, not verified authorship.
            parts = str(label).replace("\\", "/").split("/") if label else []
            context = {"reference_label": label or None,
                       "source_group": row.get("channel") or (parts[0] if len(parts) > 1 else None)}
            if _nonempty(row.get("title")):
                context["supplied_title"] = row["title"]
            result.setdefault(sha, context)
    return result

def _style_retrieval(topic, title, input_records, notes, pattern_groups, by_hash,
                     palette_summary, fallback_designs):
    query = _words(topic + " " + title)
    themes = []
    for name, triggers, related, intent in _THEMES:
        matched = query & _words(triggers)
        if matched:
            themes.append((len(matched), name, sorted(matched), intent, _words(related)))
    themes.sort(key=lambda t: (-(t[1] == "gyges" and "gyges" in query or t[1] == "solitude" and "solitude" in query), -t[0], t[1]))
    theme = themes[0][1] if themes else None
    aliases = themes[0][4] if themes else set()
    goal = themes[0][3] if themes else f"Make the concrete central promise of {topic!r} visually intelligible."
    contexts = _source_context(input_records)
    group_lookup = {sha: group for group in pattern_groups for sha in group["member_sha256"]}
    note_rows = []
    annotation_ids = {n.get("image_sha256"): n.get("evidence_ids", []) for n in notes
                      if isinstance(n, dict) and isinstance(n.get("image_sha256"), str)}
    for note in notes:
        sha = note.get("image_sha256")
        if not isinstance(sha, str) or sha not in by_hash:
            continue
        regions = []
        for region in note.get("regions", []):
            tags = region.get("tags", [])
            words = _words(_observable_phrase(region))
            regions.append((region, words))
        # A split-screen composition is not evidence of a device screen.
        topic_words = set()
        for region, _ in regions:
            phrase = _observable_phrase(region)
            phrase = re.sub(r"(?i)split[- ]screen", "split composition", phrase)
            phrase = re.sub(r"(?i)\breading\s*(?=[‘'\x22“])", "labelled ", phrase)
            phrase = re.sub(r"(?i)\b(?:text|label|headline|caption|rectangle|button|sign|title|banner)\s+reading\b", "labelled ", phrase)
            topic_words.update(_words(phrase))
        direct = sorted(topic_words & query)
        related = sorted((topic_words & aliases) - set(direct))
        note_rows.append((sha, regions, direct, related))
    selections = []
    for mechanism in _MECHANISMS:
        mid, name, vocabulary, layout, material, typography, avoid = mechanism
        cues = _words(vocabulary)
        matches = []
        for sha, regions, direct, related in note_rows:
            evidence = []
            cue_words = set()
            cue_tags = set()
            topic_regions = []
            for region, words in regions:
                topic_hit = (words & set(direct)) | (words & set(related))
                literal = region["literal_content"]
                if topic_hit:
                    topic_regions.append((sum(5 if t in direct else 1 if t in _WEAK_RELATED_TERMS else 3 for t in topic_hit), {
                        "category": region["category"], "bbox": region["bbox"],
                        "literal_excerpt": literal[:240], "excerpt_truncated": len(literal) > 240,
                        "matching_tags": [], "matching_cue_words": [],
                        "matching_topic_words": sorted(topic_hit), "role": "topic-related region",
                    }))
                if region["category"] not in _MECHANISM_CATEGORIES[mid]:
                    continue
                # Do not call any face a documentary action or any black field minimal.
                if mid == "documentary-action" and (words & _NONPHOTO_CUES or not words & _ACTION_CUES):
                    continue
                if mid == "minimal-symbol" and words & {"busy", "dense", "clutter", "crowd", "overload", "many"}:
                    continue
                hit = words & cues
                if not hit:
                    continue
                cue_words.update(hit)
                tags = [tag for tag in region.get("tags", []) if _words(tag) & cues]
                cue_tags.update(tags)
                rank = 2 * len(tags) + len(hit)
                literal = region["literal_content"]
                evidence.append((rank, {
                    "category": region["category"], "bbox": region["bbox"],
                    "literal_excerpt": literal[:240], "excerpt_truncated": len(literal) > 240,
                    "matching_tags": sorted(tags), "matching_cue_words": sorted(hit),
                    "matching_topic_words": sorted(topic_hit), "role": "mechanism region",
                }))
            if not cue_words:
                continue
            evidence.sort(key=lambda x: (-x[0], x[1]["category"], x[1]["literal_excerpt"]))
            selected_regions = [evidence[0][1]]
            topic_regions.sort(key=lambda x: (-x[0], x[1]["category"], x[1]["literal_excerpt"]))
            second = next((item for _, item in topic_regions if item["bbox"] != selected_regions[0]["bbox"]), None)
            if second is None and len(evidence) > 1:
                second = evidence[1][1]
            if second is not None:
                selected_regions.append(second)
            strong_related = set(related) - _WEAK_RELATED_TERMS
            meaningful_direct = set(direct) - _AMBIGUOUS_DIRECT_TERMS
            specific_direct = bool(meaningful_direct) if theme or len(query) <= 2 else len(meaningful_direct) >= 2
            topic_specific = specific_direct or bool(theme and strong_related)
            score = (2 * min(3, len(cue_tags)) + min(4, len(cue_words))
                     + (14 * min(3, len(meaningful_direct)) if specific_direct else 0)
                     + (5 * min(4, len(strong_related)) if theme else 0)
                     + min(3, len(set(related) & _WEAK_RELATED_TERMS)))
            group = group_lookup.get(sha)
            context = contexts.get(sha, {})
            matches.append((score, {
                "image_sha256": sha, "evidence_id": by_hash[sha]["evidence_id"],
                "annotation_source_evidence_ids": annotation_ids.get(sha, []),
                "source_group": context.get("source_group"),
                "reference_label": context.get("reference_label") or by_hash[sha]["source"].get("filename"),
                "supplied_title": context.get("supplied_title"),
                "group_id": group["group_id"] if group else None,
                "direct_topic_terms": direct, "related_topic_terms": related,
                "matched_regions": selected_regions,
                "topic_specific_evidence": topic_specific,
                "topic_match_strength": "direct" if specific_direct else "related-specific" if theme and strong_related
                    else "related-broad" if related or direct else "mechanism-only",
            }))
        if matches:
            matches.sort(key=lambda m: (-m[0], m[1]["image_sha256"]))
            direct_count = sum(m[1]["topic_match_strength"] == "direct" for m in matches)
            related_count = sum(m[1]["topic_match_strength"] == "related-specific" for m in matches)
            selections.append((mechanism, matches, direct_count, related_count))
    # Topic-bearing visual notes decide ordering; counts alone cannot prove utility.
    selections.sort(key=lambda s: (-int(any(m[1]["topic_specific_evidence"] for m in s[1])),
                                  -sum(m[1]["topic_match_strength"] == "direct" for m in s[1][:3]),
                                  -max(m[0] for m in s[1]),
                                  -sum(m[0] for m in s[1][:3]),
                                  -s[2], -s[3], s[0][0]))
    # Make the primary three complementary shot structures. Keep all other
    # supported mechanisms available for the studio plan afterwards.
    ordered = []
    used_families = set()
    for selection in selections:
        family = _PRIMARY_FAMILIES[selection[0][0]]
        if family not in used_families:
            ordered.append(selection)
            used_families.add(family)
    ordered.extend(selection for selection in selections if selection not in ordered)
    selections = ordered
    directions = []
    prior_refs = set()
    anchor_refs = set()
    primary_groups = set()
    for mechanism, matches, direct_count, related_count in selections:
        mid, name, vocabulary, layout, material, typography, avoid = mechanism
        # Prefer a different numeric family in the first three directions when
        # supported by actual same-mechanism notes, and diversity of sources thereafter.
        best_score, best_hit = matches[0]
        strong = [hit for score, hit in matches if score >= best_score * .45
                  and hit["image_sha256"] not in anchor_refs
                  and (hit["topic_match_strength"] in {"direct", "related-specific"} or
                       best_hit["topic_match_strength"] not in {"direct", "related-specific"})]
        unique_matches = [hit for _, hit in matches if hit["image_sha256"] not in anchor_refs]
        topical_unique = [hit for hit in unique_matches if hit["topic_match_strength"] in {"direct", "related-specific"}]
        preferred = None
        if len(directions) < 3:
            for pool in (strong, topical_unique, unique_matches):
                preferred = next((hit for hit in pool if hit["group_id"] is not None
                                  and hit["group_id"] not in primary_groups), None)
                if preferred is not None:
                    break
        initial = preferred or next(iter(strong or topical_unique or unique_matches), best_hit)
        anchor_refs.add(initial["image_sha256"])
        picked = [initial]
        seen_sha = {initial["image_sha256"]}
        seen_sources = {initial["source_group"]} if initial["source_group"] else set()
        for relevant, diverse in ((True, True), (True, False), (False, True), (False, False)):
            for _, hit in matches:
                if hit["image_sha256"] in seen_sha or (
                    relevant and hit["topic_match_strength"] not in {"direct", "related-specific"}
                ) or (diverse and (hit["image_sha256"] in prior_refs or
                    (hit["source_group"] and hit["source_group"] in seen_sources))):
                    continue
                picked.append(hit)
                seen_sha.add(hit["image_sha256"])
                if hit["source_group"]:
                    seen_sources.add(hit["source_group"])
                if len(picked) >= 4:
                    break
            if len(picked) >= 4:
                break
        prior_refs.update(seen_sha)
        chosen_group = group_lookup.get(initial["image_sha256"])
        if chosen_group and len(directions) < 3:
            primary_groups.add(chosen_group["group_id"])
        if theme in {"attention", "gyges", "solitude"}:
            scene = {"attention": _ATTENTION_SCENES, "gyges": _GYGES_SCENES, "solitude": _SOLITUDE_SCENES}[theme][mid]
        else:
            scene = f"{goal} {_GENERAL_ACTION[mid]} Bind it to {topic!r} and verify the actual narration."
        strength = ("direct-topic lexical overlap" if any(h["topic_match_strength"] == "direct" for h in picked)
                    else "related visual vocabulary" if any(h["topic_match_strength"] == "related-specific" for h in picked)
                    else "visual mechanism only")
        adaptation = {
            "group_id": chosen_group["group_id"] if chosen_group else None,
            "palette_candidates": [r["hex"] for r in (chosen_group["palette_summary"] if chosen_group else palette_summary)[:4]],
            "strongest_edge_cell": chosen_group["strongest_edge_cell"] if chosen_group else None,
            "interpretation": "Observed candidate colors and numeric family only. Adapt to actual scene material; strongest edge is not attention, style quality or a subject location.",
        }
        direction = {
            "direction_id": mid, "name": name, "visual_mechanism": mid,
            "concept": scene, "layout": layout, "authentic_assets":
                "Use independently rights-cleared local photographs/art for people or named subjects; create original nonhuman material from scratch. Search for the specific scene, not generic posed portraits.",
            "lighting_palette": material, "text_proxy": typography,
            "art_direction": {
                "story_event": scene, "composition": layout, "material_and_light": material,
                "typography": typography, "anti_generic": avoid,
                "negative_space": "Choose a readable quiet region based on the shot, not a fixed left-title/right-object layout.",
                "production_target": "A distinctive editorial scene with a visible story consequence, sharp focal hierarchy and deliberate optical depth. Review at full, 320 and 160 pixels.",
            },
            "reference_hits": picked,
            "reference_adaptation": adaptation,
            "evidence_ids_for_review": [hit["evidence_id"] for hit in picked],
            "retrieval_status": strength,
            "topic_specific_evidence": any(h["topic_specific_evidence"] for h in picked),
            "mechanism_match_image_count": len(matches),
            "direct_topic_match_image_count": direct_count,
            "related_topic_match_image_count": related_count,
            "status": "original proposal derived from supplied visual notes; not a measured aesthetic or performance prediction",
            "mobile_verification": fallback_designs[0]["mobile_verification"].copy(),
            "production_rules": fallback_designs[0]["production_rules"].copy(),
        }
        # Optional specific renderer preset is a hypothesis, not a forced style.
        if mid == "object-event" and theme == "time":
            direction["art_direction"]["scene_preset"] = "hourglass"
        elif mid == "scale-enclosure" and theme == "knowledge" and "cave" in query:
            direction["art_direction"]["scene_preset"] = "cavern"
        directions.append(direction)
    # Three primary directions retain the caller's original cardinality; when
    # evidence is sparse, generic fallbacks are visibly labeled unsupported.
    concepts = [dict(item) for item in directions[:3]]
    fallback = [dict(item) for item in fallback_designs]
    for item in fallback:
        item["direction_id"] = "unmatched-" + re.sub(r"[^a-z0-9]+", "-", item["name"].lower()).strip("-")
        item["visual_mechanism"] = "unmatched-hypothesis"
        item["retrieval_status"] = "no matched supplied regions; generic hypothesis"
        item["reference_hits"] = []
        item["topic_specific_evidence"] = False
        item["evidence_ids_for_review"] = []
        item["art_direction"] = {
            "story_event": "No sufficiently matched supplied visual region. Inspect the real topic and gather visual evidence before selecting an asset.",
            "anti_generic": "This is an unqualified starting hypothesis, not a reference-driven design.",
        }
    for item in fallback:
        if len(concepts) >= 3:
            break
        unused = next((g for g in pattern_groups if g["group_id"] not in primary_groups), None)
        if unused:
            primary_groups.add(unused["group_id"])
        item["reference_adaptation"] = {
            "group_id": unused["group_id"] if unused else None,
            "palette_candidates": [r["hex"] for r in (unused["palette_summary"] if unused else palette_summary)[:4]],
            "strongest_edge_cell": unused["strongest_edge_cell"] if unused else None,
            "interpretation": "Numeric-only fallback; no visual mechanism match established.",
        }
        concepts.append(item)
    return concepts, directions, {
        "query_terms": sorted(query), "theme": theme,
        "theme_trigger_terms": themes[0][2] if themes else [],
        "related_terms_as_hypotheses": sorted(aliases),
        "annotated_images_available_for_retrieval": len(note_rows),
        "mechanisms_with_supplied_visual_matches": len(directions),
        "topic_specific_direction_count": sum(d["topic_specific_evidence"] for d in directions),
        "method": "Deterministic lexical matching of supplied literal regions/tags; not semantic AI, performance or visual similarity. Direct and related terms are reported separately; missing tags stay unknown.",
        "limitations": ["Source folder labels are supplied context, not verified channel identity.",
                        "Each proposal is an original design hypothesis; do not reproduce reference compositions, people, artwork or lettering.",
                        "All actual visual notes are retained separately with coverage; retrieved hits are a small design aid, not a reduced reviewed corpus."],
    }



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
    designs, creative_directions, style_retrieval = _style_retrieval(
        topic.strip(), title.strip(), input_records, notes, pattern_groups,
        by_hash, palette_summary, designs,
    )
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
        "creative_directions": creative_directions,
        "style_retrieval": style_retrieval,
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
