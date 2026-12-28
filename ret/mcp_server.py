"""Dependency-free stdio MCP adapter over RET's existing local CLI.

Run explicitly: python -m ret.mcp_server --workspace <existing-directory>
Supported protocol revisions: 2025-11-25 (initialize handshake) and
2026-07-28 (stateless per-request metadata and server/discover).
Primary references:
https://modelcontextprotocol.io/specification/2025-11-25/basic/lifecycle
https://modelcontextprotocol.io/specification/2025-11-25/basic/transports
https://modelcontextprotocol.io/specification/2025-11-25/server/tools
https://modelcontextprotocol.io/specification/2026-07-28/basic/versioning
https://modelcontextprotocol.io/specification/2026-07-28/server/discover
https://modelcontextprotocol.io/specification/2026-07-28/server/tools

Only the listed, serial local tools are implemented. No HTTP transport, SDK,
dynamic tools, subscriptions, authentication, credentials, process execution,
or automatic configuration. Tool operations inherit the CLI's image-processing
dependencies and limits. The client should use a dedicated trusted workspace;
path checks are not an OS sandbox against concurrent hostile filesystem changes.
No protocol extension or interruptible in-flight execution is advertised.
"""

from __future__ import annotations

import argparse
from collections import deque
from contextlib import redirect_stdout
import io
import json
from pathlib import Path, PureWindowsPath
import re
import sys
import time

from . import __version__
from .__main__ import run
from .evidence import (_validate_local_path_syntax, _assert_local_drive,
                       _finite_float, read_json_document)

LEGACY = "2025-11-25"
MODERN = "2026-07-28"
SUPPORTED = [MODERN, LEGACY]
META_PREFIX = "io.modelcontextprotocol/"
SERVER_INFO = {"name": "reverse-engineer-thumbnail", "version": __version__}
INSTRUCTIONS = (
    "Local, evidence-first thumbnail analysis. Use paths inside the explicit workspace. "
    "Files are never overwritten. Computed measurements and supplied annotations are not proof "
    "of visual inspection, identity, licensing, audience response or CTR."
)
MAX_MESSAGE_BYTES = 128 * 1024
MAX_RESPONSE_BYTES = 64 * 1024
MAX_CAPTURE_CHARS = 256 * 1024
MAX_FILE_BYTES = 64 * 1024 * 1024
MAX_TOTAL_INPUT_BYTES = 128 * 1024 * 1024
MAX_CALLS_PER_MINUTE = 60
# Schema fields are interpreted by a small fixed validator (no remote $refs).
_PATH = {"type": "string", "minLength": 1, "maxLength": 1024}
_TEXT = {"type": "string", "minLength": 1, "maxLength": 512}
_PATHS = {"type": "array", "minItems": 1, "maxItems": 1000, "items": _PATH}


def _integer(minimum, maximum, default):
    return {"type": "integer", "minimum": minimum, "maximum": maximum, "default": default}


def _tool(name, description, required, properties, read_only=False):
    return {
        "name": name, "description": description,
        "inputSchema": {"type": "object", "properties": properties,
                        "required": required, "additionalProperties": False},
        "annotations": {
            "readOnlyHint": read_only, "destructiveHint": False,
            "idempotentHint": read_only, "openWorldHint": False,
        },
    }


