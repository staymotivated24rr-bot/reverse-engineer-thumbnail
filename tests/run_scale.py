"""Opt-in 500-input offline scale verification; all input visuals are synthetic.

Run:
    python tests/run_scale.py --report-dir validation/scale-500

This tests implementation capacity, counting, decode failures, deduplication,
evidence and rendering, not artistic quality or audience behavior. All 480
distinct test compositions are generated locally. Not actual competitor images.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import random
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageDraw, ImageFont, ImageOps

REPO = Path(__file__).resolve().parents[1]
WIDTH, HEIGHT = 1280, 720
PALETTES = [
    ("#080c27", "#2a0081", "#e5bb57"),
    ("#270f16", "#690a16", "#f4c0a5"),
    ("#141a21", "#1f5660", "#89f7ef"),
    ("#352723", "#b08960", "#ffebc1"),
    ("#0c0920", "#6f2475", "#ff88cc"),
    ("#192717", "#466739", "#dfebae"),
    ("#111827", "#435987", "#f0f5ff"),
    ("#0d0d0d", "#565656", "#ffffff"),
]
NAMES = ["orbital", "shards", "optical", "parchment", "prisms", "botanical", "diagrams", "editorial"]


def run_cli(*args, code=0):
    result = subprocess.run([sys.executable, "-B", "-m", "ret", *map(str, args)],
                            cwd=REPO, capture_output=True, encoding="utf-8",
                            errors="replace", timeout=900)
    if result.returncode != code:
        raise RuntimeError(f"CLI {args[0]} code {result.returncode}; expected {code}: {result.stderr}")
    return result


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


def font(size):
    try:
        return ImageFont.truetype("arialbd.ttf", size=size)
    except OSError:
        return ImageFont.load_default(size=size)


def fixture(index, root, label_font):
    rng = random.Random(7026 + index)
    style = index // 60
    dark, light, accent = PALETTES[style]
    folder = root / NAMES[style]
    ext = (".jpg", ".png", ".webp")[index % 3]
    path = folder / f"fixture-{index:03d}{ext}"
    gradient = Image.linear_gradient("L").rotate(90).resize((WIDTH, HEIGHT))
    img = ImageOps.colorize(gradient, black=dark, white=light)
    draw = ImageDraw.Draw(img)
    x, y = rng.randint(230, 1000), rng.randint(180, 450)
    radius = rng.randint(100, 200)
    if style == 0:  # astronomical diagram / halo
        for r in range(radius//4, radius+45, 28):
            draw.ellipse((x-r*1.5,y-r,x+r*1.5,y+r),outline=accent,width=3+r%8)
        draw.ellipse((x-20,y-20,x+20,y+20), fill=accent)
        for _ in range(30):
            sx, sy = rng.randrange(WIDTH), rng.randrange(HEIGHT)
            draw.ellipse((sx,sy,sx+3,sy+3), fill=accent)
    elif style == 1:  # abstract angular collage
        for k in range(12):
            cx, cy = rng.randint(80,1200), rng.randint(80,600)
            draw.polygon([(cx,cy-90),(cx-90,cy+85),(cx+rng.randint(50,180),cy+60)],fill=(light if k%2 else accent))
    elif style == 2:  # refracted optical lines
        for k in range(28):
            off = k*12
            draw.arc((x-radius*2-off,y-radius-off,x+radius*2+off,y+radius+off),
                     (k*13)%360,(k*13)%360+170, fill=accent,width=3)
    elif style == 3:  # aged paper-inspired geometry, no source artwork
        draw.rounded_rectangle((90,70,1190,630),radius=30,fill=accent,outline=dark,width=8)
        for k in range(14):
            sy = 85 + k*32
            draw.line((150,sy, rng.randint(800,1140),sy),fill=light,width=4)
        draw.ellipse((x-radius,y-radius,x+radius,y+radius),outline=dark,width=12)
    elif style == 4:  # prism and illumination
        for k in range(8):
            offset = k*18
            draw.polygon([(x,y-radius-offset),(x-radius-offset,y+radius),(x+radius+offset,y+radius)],
                         outline=accent,width=5)
        draw.line([(0,y+60),(x,y),(WIDTH,y-120)],fill="#fff5e5",width=11)
    elif style == 5:  # leaf-like mathematical lines
        for k in range(12):
            dx = k*20
            draw.arc((x-radius-dx,y-radius,x+radius+dx,y+radius),200,340,fill=accent,width=6)
            draw.line((x,y+radius, x+int(radius*math.cos(k*.4)),y-int(radius*math.sin(k*.4))),fill=light,width=4)
    elif style == 6:  # educational diagram
        points = ((x-radius,y+radius),(x,y-radius),(x+radius,y+radius))
        draw.polygon(points,outline=accent,width=8)
        for cx,cy in points:
            draw.ellipse((cx-24,cy-24,cx+24,cy+24),fill=accent)
        draw.line((0,y,WIDTH,y),fill=light,width=4)
    else:  # high contrast editorial split
        draw.rectangle((0,0,WIDTH//2,HEIGHT),fill="#f0f0f0")
        draw.rectangle((WIDTH//2+30,50,WIDTH-50,HEIGHT-50),outline="#f8f8f8",width=12)
        draw.ellipse((180,y-radius,440,y+radius),fill="#171717")
    # Unique label and mixed placement prevents accidental exact byte duplicates.
    draw.rectangle((60,570,1220,690),fill=dark)
    draw.text((85,590),f"SYNTHETIC {NAMES[style].upper()} {index:03d}",font=label_font,fill=accent)
    img.save(path, quality=88 if ext == ".jpg" else 83)
    return path


def build(root):
    root.mkdir()
    for name in NAMES:
        (root/name).mkdir()
    titlefont = font(44)
    original = [fixture(i, root, titlefont) for i in range(480)]
    dupe = root/"duplicates"
    dupe.mkdir()
    for i, target in enumerate(original[::32][:15]):
        shutil.copyfile(target, dupe/f"copy-{i:02d}{target.suffix}")
    corrupt = root/"broken"
    corrupt.mkdir()
    for i in range(5):
        (corrupt/f"broken-{i}.png").write_bytes(b"not an image" + bytes([i]))
    (root/"notes.txt").write_text("Synthetic load fixture - not a reference image.", encoding="utf-8")
    return original


def verify(report_dir: Path):
    start = time.perf_counter()
    report_dir.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="ret-500-") as temp:
        root = Path(temp)
        fixtures = root/"full-size fixtures"
        original = build(fixtures)
        fixture_bytes = sum(p.stat().st_size for p in fixtures.rglob("*") if p.is_file())
        generation_time = round(time.perf_counter() - start, 2)
        print(f"500 candidates constructed in {generation_time}s ({fixture_bytes} bytes)", flush=True)
        begin = time.perf_counter()
        corpus = root/"corpus.json"
        run_cli("corpus", fixtures, "--out", corpus)
        run_cli("verify", corpus)
        record = read(corpus)
        obs = record["observations"]
        agg = obs["aggregate"]
        expected = {"candidate_image_count": 500, "row_count": 495, "failed_image_count": 5, "skipped_non_images": 1}
        assert {k:obs[k] for k in expected} == expected
        assert agg["unique_image_count"] == 480 and agg["duplicate_image_count"] == 15
        assert agg["aspect_orientation_counts"] == {"landscape": 480}
        assert all(r["image_analysis"]["source"]["width"] == WIDTH
                   and r["image_analysis"]["source"]["height"] == HEIGHT for r in obs["rows"])
        assert len(obs["failures"]) == 5
        assert all(d["count"] == 480 for d in agg["pixel_metric_distributions"].values())
        measured = round(time.perf_counter()-begin,2)
        print(f"Corpus measured: 495 valid, 480 unique, 15 duplicates, 5 decode errors, {measured}s", flush=True)
        begin = time.perf_counter()
        sheets = root/"sheets"
        # Broken files intentionally produce an incomplete review exit code.
        run_cli("review", fixtures, "--output-dir", sheets, code=2)
        coverage = read(sheets/"manifest.json")["coverage"]
        assert coverage["eligible_files"] == coverage["attempted_files"] == 500
        assert coverage["successes"] == 495 and coverage["failures"] == 5
        assert coverage["generated_pages"] == 31
        assert not coverage["visually_inspected"] and coverage["visual_inspection_count"] == 0
        sheet_time = round(time.perf_counter()-begin,2)
        print(f"31 sheets generated in {sheet_time}s; no claim of visual review", flush=True)
        # Source notes omitted deliberately: no visual review claim is invented.
        raw_notes = root/"empty-annotations.json"
        raw_notes.write_text("[]", encoding="utf-8")
        ann = root/"annotation-coverage.json"
        run_cli("annotations", "--evidence", corpus, "--input", raw_notes, "--out", ann)
        coverage2 = read(ann)["observations"]
        assert coverage2["expected_image_count"] == 480
        assert coverage2["reviewed_image_count"] == 0 and not coverage2["complete"]
        print("Annotation coverage correctly reports 0 of 480 reviewed", flush=True)
        # A draft design brief may be formed from measured pixels only; all visual
        # interpretations remain unverified. Any refusal of incomplete annotation
        # coverage is acceptable; the test supplies the measurement-only corpus.
        brief = report_dir/"brief.json"
        topic, title = "The Ring of Gyges", "What if no one could see you?"
        run_cli("brief", topic, "--title", title, "--evidence", corpus, "--out", brief)
        run_cli("verify", brief)
        b = read(brief)["observations"]
        assert b["palette_sample_count"] == 480
        assert len(b["concepts"]) == 3
        assert any(m["metric"] == "brightness_mean_luma" and m["sample_count"] == 480 for m in b["measured_trends"])
        # A new geometric ring asset, neither identical to nor taken from the
        # fixture corpus. Human depiction is not needed to test rendering.
        subject = report_dir/"synthetic-original-ring.png"
        ring = Image.new("RGBA",(512,512),(0,0,0,0))
        d = ImageDraw.Draw(ring)
        d.ellipse((85,85,427,427),outline="#633418",width=65)
        d.ellipse((75,75,417,417),outline="#efb55f",width=48)
        d.ellipse((82,82,410,410),outline="#ffe1a3",width=6)
        ring.save(subject)
        renders = []
        for variant in (0,1,2):
            output = report_dir/f"variant-{variant}.jpg"
            outrec = report_dir/f"variant-{variant}.json"
            answer = run_cli("render",topic,"--title",title,"--brief",brief,
                             "--subject",subject,"--variant",variant,"--out",output,"--record",outrec)
            run_cli("verify",outrec)
            r = read(outrec)
            with Image.open(output) as actual:
                assert actual.size == (WIDTH, HEIGHT) and actual.format == "JPEG"
            digest = hashlib.sha256(output.read_bytes()).hexdigest()
            assert r["source"]["output_sha256"] == digest
            assert r["parents"] == [read(brief)["evidence_id"]]
            assert r["observations"]["variant"] == variant
            assert r["observations"]["palette"]["uses_reference_palette_statistics"]
            renders.append({"variant":variant,"sha256":digest,"image":output.name})
        assert len({x["sha256"] for x in renders}) == 3
        forbidden = report_dir/"forbidden.jpg"
        run_cli("render", topic,"--title",title,"--brief",brief,"--subject",
                original[0],"--out",forbidden,code=2)
        assert not forbidden.exists()
        summary = {
            "fixture_type": "synthetic full-size nonhuman geometric and editorial test designs; not real competitor thumbnails",
            "counts": expected | {"unique_image_count":480,"duplicate_image_count":15},
            "contact_sheet_coverage":coverage,
            "visual_annotation_count":0,
            "numeric_pixel_metric_distributions":agg["pixel_metric_distributions"],
            "generation_seconds":generation_time,"corpus_analysis_seconds":measured,"contact_sheets_seconds":sheet_time,
            "renders":renders,
            "runtime_seconds":round(time.perf_counter()-start,2),
            "limitations":["No human visual review of all input images; this test validates implementation, not aesthetic fidelity or CTR.",
                           "Original synthetic source files are temporary and were cleaned up after testing.",
                           "The retained brief and render variants are synthetic test outputs, not ready-for-publication thumbnails."],
        }
        (report_dir/"scale-summary.json").write_text(json.dumps(summary, indent=2),encoding="utf-8")
        print(json.dumps(summary, indent=2),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report-dir", required=True, type=Path)
    verify(p.parse_args().report_dir)
