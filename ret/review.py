"""Create local review pages with an auditable index, not a visual review."""
from __future__ import annotations

from hashlib import sha256
import json
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from .metrics import _load

MAX_IMAGES = 1000
_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def _is_link(path):
    return path.is_symlink() or path.is_junction()


def _file_candidates(root):
    skipped = []
    paths = []

    def scan_error(exc):
        raise ValueError("Could not enumerate all source folders") from exc

    for dirname, dirs, files in os.walk(root, onerror=scan_error, followlinks=False):
        base = Path(dirname)
        for name in dirs[:]:
            child = base / name
            if _is_link(child):
                skipped.append(child.relative_to(root).as_posix())
                dirs.remove(name)
        for name in files:
            child = base / name
            if child.suffix.lower() in _EXTENSIONS:
                paths.append(child)
                if len(paths) > MAX_IMAGES:
                    raise ValueError(f"At most {MAX_IMAGES} source images are supported")
    paths.sort(key=lambda p: (p.relative_to(root).as_posix().casefold(), p.relative_to(root).as_posix()))
    return paths, sorted(skipped)


def _image_id(filename, digest):
    return sha256(filename.encode("utf-8") + b"\0" + bytes.fromhex(digest)).hexdigest()


def build_contact_sheets(folder, output_dir, columns=4, rows=4, tile_width=320) -> dict:
    """Render each eligible image once at a bounded review size and map its origin.

    Slots are assigned to successful decodes, never to failures; source numbers
    remain stable within the sorted input set even if one file fails decoding.
    """
    if type(columns) is not int or not 1 <= columns <= 6:
        raise ValueError("columns must be an integer from 1 through 6")
    if type(rows) is not int or not 1 <= rows <= 6:
        raise ValueError("rows must be an integer from 1 through 6")
    if type(tile_width) is not int or not 160 <= tile_width <= 640:
        raise ValueError("tile_width must be an integer from 160 through 640")
    root = Path(folder).resolve(strict=True)
    if not root.is_dir():
        raise ValueError("Source must be an existing directory")
    raw_output = Path(output_dir)
    if raw_output.exists() or raw_output.is_symlink():
        raise FileExistsError("Output directory must not already exist")
    output = raw_output.parent.resolve(strict=True) / raw_output.name
    if output.is_relative_to(root):
        raise ValueError("Output directory cannot be inside the input directory")
    candidates, skipped = _file_candidates(root)
    if not candidates:
        raise ValueError("No supported source images found")
    output.mkdir(exist_ok=False)
    entries = []
    failures = []
    sheets = []
    page = None
    capacity = columns * rows
    tile_height = round(tile_width * 9 / 16)
    caption_height = 36
    cell_height = tile_height + caption_height
    font = ImageFont.load_default(size=16)

    def finish_page():
        if page is None:
            return
        number = len(sheets) + 1
        name = f"sheet-{number:03d}.png"
        path = output / name
        with path.open("xb") as stream:
            page.save(stream, format="PNG")
        contents = path.read_bytes()
        sheets.append({
            "page": number, "filename": name, "sha256": sha256(contents).hexdigest(),
            "width": page.width, "height": page.height,
            "image_ids": [e["image_id"] for e in entries if e["page"] == number],
        })

    for number, path in enumerate(candidates, 1):
        relative = path.relative_to(root).as_posix()
        try:
            if _is_link(path) or not path.resolve(strict=True).is_relative_to(root):
                raise ValueError("Linked source files are not read")
            image, source = _load(path)
        except (OSError, ValueError, Image.DecompressionBombError) as exc:
            failures.append({
                "source_number": number, "relative_path": relative,
                "error_type": type(exc).__name__,
                "error": "Image could not be safely decoded; check format, size or path limits.",
            })
            continue
        image_id = _image_id(relative, source["sha256"])
        slot = len(entries) % capacity
        if slot == 0:
            finish_page()
            page = Image.new("RGB", (columns * tile_width, rows * cell_height), "#202020")
        page_number = len(sheets) + 1
        row, col = divmod(slot, columns)
        x, y = col * tile_width, row * cell_height
        scale = min(tile_width / image.width, tile_height / image.height)
        fitted = image.resize((max(1, round(image.width * scale)), max(1, round(image.height * scale))), Image.Resampling.LANCZOS)
        page.paste(fitted, (x + (tile_width - fitted.width) // 2, y + (tile_height - fitted.height) // 2))
        draw = ImageDraw.Draw(page)
        draw.text((x + 6, y + tile_height + 8), f"#{number:04d}  {image_id[:12]}", font=font, fill="white")
        entries.append({
            "source_number": number, "image_id": image_id, "sha256": source["sha256"],
            "relative_path": relative, "source_width": source["width"], "source_height": source["height"],
            "source_format": source["format"], "page": page_number, "row": row + 1, "column": col + 1,
            "preview_width": fitted.width, "preview_height": fitted.height,
        })
    finish_page()
    manifest = {
        "schema": "ret.contact-sheets.v1",
        "coverage": {
            "eligible_files": len(candidates), "attempted_files": len(candidates),
            "successes": len(entries), "failures": len(failures),
            "generated_pages": len(sheets), "skipped_linked_directories": skipped,
            "all_eligible_images_rendered": len(entries) == len(candidates) and not skipped,
            "visually_inspected": False, "visual_inspection_count": 0,
        },
        "layout": {"columns": columns, "rows": rows, "tile_width": tile_width, "tile_height": tile_height},
        "sheets": sheets, "entries": entries, "failures": failures,
        "limitations": [
            "Only recursively enumerated JPEG, PNG and WebP files are candidates.",
            "Linked directories are disclosed, not followed. Unsupported extensions are outside the eligible-file count.",
            "Image IDs hash relative path plus source SHA-256; duplicate content has separate occurrence IDs.",
            "Tiles are aspect-preserving, scaled to fit and white-composited; inspect originals for finer detail.",
            "Contact-sheet generation is not agent or human visual inspection. No semantic conclusions have been made.",
        ],
    }
    with (output / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, indent=2, ensure_ascii=False)
        stream.write("\n")
    return manifest