TOOLS = [
    _tool("inspect", "Measure a local reference image; write new evidence JSON. Optional preview file.",
          ["image", "out"], {"image": _PATH, "out": _PATH, "preview": _PATH}),
    _tool("corpus", "Analyze a local reference folder or CSV manifest; write new evidence JSON.",
          ["source", "out"], {"source": _PATH, "out": _PATH}),
    _tool("review", "Make numbered contact sheets, not visual observations, in a new output directory.",
          ["folder", "output_dir"], {"folder": _PATH, "output_dir": _PATH,
              "columns": _integer(1, 6, 4), "rows": _integer(1, 6, 4),
              "tile_width": _integer(160, 640, 320)}),
    _tool("patterns", "Summarize numeric visual families from existing evidence; no semantic or CTR claims.",
          ["evidence", "out"], {"evidence": _PATHS, "out": _PATH,
              "groups": _integer(3, 8, 5)}),
    _tool("annotations", "Validate actual visual-review notes against local reference evidence; store coverage.",
          ["evidence", "input", "out"], {"evidence": _PATHS, "input": _PATH, "out": _PATH}),
    _tool("semantics", "Summarize explicitly observed tags by reference and optional numeric family.",
          ["annotations", "out"], {"annotations": _PATH, "patterns": _PATH, "out": _PATH}),
    _tool("performance", "Describe matched public-view cohorts, with optional pattern and annotation evidence; never predicts CTR.",
          ["corpus", "out"], {"corpus": _PATH, "patterns": _PATH, "annotations": _PATH, "out": _PATH}),
    _tool("brief", "Create evidence-linked visual directions and draft concepts; input visual notes are evidence.",
          ["topic", "title", "evidence", "out"], {"topic": _TEXT, "title": _TEXT,
              "evidence": _PATHS, "annotations": _PATH, "out": _PATH}),
    _tool("studio-plan", "Plan detailed original visual artwork from a verified V2 brief; does not generate artwork.",
          ["brief", "out"], {"brief": _PATH, "count": _integer(1, 10, 3), "out": _PATH}),
    _tool("compose", "Compose a bespoke local layer recipe, optionally binding a verified V2 studio direction.",
          ["recipe", "brief", "asset_root", "out", "record"], {"recipe": _PATH, "brief": _PATH,
              "asset_root": _PATH, "out": _PATH, "record": _PATH, "studio_plan": _PATH,
              "direction": _TEXT, "art_direction_note": {"type": "string", "minLength": 1, "maxLength": 2000}}),
    _tool("batch-quality", "Check actual V2 candidates, previews and independent review records; not publication approval.",
          ["manifest", "evidence", "out"], {"manifest": _PATH, "evidence": _PATHS, "out": _PATH,
              "visual_reviews": _PATH, "batch_review": _PATH, "source_map": _PATH,
              "require_studio": {"type":"boolean", "default":True}}),
    _tool("render", "Create an original local JPEG and new evidence record; optional rights-cleared assets.",
          ["topic", "title", "brief", "out", "record"], {"topic": _TEXT, "title": _TEXT,
              "brief": _PATH, "subject": _PATH, "background": _PATH, "font": _PATH,
              "out": _PATH, "variant": _integer(0, 2, 0), "record": _PATH,
              "width": {"type": "integer", "enum": [1280, 3840], "default": 1280}}),
    _tool("quality", "Measure a candidate's technical and numeric reference-fit checks; not artistic, rights or CTR QA.",
          ["image", "evidence", "out"], {"image": _PATH, "evidence": _PATHS,
              "render_record": _PATH, "out": _PATH}),
    _tool("verify", "Verify local evidence integrity; optionally rehash an inspect source, not its truth.",
          ["file"], {"file": _PATH, "source": _PATH}, read_only=True),
]
_TOOL_BY_NAME = {tool["name"]: tool for tool in TOOLS}
# (input argument name, path kind): file, dir, either, new_file, new_dir.
_PATH_FIELDS = {
    "inspect": {"image": "file", "out": "new_file", "preview": "new_file"},
    "corpus": {"source": "either", "out": "new_file"},
    "review": {"folder": "dir", "output_dir": "new_dir"},
    "patterns": {"evidence": "files", "out": "new_file"},
    "annotations": {"evidence": "files", "input": "file", "out": "new_file"},
    "semantics": {"annotations": "file", "patterns": "file", "out": "new_file"},
    "performance": {"corpus": "file", "patterns": "file", "annotations": "file", "out": "new_file"},
    "brief": {"evidence": "files", "annotations": "file", "out": "new_file"},
    "studio-plan": {"brief": "file", "out": "new_file"},
    "compose": {"recipe":"file", "brief":"file", "asset_root":"dir", "out":"new_file", "record":"new_file", "studio_plan":"file"},
    "batch-quality": {"manifest":"file", "evidence":"files", "out":"new_file",
                      "visual_reviews":"file", "batch_review":"file", "source_map":"file"},
    "render": {"brief": "file", "subject": "file", "background": "file", "font": "file",
               "out": "new_file", "record": "new_file"},
    "quality": {"image": "file", "evidence": "files", "render_record": "file", "out": "new_file"},
    "verify": {"file": "file", "source": "file"},
}
def _check_path_text(raw):
    _validate_local_path_syntax(raw)


