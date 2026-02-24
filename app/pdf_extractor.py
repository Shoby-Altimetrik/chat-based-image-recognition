from __future__ import annotations

import base64
import math
import os
from dataclasses import dataclass, field
from typing import List

import fitz  # PyMuPDF

from .models import ImageRecord

DEFAULT_RENDER_DPI = 300
DEFAULT_IMAGE_RENDER_DPI = 350
DEFAULT_MAX_RENDER_PIXELS = 12_000_000


@dataclass
class ExtractedImage:
    page: int
    image_bytes: bytes
    ext: str
    rendered: bool

    @property
    def mime_type(self) -> str:
        if self.ext.lower() in {"jpg", "jpeg"}:
            return "image/jpeg"
        if self.ext.lower() == "png":
            return "image/png"
        if self.ext.lower() == "bmp":
            return "image/bmp"
        return f"image/{self.ext.lower()}"

    def to_record(self) -> ImageRecord:
        encoded = base64.b64encode(self.image_bytes).decode("ascii")
        data_url = f"data:{self.mime_type};base64,{encoded}"
        return ImageRecord(
            page=self.page,
            mime_type=self.mime_type,
            data_url=data_url,
            rendered=self.rendered,
        )


@dataclass
class ExtractionResult:
    images: List[ImageRecord]
    logs: List[str] = field(default_factory=list)
    pdf_size_bytes: int = 0
    fallback_dpi: int = DEFAULT_RENDER_DPI
    image_dpi: int = DEFAULT_IMAGE_RENDER_DPI
    dpi_profile: str = "balanced"


def _append_log(logs: List[str], message: str) -> None:
    logs.append(message)


