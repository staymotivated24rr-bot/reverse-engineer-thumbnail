import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from ret.mcp_server import (LEGACY, MODERN, META_PREFIX, MAX_MESSAGE_BYTES,
                            MAX_RESPONSE_BYTES, _path_arg)


def request(request_id, method, params=None):
    result = {"jsonrpc": "2.0", "id": request_id, "method": method}
    if params is not None:
        result["params"] = params
    return result


def legacy_init():
    return [
        request(1, "initialize", {"protocolVersion": LEGACY, "capabilities": {},
                                  "clientInfo": {"name": "test", "version": "1"}}),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
    ]


def modern():
    return {"_meta": {META_PREFIX + "protocolVersion": MODERN,
                      META_PREFIX + "clientCapabilities": {}}}


def invoke(request_id, name, **arguments):
    return request(request_id, "tools/call", {"name": name, "arguments": arguments})


class McpTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.workspace = self.root / "work"
        self.workspace.mkdir()
        self.image = self.workspace / "sample.png"
        Image.new("RGB", (48, 32), (30, 60, 90)).save(self.image)

    def server(self, requests):
        data = b"".join((json.dumps(r).encode("utf-8") if type(r) is not bytes else r) + b"\n"
                        for r in requests)
        proc = subprocess.run([sys.executable, "-B", "-m", "ret.mcp_server", "--workspace",
                               str(self.workspace)], input=data, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, timeout=45)
        self.assertEqual(proc.returncode, 0, proc.stderr.decode(errors="replace"))
        # Every stdout line must be a single JSON-RPC object.
        result = [json.loads(line) for line in proc.stdout.splitlines()]
        self.assertTrue(all(r["jsonrpc"] == "2.0" for r in result))
        return result

    def test_legacy_handshake_and_real_inspect_verify(self):
        results = self.server(legacy_init() + [
            request(2, "tools/list"), request(3, "ping"),
            invoke(4, "inspect", image="sample.png", out="measured.json"),
            invoke(5, "verify", file="measured.json", source="sample.png"),
        ])
        self.assertEqual([r["id"] for r in results], [1, 2, 3, 4, 5])
        self.assertEqual(results[0]["result"]["protocolVersion"], LEGACY)
        names = {t["name"] for t in results[1]["result"]["tools"]}
        self.assertTrue({"inspect", "corpus", "review", "annotations", "patterns", "semantics", "performance", "brief", "render", "quality", "verify", "studio-plan", "compose", "batch-quality"} <= names)
        self.assertEqual(results[2]["result"], {})
        inspect = results[3]["result"]["structuredContent"]
        self.assertFalse(results[3]["result"]["isError"], inspect)
        self.assertEqual(inspect["out"], "measured.json")
        self.assertTrue((self.workspace / "measured.json").is_file())
        self.assertEqual(results[4]["result"]["structuredContent"]["evidence_id"], inspect["evidence_id"])
        self.assertTrue(results[4]["result"]["structuredContent"]["source_rechecked"])

    def test_modern_stateless_discovery(self):
        results = self.server([
            request(1, "tools/list", modern()), request(2, "server/discover", modern()),
            request(3, "ping", modern()),
            request(4, "tools/list", {"_meta": {META_PREFIX + "protocolVersion": "1900-01-01"}}),
            request(5, "server/discover", {"_meta": {META_PREFIX + "protocolVersion": MODERN}}),
        ])
        self.assertEqual(results[0]["result"]["resultType"], "complete")
        self.assertIn(META_PREFIX + "serverInfo", results[0]["result"]["_meta"])
        self.assertIn(MODERN, results[1]["result"]["supportedVersions"])
        self.assertIn(LEGACY, results[1]["result"]["supportedVersions"])
        self.assertEqual(results[2]["result"]["resultType"], "complete")
        self.assertEqual(results[3]["error"]["code"], -32022)
        self.assertEqual(results[4]["error"]["code"], -32602)

    def test_confinement_no_overwrite_and_no_notification_tool(self):
        external = self.root / "private.png"
        external.write_bytes(self.image.read_bytes())
        old = self.workspace / "existing.json"
        old.write_text("preserve me", encoding="utf-8")
        results = self.server(legacy_init() + [
            invoke(2, "inspect", image="../private.png", out="outside.json"),
            invoke(3, "inspect", image=str(external), out="outside.json"),
            invoke(4, "inspect", image="sample.png", out="../new.json"),
            invoke(5, "inspect", image="sample.png", out="existing.json"),
            invoke(6, "inspect", image="sample.png", out="\\\\host\\share\\file.json"),
            invoke(7, "inspect", image="sample.png", out="file.json:stream"),
            {"jsonrpc": "2.0", "method": "tools/call",
             "params": {"name": "inspect", "arguments": {"image": "sample.png", "out": "hidden.json"}}},
            request(8, "ping"),
        ])
        self.assertEqual(len(results), 8)
        self.assertTrue(all(r["result"]["isError"] for r in results[1:7]))
        self.assertEqual(old.read_text(encoding="utf-8"), "preserve me")
        self.assertFalse((self.root / "new.json").exists())
        self.assertFalse((self.workspace / "outside.json").exists())
        self.assertFalse((self.workspace / "hidden.json").exists())

    def test_symlink_breakout_when_supported(self):
        outside = self.root / "outside.png"
        outside.write_bytes(self.image.read_bytes())
        link = self.workspace / "link.png"
        try:
            link.symlink_to(outside)
        except OSError:
            self.skipTest("Host does not permit symlink creation")
        results = self.server(legacy_init() + [invoke(2, "inspect", image="link.png", out="bad.json")])
        self.assertTrue(results[1]["result"]["isError"])
        self.assertFalse((self.workspace / "bad.json").exists())

    def test_annotation_real_integration(self):
        sha = hashlib.sha256(self.image.read_bytes()).hexdigest()
        notes = [{"image_sha256": sha, "regions": [{"bbox": [0, 0, 1, 1],
                   "category": "background", "literal_content": "Blue continuous field"}], "unknown": []}]
        (self.workspace / "notes.json").write_text(json.dumps(notes), encoding="utf-8")
        results = self.server(legacy_init() + [
            invoke(2, "inspect", image="sample.png", out="measured.json"),
            invoke(3, "annotations", evidence=["measured.json"], input="notes.json", out="annotations.json"),
        ])
        self.assertFalse(results[-1]["result"]["isError"], results[-1])
        self.assertTrue(results[-1]["result"]["structuredContent"]["coverage"]["complete"])
        self.assertTrue((self.workspace / "annotations.json").is_file())

    def test_real_render_width_and_quality_tool(self):
        results = self.server(legacy_init() + [
            invoke(2, "inspect", image="sample.png", out="measured.json"),
            invoke(3, "brief", topic="Philosophy", title="Truth?", evidence=["measured.json"], out="brief.json"),
            invoke(4, "render", topic="Philosophy", title="Truth?", brief="brief.json",
                   out="wrong.jpg", record="wrong.json", width=1920),
            invoke(5, "render", topic="Philosophy", title="Truth?", brief="brief.json",
                   out="candidate.jpg", record="render.json", width=3840),
            invoke(6, "quality", image="candidate.jpg", evidence=["measured.json"],
                   render_record="render.json", out="quality.json"),
        ])
        self.assertTrue(results[3]["result"]["isError"], results[3])
        self.assertFalse((self.workspace / "wrong.jpg").exists())
        self.assertFalse(results[4]["result"]["isError"], results[4])
        with Image.open(self.workspace / "candidate.jpg") as image:
            self.assertEqual(image.size, (3840, 2160))
        self.assertFalse(results[5]["result"]["isError"], results[5])
        quality = json.loads((self.workspace / "quality.json").read_text(encoding="utf-8"))
        self.assertEqual(quality["operation"], "quality")
        self.assertEqual(quality["observations"]["render_binding"]["status"], "bound")

    def test_v2_studio_and_nested_path_confinement(self):
        # Synthetic fixture notes for software verification, not audience evidence.
        from PIL import ImageDraw
        artwork=Image.new("RGB",(160,90),"#dad9ce")
        draw=ImageDraw.Draw(artwork)
        draw.rectangle((5,12,55,80),fill="#0d1118")
        draw.rectangle((75,12,150,78),fill="white")
        artwork.save(self.image)
        digest=hashlib.sha256(self.image.read_bytes()).hexdigest()
        (self.workspace/"fixture-notes.json").write_text(json.dumps([{
            "image_sha256":digest,"regions":[{"category":"subject","bbox":[0,0,1,1],
            "literal_content":"Black phone beside white notebook on desk; a physical contrast between stopped distraction and a task",
            "tags":["phone","notebook","physical-object","distraction","contrast"]}],"unknown":["Synthetic test notes only"]}]),encoding="utf-8")
        (self.workspace/"unsafe-manifest.json").write_text(json.dumps({"candidates":[{"path":"../private.jpg"},{"path":"sample.png"}]}),encoding="utf-8")
        results=self.server(legacy_init()+[
            invoke(2,"inspect",image="sample.png",out="measured.json"),
            invoke(3,"annotations",evidence=["measured.json"],input="fixture-notes.json",out="ann.json"),
            invoke(4,"brief",topic="Overcome phone distraction and stay disciplined",title="CHOOSE FOCUS",
                   evidence=["measured.json"],annotations="ann.json",out="brief.json"),
            invoke(5,"studio-plan",brief="brief.json",count=1,out="studio.json"),
            invoke(6,"batch-quality",manifest="unsafe-manifest.json",evidence=["measured.json"],out="batch.json",require_studio=True),
            invoke(7,"batch-quality",manifest="unsafe-manifest.json",evidence=["measured.json"],out="batch2.json",require_studio="true"),
        ])
        for reply in results[1:4]:
            self.assertFalse(reply["result"]["isError"],reply)
        self.assertTrue((self.workspace/"studio.json").is_file())
        self.assertIn(results[4]["result"]["structuredContent"].get("disposition"), ("actionable_hypotheses","insufficient_specific_evidence"))
        self.assertTrue(results[5]["result"]["isError"],results[5])
        self.assertTrue(results[6]["result"]["isError"],results[6])
        self.assertFalse((self.workspace/"batch.json").exists())
        self.assertFalse((self.workspace/"batch2.json").exists())

    def test_semantic_and_performance_tools(self):
        sha = hashlib.sha256(self.image.read_bytes()).hexdigest()
        (self.workspace / "notes.json").write_text(json.dumps([{
            "image_sha256": sha, "regions": [{"bbox": [0, 0, 1, 1], "category": "background",
               "literal_content": "Blue field", "tags": ["blue-field"]}], "unknown": []}]), encoding="utf-8")
        results = self.server(legacy_init() + [
            invoke(2, "corpus", source=".", out="corpus.json"),
            invoke(3, "annotations", evidence=["corpus.json"], input="notes.json", out="annotations.json"),
            invoke(4, "semantics", annotations="annotations.json", out="semantics.json"),
            invoke(5, "performance", corpus="corpus.json", annotations="annotations.json", out="performance.json"),
        ])
        self.assertTrue(all(not r["result"]["isError"] for r in results[1:]), results)
        semantic = json.loads((self.workspace / "semantics.json").read_text(encoding="utf-8"))
        performance = json.loads((self.workspace / "performance.json").read_text(encoding="utf-8"))
        self.assertEqual(semantic["observations"]["images_with_any_tag"], 1)
        self.assertEqual(performance["observations"]["status"], "no usable metadata")

    def test_hostile_valid_folder_name_stays_data_and_reserved_rejected(self):
        folder = self.workspace / "research [x] & ; notes"
        folder.mkdir()
        image = folder / "sample's.png"
        image.write_bytes(self.image.read_bytes())
        results = self.server(legacy_init() + [
            invoke(2, "inspect", image=str(image.relative_to(self.workspace)), out="safe.json"),
            invoke(3, "inspect", image="sample.png", out="COM¹.jpg"),
            invoke(4, "inspect", image="sample.png", out="CONOUT$.json"),
            invoke(5, "inspect", image="sample.png", out="folder-name. /new.json"),
        ])
        self.assertFalse(results[1]["result"]["isError"])
        self.assertTrue(all(r["result"]["isError"] for r in results[2:]))
        self.assertTrue((self.workspace / "safe.json").is_file())
        with patch("ret.mcp_server._link", side_effect=lambda path: path == folder):
            with self.assertRaisesRegex(ValueError, "Symlink or junction"):
                _path_arg(self.workspace.resolve(), str(image.relative_to(self.workspace)), "file")

    def test_english_caption_and_raw_json_rejection(self):
        (self.workspace / "bad.json").write_text('{"annotations":[],"annotations":[]}', encoding="utf-8")
        (self.workspace / "overflow.json").write_text('[1e999]', encoding="utf-8")
        results = self.server(legacy_init() + [
            invoke(2, "inspect", image="sample.png", out="measured.json"),
            invoke(3, "brief", topic="Philosophy", title="सत्य", evidence=["measured.json"], out="bad-brief.json"),
            invoke(4, "annotations", evidence=["measured.json"], input="bad.json", out="bad-annotations.json"),
            invoke(5, "annotations", evidence=["measured.json"], input="overflow.json", out="bad-overflow.json"),
        ])
        self.assertTrue(all(r["result"]["isError"] for r in results[2:]))
        self.assertIn("English", results[2]["result"]["structuredContent"]["error"])
        for name in ("bad-brief.json", "bad-annotations.json", "bad-overflow.json"):
            self.assertFalse((self.workspace / name).exists())

    def test_oversized_id_and_nonfinite_rpc_are_bounded(self):
        results = self.server(legacy_init() + [
            request("x" * 80000, "ping"),
            b'{"jsonrpc":"2.0","id":2,"method":"ping","params":{"bad":1e999}}',
            b'{"jsonrpc":"2.0","id":2,"id":3,"method":"ping"}',
            request(9, "ping"),
        ])
        self.assertEqual([r.get("error", {}).get("code") for r in results[1:4]], [-32600,-32700,-32700])
        self.assertTrue(all(len(json.dumps(r).encode("utf-8")) < MAX_RESPONSE_BYTES for r in results))
        self.assertEqual(results[-1]["id"], 9)

    def test_500_image_corpus_and_annotations_bounded_response(self):
        folder = self.workspace / "synthetic-stress-images"
        folder.mkdir()
        notes = []
        for i in range(500):
            path = folder / f"fixture-{i:03}.png"
            Image.new("RGB", (24, 16), (i % 256, i // 256, (i * 13) % 256)).save(path)
            sha = hashlib.sha256(path.read_bytes()).hexdigest()
            notes.append({"image_sha256": sha, "regions": [
                {"bbox": [0, 0, 1, 1], "category": "background",
                 "literal_content": "Synthetic fixture only", "tags": ["test-fixture"]}], "unknown": []})
        (self.workspace / "stress-notes.json").write_text(json.dumps(notes), encoding="utf-8")
        results = self.server(legacy_init() + [
            invoke(2, "corpus", source=folder.name, out="stress-corpus.json"),
            invoke(3, "annotations", evidence=["stress-corpus.json"], input="stress-notes.json", out="stress-annotations.json"),
        ])
        self.assertTrue(all(not r["result"]["isError"] for r in results[1:]), results)
        self.assertTrue(all(len(json.dumps(r).encode("utf-8")) < MAX_RESPONSE_BYTES for r in results))
        self.assertEqual(results[1]["result"]["structuredContent"]["coverage"]["row_count"], 500)
        report = results[2]["result"]["structuredContent"]["coverage"]
        self.assertEqual(report["reviewed_image_count"], 500)
        self.assertTrue(report["complete"])
        self.assertTrue((self.workspace / "stress-corpus.json").stat().st_size > MAX_RESPONSE_BYTES)
        self.assertTrue((self.workspace / "stress-annotations.json").stat().st_size > MAX_RESPONSE_BYTES)

    def test_malformed_and_oversized_lines_recover(self):
        results = self.server([b"{", b"x" * (MAX_MESSAGE_BYTES + 20)] + legacy_init() + [
            invoke(2, "not-a-tool"), invoke(3, "inspect", image="sample.png", out="a.json", bad=True),
            request(4, "tools/list", {"cursor": "unused"}),
            request(5, "ping"),
        ])
        self.assertEqual([r["error"]["code"] for r in results[:2]], [-32700, -32700])
        self.assertEqual(results[3]["error"]["code"], -32602)
        self.assertTrue(results[4]["result"]["isError"])
        self.assertEqual(results[5]["error"]["code"], -32602)
        self.assertEqual(results[6]["result"], {})


if __name__ == "__main__":
    unittest.main()