def _link(path):
    return path.is_symlink() or getattr(path, "is_junction", lambda: False)()


def _workspace(raw):
    _check_path_text(raw)
    _assert_local_drive(Path(raw))
    path = Path(raw).resolve(strict=True)
    if not path.is_dir() or str(path).startswith(("\\\\", "//")):
        raise ValueError("Workspace must be an existing local directory")
    return path


def _path_arg(workspace, raw, kind):
    _check_path_text(raw)
    path = Path(raw)
    if PureWindowsPath(raw).is_absolute() and not path.is_absolute():
        raise ValueError("Path format does not match this host")
    candidate = path if path.is_absolute() else workspace / path
    if not candidate.is_relative_to(workspace):
        raise ValueError("Path is outside the explicit workspace")
    relative = candidate.relative_to(workspace)
    current = workspace
    for part in relative.parts:
        if part.endswith((" ", ".")) and part not in (".", ".."):
            raise ValueError("Ambiguous trailing space or dot in workspace path")
        current = current / part
        if _link(current):
            raise ValueError("Symlink or junction paths are prohibited")
    new = kind.startswith("new_")
    if new:
        if candidate == workspace or candidate.exists() or _link(candidate):
            raise ValueError("Output already exists; choose a new file or directory")
        resolved = candidate.parent.resolve(strict=True) / candidate.name
        if not candidate.parent.is_dir():
            raise ValueError("Output parent must be an existing directory")
    else:
        resolved = candidate.resolve(strict=True)
        if kind == "file" and not resolved.is_file():
            raise ValueError("Expected an existing regular local file")
        if kind == "dir" and not resolved.is_dir():
            raise ValueError("Expected an existing local directory")
        if kind == "either" and not (resolved.is_dir() or resolved.is_file()):
            raise ValueError("Expected an existing local folder or CSV")
        if resolved.is_file() and resolved.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("Input file exceeds the adapter's 64 MiB limit")
    _assert_local_drive(resolved)
    if not resolved.is_relative_to(workspace):
        raise ValueError("Resolved path is outside the explicit workspace")
    return resolved


def _schema_value(definition, value, name):
    kind = definition["type"]
    if kind == "string":
        if (type(value) is not str or not value.strip()
                or not definition["minLength"] <= len(value) <= definition["maxLength"]):
            raise ValueError(f"{name} must be a nonempty bounded string")
    elif kind == "integer":
        if type(value) is not int or ("enum" in definition and value not in definition["enum"]) or (
                "enum" not in definition and not definition["minimum"] <= value <= definition["maximum"]):
            raise ValueError(f"{name} must be an integer in the allowed set or range")
    elif kind == "boolean":
        if type(value) is not bool:
            raise ValueError(f"{name} must be boolean")
    elif kind == "array":
        if type(value) is not list or not definition["minItems"] <= len(value) <= definition["maxItems"]:
            raise ValueError(f"{name} must be a bounded nonempty list")
        for item in value:
            _schema_value(definition["items"], item, name)
    return value


