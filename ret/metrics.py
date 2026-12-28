"""Deterministic pixel measurements; no semantic or performance predictions."""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageOps

MAX_BYTES = 30 * 1024 * 1024
MAX_PIXELS = 40_000_000
FORMATS = {"JPEG", "PNG", "WEBP"}
ANALYSIS_WIDTH = 640


def _load(path):
    path = Path(path)
    if not path.is_file():
        raise ValueError("Source must be a regular image file")
    with path.open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if not data or len(data) > MAX_BYTES:
        raise ValueError("Image must be nonempty and at most 30 MiB")
    with Image.open(BytesIO(data)) as original:
        if original.format not in FORMATS:
            raise ValueError("Only JPEG, PNG and WebP are supported")
        if original.width * original.height > MAX_PIXELS:
            raise ValueError("Image exceeds 40 megapixels")
        if getattr(original, "n_frames", 1) != 1:
            raise ValueError("Animated images are not supported")
        fmt = original.format
        oriented = ImageOps.exif_transpose(original)
        rgba = oriented.convert("RGBA")
        image = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba).convert("RGB")
    source = {
        "filename": path.name, "sha256": sha256(data).hexdigest(),
        "byte_size": len(data), "width": image.width, "height": image.height,
        "format": fmt,
    }
    return image, source


def _scaled_size(size, width):
    return width, max(1, round(size[1] * width / size[0]))


def _round(value):
    return round(float(value), 6)



PERCEPTUAL_VERSION = "ret.perceptual.v1"
_DCT_N = 32
_DCT_BASIS = np.cos(
    np.pi / _DCT_N * np.arange(8, dtype=np.float64)[:, None]
    * (np.arange(_DCT_N, dtype=np.float64)[None, :] + 0.5)
)
_DCT_BASIS[0] /= np.sqrt(2)
_DCT_BASIS *= np.sqrt(2 / _DCT_N)


def _perceptual_signature(image):
    # Fixed grayscale Lanczos resampling; DCT is limited to the lowest 8x8 frequencies.
    gray = image.convert("L")
    dh = np.asarray(gray.resize((9, 8), Image.Resampling.LANCZOS))
    differ = dh[:, 1:] > dh[:, :-1]
    small = np.asarray(gray.resize((_DCT_N, _DCT_N), Image.Resampling.LANCZOS), dtype=np.float64)
    frequencies = _DCT_BASIS @ small @ _DCT_BASIS.T
    ac = frequencies.ravel()[1:]
    # Exact zero coefficients can have tiny platform-dependent floating-point noise.
    rounded_ac = np.round(ac, decimals=8)
    bits = np.zeros(64, dtype=bool)
    bits[1:] = rounded_ac > np.median(rounded_ac)
    deviation = _round(small.std() / 255)
    return {
        "version": PERCEPTUAL_VERSION,
        "dhash_64": np.packbits(differ.ravel()).tobytes().hex(),
        "phash_64": np.packbits(bits).tobytes().hex(),
        "grayscale_stddev": deviation,
        "low_information": deviation < 0.02,
    }


def analyze_image(path) -> dict:
    image, source = _load(path)
    sample = image.copy()
    sample.thumbnail((ANALYSIS_WIDTH, ANALYSIS_WIDTH), Image.Resampling.LANCZOS)
    rgb = np.asarray(sample, dtype=np.float32) / 255.0
    # Gamma-coded Rec.709 coefficients: descriptive pixel statistic, not luminance.
    luma = rgb @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    high, low = rgb.max(axis=2), rgb.min(axis=2)
    saturation = np.divide(high - low, high, out=np.zeros_like(high), where=high != 0)
    quantized = sample.quantize(colors=5, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    colors = quantized.getpalette()
    palette = [
        {"hex": "#%02x%02x%02x" % tuple(colors[3*i:3*i+3]), "share": _round(n / (sample.width * sample.height))}
        for n, i in sorted(quantized.getcolors(), key=lambda x: (-x[0], x[1]))
    ]
    # First-order luma differences measure local edges, not subjects.
    edge = np.zeros_like(luma)
    edge[:, 1:] += np.abs(np.diff(luma, axis=1)) / 2
    edge[1:, :] += np.abs(np.diff(luma, axis=0)) / 2
    regions = []
    h, w = luma.shape
    for row in range(min(3, h)):
        for col in range(min(3, w)):
            rows, cols = min(3, h), min(3, w)
            y0, y1 = h * row // rows, h * (row + 1) // rows
            x0, x1 = w * col // cols, w * (col + 1) // cols
            regions.append({
                "row": row, "column": col,
                "bounds_normalized": [_round(x0/w), _round(y0/h), _round(x1/w), _round(y1/h)],
                "mean_luma": _round(luma[y0:y1, x0:x1].mean()),
                "mean_edge_strength": _round(edge[y0:y1, x0:x1].mean()),
            })
    focal = max(regions, key=lambda r: r["mean_edge_strength"])
    focal_proxy = None if edge.max() == 0 else {
        "row": focal["row"], "column": focal["column"],
        "mean_edge_strength": focal["mean_edge_strength"],
        "definition": "Region of greatest mean local luma difference; not semantic attention",
    }
    return {
        "source": source,
        "observations": {
            "sample_width": sample.width, "sample_height": sample.height,
            "perceptual_signature": _perceptual_signature(image),
            "palette": palette, "brightness_mean_luma": _round(luma.mean()),
            "contrast_luma_stddev": _round(luma.std()),
            "saturation_hsv_mean": _round(saturation.mean()),
            "edge_strength_mean": _round(edge.mean()),
            "grid_regions": regions, "focal_edge_proxy": focal_proxy,
            "mobile_dimensions": [
                {"width": pw, "height": _scaled_size(image.size, pw)[1],
                 "requires_upscale": pw > image.width}
                for pw in (120, 246, 320, 480)
            ],
        },
        "limitations": [
            "Metrics use EXIF-oriented, white-composited RGB pixels, downsampled to at most 640 x 640.",
            "Palette shares describe five-or-fewer quantized color clusters, not exact original colors.",
            "Brightness, contrast, saturation and edge metrics range from 0 to 1.",
            "The grid and focal edge proxy measure luma structure only, not subject identity or actual attention.",
            "No OCR, legibility, semantic content, face identity, emotion, style attribution or CTR was assessed.",
            "Mobile dimensions are aspect-preserving examples, not guaranteed platform layouts.",
            "ICC profiles are not converted; measurements describe decoded RGB values.",
            "Versioned grayscale dHash and DCT pHash are approximate similarity fingerprints, not proof of design identity. Low-information images may collide.",
        ],
    }


def make_preview(path, output, width=320) -> Path:
    if type(width) is not int or not 1 <= width <= 2048:
        raise ValueError("Preview width must be an integer from 1 to 2048")
    output = Path(output)
    if output.suffix.lower() != ".png":
        raise ValueError("Preview output must be a .png file")
    image, _ = _load(path)
    size = _scaled_size(image.size, width)
    if size[0] * size[1] > MAX_PIXELS:
        raise ValueError("Preview exceeds 40 megapixels")
    preview = image.resize(size, Image.Resampling.LANCZOS)
    with output.open("xb") as file:
        preview.save(file, format="PNG")
    return output
