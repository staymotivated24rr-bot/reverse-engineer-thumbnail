"""Offline end-to-end CLI verification using only synthetic image and view fixtures.

No claims are made about actual audience response or the quality of thumbnails
on real content. Adversarial tests distinguish integrity from source truth.
"""
import csv
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from PIL import Image, ImageDraw

REPO = Path(__file__).resolve().parents[1]


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.images = self.root / "fixture images"
        self.images.mkdir()
        self.a = self.images / "black.png"
        self.b = self.images / "white.png"
        Image.new("RGB", (160, 90), "black").save(self.a)
        Image.new("RGB", (160, 90), "white").save(self.b)

    def run_cli(self, *args, good=True):
        result = subprocess.run(
            [sys.executable, "-B", "-m", "ret", *map(str, args)],
            cwd=REPO, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", errors="replace", timeout=120,
        )
        if good:
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout + result.stderr)
        return result

    def inspect(self, path, name, *args):
        dest = self.root / name
        self.run_cli("inspect", path, "--out", dest, *args)
        return dest

    def manifest(self):
        path = self.root / "manifest.csv"
        fields = ["image", "video_id", "channel", "title", "published_at", "views", "captured_at", "cohort"]
        with path.open("w", encoding="utf-8", newline="") as file:
            writer = csv.DictWriter(file, fields)
            writer.writeheader()
            for i, img in enumerate((self.a, self.b)):
                writer.writerow(dict(
                    image=img.relative_to(self.root).as_posix(), video_id=f"fixture-{i}",
                    channel="synthetic fixture", title=f"Test {i}",
                    published_at="2026-01-01", views=i*100+50, captured_at="2026-01-05", cohort="sample"
                ))
        return path

    def test_command_chain_and_tampering(self):
        preview = self.root / "preview.png"
        a = self.inspect(self.a, "a.json", "--preview", preview)
        b = self.inspect(self.b, "b.json")
        self.assertTrue(preview.is_file())
        with Image.open(preview) as image:
            self.assertEqual(image.width, 320)
        self.run_cli("verify", a)
        self.run_cli("verify", a, "--source", self.a)
        self.run_cli("verify", a, "--source", self.b, good=False)
        # The same input to inspect produces the same identity.
        duplicate = self.inspect(self.a, "duplicate.json")
        self.assertEqual(json.loads(a.read_text(encoding="utf-8"))["evidence_id"],
                         json.loads(duplicate.read_text(encoding="utf-8"))["evidence_id"])

        compare = self.root / "compare.json"
        self.run_cli("compare", a, b, "--out", compare)
        self.run_cli("verify", compare)
        record = json.loads(compare.read_text(encoding="utf-8"))
        differences = record["observations"]["measurement_differences"]
        self.assertEqual(differences["brightness_mean_luma"]["b_minus_a"], 1)

        corpus = self.root / "csv-corpus.json"
        self.run_cli("corpus", self.manifest(), "--out", corpus)
        self.run_cli("verify", corpus)

        folder_corpus = self.root / "folder-corpus.json"
        self.run_cli("corpus", self.images, "--out", folder_corpus)
        self.run_cli("verify", folder_corpus)

        brief = self.root / "brief.json"
        self.run_cli("brief", "Courage", "--title", "What is courage?", "--evidence", a, b, "--out", brief)
        self.run_cli("verify", brief)

        # Non-overwrite protection preserves an earlier evidence artifact.
        original = a.read_bytes()
        self.run_cli("inspect", self.b, "--out", a, good=False)
        self.assertEqual(a.read_bytes(), original)
        # Wrong evidence operation is rejected as a pairwise image input.
        self.run_cli("compare", corpus, b, "--out", self.root / "wrong.json", good=False)
        # Integrity checks reject an edited record both in verify and in dependents.
        tampered = json.loads(original)
        tampered["observations"]["brightness_mean_luma"] = .5
        bad = self.root / "tampered.json"
        bad.write_text(json.dumps(tampered), encoding="utf-8")
        self.run_cli("verify", bad, good=False)
        self.run_cli("compare", bad, b, "--out", self.root / "bad-compare.json", good=False)

    def test_render_smoke(self):
        a = self.inspect(self.a, "a.json")
        brief = self.root / "brief.json"
        topic, title = "Courage", "What is courage?"
        self.run_cli("brief", topic, "--title", title, "--evidence", a, "--out", brief)
        # Original synthetic subject: no person's likeness, no downloaded media.
        subject = self.root / "subject.png"
        img = Image.new("RGBA", (300, 300), (0, 0, 0, 0))
        ImageDraw.Draw(img).ellipse((30, 30, 270, 270), fill="#a4713d")
        img.save(subject)
        output = self.root / "render.jpg"
        background = self.root / "independent background.png"
        Image.new("RGB", (160, 90), "#112233").save(background)
        self.run_cli("render", topic, "--title", title, "--brief", brief, "--subject", subject,
                     "--background", background, "--out", output, "--variant", 0)
        with Image.open(output) as image:
            self.assertEqual(image.size, (1280, 720))
            self.assertGreater(len(image.convert("RGB").getcolors(maxcolors=1280*720)), 1)
        forbidden = self.root / "forbidden.jpg"
        self.run_cli("render", topic, "--title", title, "--brief", brief, "--subject", self.a,
                     "--out", forbidden, "--variant", 0, good=False)
        self.assertFalse(forbidden.exists())
        # Does not establish artistic quality; inspect exported candidates manually.

    def test_invalid_source_does_not_produce_report(self):
        invalid = self.root / "broken.png"
        invalid.write_bytes(b"not an image")
        out = self.root / "invalid.json"
        self.run_cli("inspect", invalid, "--out", out, good=False)
        self.assertFalse(out.exists())
        self.run_cli("verify", self.root / "missing.json", good=False)


if __name__ == "__main__":
    unittest.main()