def _arguments(workspace, name, supplied):
    if type(supplied) is not dict:
        raise ValueError("Tool arguments must be an object")
    schema = _TOOL_BY_NAME[name]["inputSchema"]
    if set(supplied) - set(schema["properties"]):
        raise ValueError("Unsupported tool argument")
    if set(schema["required"]) - set(supplied):
        raise ValueError("Missing required tool argument(s)")
    result = {"cmd": name}
    total_input = 0
    output_paths = set()
    for key, definition in schema["properties"].items():
        value = supplied.get(key, definition.get("default"))
        if key not in supplied and value is None:
            result[key] = None
            continue
        _schema_value(definition, value, key)
        kind = _PATH_FIELDS[name].get(key)
        if kind == "files":
            value = [_path_arg(workspace, part, "file") for part in value]
            total_input += sum(p.stat().st_size for p in value)
        elif kind:
            value = _path_arg(workspace, value, kind)
            if kind.startswith("new_"):
                if value in output_paths:
                    raise ValueError("Output paths must differ")
                output_paths.add(value)
            elif value.is_file():
                total_input += value.stat().st_size
        result[key] = value
    if name == "batch-quality":
        from .batch_quality import MAX_BATCH
        manifest = read_json_document(result["manifest"], max_bytes=1024*1024)
        candidates = manifest["candidates"]
        if not isinstance(candidates, list) or not 2 <= len(candidates) <= MAX_BATCH:
            raise ValueError("Invalid bounded manifest candidates")
        seen = set()
        for item in candidates:
            if not isinstance(item, dict):
                raise ValueError("Invalid manifest candidate")
            for field in ("path", "preview_320", "preview_160", "render_record", "brief", "studio_plan"):
                if item.get(field) is None:
                    continue
                if not isinstance(item[field], str):
                    raise ValueError("Manifest file paths must be strings")
                rel = Path(item[field])
                if rel.is_absolute() or rel.drive or ".." in rel.parts:
                    raise ValueError("Manifest file path must remain under manifest directory")
                nested = _path_arg(workspace, str(result["manifest"].parent/rel), "file")
                if nested not in seen:
                    total_input += nested.stat().st_size
                    seen.add(nested)
        if result.get("source_map"):
            source_map = read_json_document(result["source_map"], max_bytes=1024*1024)
            if not isinstance(source_map, dict) or len(source_map) > 5000:
                raise ValueError("Source map must be a bounded digest-to-path object")
            for file_name in source_map.values():
                if not isinstance(file_name, str):
                    raise ValueError("Source map file paths must be strings")
                # CLI source maps resolve relative paths from its cwd; normalize
                # to workspace absolute paths is forbidden because evidence bytes
                # would change, so MCP accepts only absolute workspace paths.
                if not Path(file_name).is_absolute():
                    raise ValueError("MCP source-map paths must be absolute within workspace")
                nested = _path_arg(workspace, file_name, "file")
                if nested not in seen:
                    total_input += nested.stat().st_size
                    seen.add(nested)
    if total_input > MAX_TOTAL_INPUT_BYTES:
        raise ValueError("Explicit input files exceed the adapter's 128 MiB total limit")
    return argparse.Namespace(**result)


class _BoundedCapture(io.StringIO):
    def write(self, text):
        if self.tell() + len(text) > MAX_CAPTURE_CHARS:
            raise ValueError("CLI report exceeded adapter capture size; check output files before retrying")
        return super().write(text)


def _compact(workspace, args, report, code):
    compact = {"operation": args.cmd, "ok": code == 0, "exit_code": code}
    for key in ("evidence_id", "valid", "source_rechecked", "sha256", "disposition", "candidate_count"):
        if key in report:
            compact[key] = report[key]
    for key in ("out", "output_dir", "preview", "record"):
        path = getattr(args, key, None)
        if path is not None:
            compact[key] = path.relative_to(workspace).as_posix()
    if args.cmd == "review":
        compact["manifest"] = (args.output_dir / "manifest.json").relative_to(workspace).as_posix()
    coverage = report.get("coverage")
    if type(coverage) is dict:
        # Large/sensitive diagnostics remain in the explicitly named report file.
        compact["coverage"] = {k: v for k, v in coverage.items()
                               if type(v) in (int, float, bool) or v is None}
        for key in ("failures", "skipped", "skipped_paths"):
            if type(coverage.get(key)) is list:
                compact["coverage"][key + "_count"] = len(coverage[key])
    compact["note"] = "See saved artifact(s) for detail; no truth, rights or audience-performance verification."
    return compact


