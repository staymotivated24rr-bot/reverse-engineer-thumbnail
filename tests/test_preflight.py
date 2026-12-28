import tempfile
import unittest
from pathlib import Path
from ret.__main__ import guard_path, require_new, parser, run
from PIL import Image

class OutputPreflightTests(unittest.TestCase):
    def test_missing_output_parent(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); path=root/"missing"/"report.json"
            with self.assertRaises(FileNotFoundError): require_new(path)
    def test_inspect_no_orphan_preview(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"source.png"; preview=root/"preview.png"
            Image.new("RGB",(32,18),"blue").save(source)
            args=parser().parse_args(["inspect",str(source),"--out",str(root/"missing"/"out.json"),"--preview",str(preview)])
            with self.assertRaises(FileNotFoundError): run(args)
            self.assertFalse(preview.exists())
    def test_network_path_rejected_before_use(self):
        with self.assertRaises(ValueError):guard_path(r"\\server\share\reference.jpg")