def _resolve_int_env(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        parsed = int(raw)
    except ValueError:
        return default
    return max(minimum, min(maximum, parsed))


def _resolve_render_dpi(name: str, default: int) -> int:
    return _resolve_int_env(name, default, minimum=72, maximum=600)


def _resolve_optional_int_env(name: str, minimum: int, maximum: int) -> int | None:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return None
    try:
        parsed = int(raw)
    except ValueError:
        return None
    return max(minimum, min(maximum, parsed))


def _adaptive_dpi_from_pdf_size(pdf_size_bytes: int) -> tuple[str, int, int, int]:
    size_mb = pdf_size_bytes / (1024 * 1024)
    if size_mb <= 8:
        return "high", 340, 420, 16_000_000
    if size_mb <= 30:
        return "balanced", 300, 350, 12_000_000
    if size_mb <= 80:
        return "large", 250, 300, 10_000_000
    if size_mb <= 160:
        return "xlarge", 220, 260, 9_000_000
    return "xxlarge", 180, 220, 8_000_000


def _adjusted_dpi_for_budget(rect: fitz.Rect, target_dpi: int, max_pixels: int) -> int:
    pixel_w = max(1.0, rect.width * target_dpi / 72.0)
    pixel_h = max(1.0, rect.height * target_dpi / 72.0)
    pixel_count = pixel_w * pixel_h
    if pixel_count <= max_pixels:
        return target_dpi

    scale = math.sqrt(max_pixels / pixel_count)
    adjusted = int(target_dpi * scale)
    return max(72, min(target_dpi, adjusted))


def _render_clip_png(page: fitz.Page, rect: fitz.Rect, dpi: int, max_pixels: int) -> tuple[bytes, int]:
    clipped = fitz.Rect(rect) & page.rect
    if clipped.is_empty or clipped.width <= 0 or clipped.height <= 0:
        raise ValueError("Empty clip rectangle")
    used_dpi = _adjusted_dpi_for_budget(clipped, dpi, max_pixels)
    pix = page.get_pixmap(dpi=used_dpi, clip=clipped, alpha=False)
    return pix.tobytes("png"), used_dpi


def extract_images(pdf_bytes: bytes) -> ExtractionResult:
    logs: List[str] = []
    pdf_size_bytes = len(pdf_bytes)
    profile_name, auto_render_dpi, auto_image_dpi, auto_max_pixels = _adaptive_dpi_from_pdf_size(
        pdf_size_bytes
    )
    manual_render_dpi = _resolve_optional_int_env("PDF_RENDER_DPI", minimum=72, maximum=600)
    manual_image_dpi = _resolve_optional_int_env("PDF_IMAGE_DPI", minimum=72, maximum=600)
    render_dpi = manual_render_dpi or auto_render_dpi
    image_render_dpi = manual_image_dpi or auto_image_dpi
    dpi_profile = profile_name if not (manual_render_dpi or manual_image_dpi) else "manual_override"
    max_render_pixels = _resolve_int_env(
        "PDF_MAX_RENDER_PIXELS",
        auto_max_pixels,
        minimum=1_000_000,
        maximum=200_000_000,
    )
    _append_log(logs, f"Received PDF payload ({pdf_size_bytes} bytes).")
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    extracted: List[ExtractedImage] = []
    _append_log(logs, f"Opened PDF successfully ({len(doc)} page(s)).")
    _append_log(
        logs,
        (
            f"Adaptive DPI profile={dpi_profile}; fallback_dpi={render_dpi}, "
            f"image_dpi={image_render_dpi}, max_pixels={max_render_pixels}."
        ),
    )

    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            page = doc.load_page(page_index)
            images = page.get_images(full=True)
            _append_log(logs, f"Page {page_number}: found {len(images)} embedded image reference(s).")

            if not images:
                pix = page.get_pixmap(dpi=render_dpi)
                rendered_bytes = pix.tobytes("png")
                extracted.append(
                    ExtractedImage(
                        page=page_number,
                        image_bytes=rendered_bytes,
                        ext="png",
                        rendered=True,
                    )
                )
                _append_log(
                    logs,
                    (
                        f"Page {page_number}: no embedded images; rendered full page preview "
                        f"({len(rendered_bytes)} bytes, dpi={render_dpi})."
                    ),
                )
                continue

            seen_rects: set[tuple[int, int, int, int, int]] = set()
            rendered_count = 0
            for image in images:
                xref = image[0]
                try:
                    rects = page.get_image_rects(xref)
                except Exception as exc:  # pragma: no cover - defensive for malformed PDFs
                    _append_log(
                        logs, f"Page {page_number}: failed to read rects for xref={xref} ({exc})."
                    )
                    rects = []

                if not rects:
                    try:
                        pix = fitz.Pixmap(doc, xref)
                        if pix.n - pix.alpha >= 4:
                            pix = fitz.Pixmap(fitz.csRGB, pix)
                        rasterized = pix.tobytes("png")
                        extracted.append(
                            ExtractedImage(
                                page=page_number,
                                image_bytes=rasterized,
                                ext="png",
                                rendered=False,
                            )
                        )
                        rendered_count += 1
                        _append_log(
                            logs,
                            (
                                f"Page {page_number}: xref={xref} had no page rect; "
                                f"rasterized stream ({len(rasterized)} bytes)."
                            ),
                        )
                    except Exception as exc:  # pragma: no cover
                        _append_log(
                            logs, f"Page {page_number}: failed to rasterize xref={xref} ({exc})."
                        )
                    continue

                for rect in rects:
                    key = (
                        xref,
                        int(round(rect.x0 * 10)),
                        int(round(rect.y0 * 10)),
                        int(round(rect.x1 * 10)),
                        int(round(rect.y1 * 10)),
                    )
                    if key in seen_rects:
                        continue
                    seen_rects.add(key)
                    try:
                        rendered_bytes, used_dpi = _render_clip_png(
                            page, rect, image_render_dpi, max_render_pixels
                        )
                    except Exception as exc:  # pragma: no cover
                        _append_log(
                            logs,
                            f"Page {page_number}: failed to render xref={xref} clip rect ({exc}).",
                        )
                        continue

                    extracted.append(
                        ExtractedImage(
                            page=page_number,
                            image_bytes=rendered_bytes,
                            ext="png",
                            rendered=False,
                        )
                    )
                    rendered_count += 1
                    _append_log(
                        logs,
                        (
                            f"Page {page_number}: rendered xref={xref} from page clip "
                            f"({len(rendered_bytes)} bytes, dpi={used_dpi})."
                        ),
                    )

            if rendered_count == 0:
                pix = page.get_pixmap(dpi=render_dpi)
                rendered_bytes = pix.tobytes("png")
                extracted.append(
                    ExtractedImage(
                        page=page_number,
                        image_bytes=rendered_bytes,
                        ext="png",
                        rendered=True,
                    )
                )
                _append_log(
                    logs,
                    (
                        f"Page {page_number}: embedded images were unusable; rendered full page preview "
                        f"({len(rendered_bytes)} bytes, dpi={render_dpi})."
                    ),
                )
    finally:
        doc.close()
        _append_log(logs, "Closed PDF document handle.")

    records = [img.to_record() for img in extracted]
    _append_log(logs, f"Extraction complete: produced {len(records)} image result(s).")
    return ExtractionResult(
        images=records,
        logs=logs,
        pdf_size_bytes=pdf_size_bytes,
        fallback_dpi=render_dpi,
        image_dpi=image_render_dpi,
        dpi_profile=dpi_profile,
    )