def _json(value):
    return json.dumps(value, ensure_ascii=True, allow_nan=False, separators=(",", ":"))


def _rpc_error(request_id, code, message, data=None):
    error = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": request_id, "error": error}


def _tool_result(data, error=False):
    return {"content": [{"type": "text", "text": _json(data)}],
            "structuredContent": data, "isError": error}


class Server:
    def __init__(self, workspace):
        self.workspace = workspace
        self.legacy_state = "new"
        self.recent_calls = deque()

    def _call(self, name, supplied):
        now = time.monotonic()
        while self.recent_calls and now - self.recent_calls[0] >= 60:
            self.recent_calls.popleft()
        if len(self.recent_calls) >= MAX_CALLS_PER_MINUTE:
            return _tool_result({"operation": name, "error": "Tool rate limit reached; retry later"}, True)
        self.recent_calls.append(now)
        try:
            args = _arguments(self.workspace, name, supplied)
            if name == "annotations":
                # Strict preflight even when the shared CLI's input parser is older.
                read_json_document(args.input)
            capture = _BoundedCapture()
            with redirect_stdout(capture):
                code = run(args)
            report = json.loads(capture.getvalue())
            if type(report) is not dict:
                raise ValueError("Unexpected CLI report shape")
            data = _compact(self.workspace, args, report, code)
            return _tool_result(data, code != 0)
        except (ValueError, OSError, KeyError, TypeError, ImportError, OverflowError, RecursionError) as exc:
            return _tool_result({"operation": name, "error": str(exc)[:700]}, True)

    def handle(self, request):
        if type(request) is not dict or request.get("jsonrpc") != "2.0":
            return _rpc_error(None, -32600, "Invalid JSON-RPC request")
        request_id = request.get("id")
        notification = "id" not in request
        if not notification and (type(request_id) not in (str, int)
                or type(request_id) is str and len(request_id) > 256
                or type(request_id) is int and abs(request_id) > 2**53 - 1):
            return _rpc_error(None, -32600, "Invalid or oversized request ID")
        method = request.get("method")
        if type(method) is not str:
            return None if notification else _rpc_error(request_id, -32600, "Invalid request method")
        params = request.get("params", {})
        if type(params) is not dict:
            return None if notification else _rpc_error(request_id, -32602, "Invalid params")
        if notification:
            # Never execute a tool from an unacknowledged notification.
            if method == "notifications/initialized" and self.legacy_state == "await_initialized":
                self.legacy_state = "ready"
            return None

        meta = params.get("_meta")
        modern = method == "server/discover" or (type(meta) is dict and META_PREFIX + "protocolVersion" in meta)

        def respond(result):
            if modern:
                result = {"resultType": "complete", **result,
                          "_meta": {META_PREFIX + "serverInfo": SERVER_INFO}}
            return {"jsonrpc": "2.0", "id": request_id, "result": result}

        if modern:
            if type(meta) is not dict or type(meta.get(META_PREFIX + "protocolVersion")) is not str:
                return _rpc_error(request_id, -32602, "Modern requests require protocolVersion metadata")
            version = meta[META_PREFIX + "protocolVersion"]
            if version != MODERN:
                return _rpc_error(request_id, -32022, "Unsupported protocol version",
                                  {"supported": SUPPORTED, "requested": version})
            if type(meta.get(META_PREFIX + "clientCapabilities")) is not dict:
                return _rpc_error(request_id, -32602, "Modern requests require clientCapabilities metadata")
            if method == "server/discover":
                if set(params) != {"_meta"}:
                    return _rpc_error(request_id, -32602, "Invalid discovery params")
                return respond({"supportedVersions": SUPPORTED, "capabilities": {"tools": {"listChanged": False}},
                                "instructions": INSTRUCTIONS})
        elif method == "initialize":
            if self.legacy_state != "new":
                return _rpc_error(request_id, -32600, "Already initialized")
            if (type(params.get("protocolVersion")) is not str or type(params.get("capabilities")) is not dict
                    or type(params.get("clientInfo")) is not dict):
                return _rpc_error(request_id, -32602, "Malformed initialize params")
            self.legacy_state = "await_initialized"
            return respond({"protocolVersion": LEGACY, "capabilities": {"tools": {"listChanged": False}},
                            "serverInfo": SERVER_INFO, "instructions": INSTRUCTIONS})
        if method == "ping":
            return respond({})
        if not modern and self.legacy_state != "ready":
            return _rpc_error(request_id, -32600, "Initialize and send initialized notification first")
        if method == "tools/list":
            if set(params) - {"_meta", "cursor"} or "cursor" in params:
                return _rpc_error(request_id, -32602, "Invalid tools list cursor or params")
            return respond({"tools": TOOLS})
        if method == "tools/call":
            if set(params) - {"_meta", "name", "arguments"}:
                return _rpc_error(request_id, -32602, "Invalid tool-call parameters")
            name = params.get("name")
            arguments = params.get("arguments", {})
            if type(name) is not str or name not in _TOOL_BY_NAME:
                return _rpc_error(request_id, -32602, "Unknown tool")
            if type(arguments) is not dict:
                return _rpc_error(request_id, -32602, "Malformed tool arguments")
            return respond(self._call(name, arguments))
        return _rpc_error(request_id, -32601, "Method not found")


def _reject_constant(value):
    raise ValueError("Non-finite JSON number")


def _unique_object(pairs):
    output = {}
    for key, value in pairs:
        if key in output:
            raise ValueError("Duplicate JSON key")
        output[key] = value
    return output


def _bounded_error_id(request_id):
    if type(request_id) is str and len(request_id) <= 256:
        return request_id
    if type(request_id) is int and abs(request_id) <= 2**53 - 1:
        return request_id
    return None


def serve(workspace, reader, writer):
    server = Server(workspace)
    while True:
        line = reader.readline(MAX_MESSAGE_BYTES + 1)
        if not line:
            return
        if len(line) > MAX_MESSAGE_BYTES or not line.endswith(b"\n"):
            while line and not line.endswith(b"\n"):
                line = reader.readline(MAX_MESSAGE_BYTES + 1)
            response = _rpc_error(None, -32700, "Oversized or non-delimited message")
        else:
            try:
                request = json.loads(line.decode("utf-8"), object_pairs_hook=_unique_object,
                                     parse_constant=_reject_constant, parse_float=_finite_float)
                response = server.handle(request)
            except (UnicodeError, ValueError, RecursionError):
                response = _rpc_error(None, -32700, "Invalid JSON")
            except Exception:
                request_id = request.get("id") if type(request) is dict else None
                response = _rpc_error(_bounded_error_id(request_id),
                                      -32603, "Internal server error")
        if response is not None:
            try:
                encoded = _json(response).encode("utf-8") + b"\n"
                if len(encoded) > MAX_RESPONSE_BYTES:
                    encoded = _json(_rpc_error(_bounded_error_id(response.get("id")), -32603,
                        "Response exceeded size limit; check explicit output files before retrying")).encode("utf-8") + b"\n"
                writer.write(encoded)
                writer.flush()
            except BrokenPipeError:
                return


def main(argv=None):
    parser = argparse.ArgumentParser(description="Local RET stdio MCP server")
    parser.add_argument("--workspace", required=True, help="Existing explicit local workspace")
    args = parser.parse_args(argv)
    try:
        workspace = _workspace(args.workspace)
    except (ValueError, OSError) as exc:
        print(f"Invalid RET MCP workspace: {exc}", file=sys.stderr)
        return 2
    serve(workspace, sys.stdin.buffer, sys.stdout.buffer)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
