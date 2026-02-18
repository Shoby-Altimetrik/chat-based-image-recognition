from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from typing import List

import fitz  # PyMuPDF

from .models import ImageRecord

DEFAULT_RENDER_DPI = 300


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


def _append_log(logs: List[str], message: str) -> None:
    logs.append(message)


def _resolve_render_dpi() -> int:
    raw = os.getenv("PDF_RENDER_DPI")
    if raw is None or raw.strip() == "":
        return DEFAULT_RENDER_DPI
    try:
        parsed = int(raw)
    except ValueError:
        return DEFAULT_RENDER_DPI
    return max(72, min(600, parsed))


def extract_images(pdf_bytes: bytes) -> ExtractionResult:
    logs: List[str] = []
    render_dpi = _resolve_render_dpi()
    _append_log(logs, f"Received PDF payload ({len(pdf_bytes)} bytes).")
    doc = fitz.open(stream=pdf_bytes, filetype="pdf")
    extracted: List[ExtractedImage] = []
    seen_xrefs: set[int] = set()
    _append_log(logs, f"Opened PDF successfully ({len(doc)} page(s)).")
    _append_log(logs, f"Page render DPI for fallback previews: {render_dpi}.")

    try:
        for page_index in range(len(doc)):
            page_number = page_index + 1
            page = doc.load_page(page_index)
            images = page.get_images(full=True)
            _append_log(logs, f"Page {page_number}: found {len(images)} embedded image reference(s).")
            for image in images:
                xref = image[0]
                if xref in seen_xrefs:
                    _append_log(logs, f"Page {page_number}: skipped duplicate image xref={xref}.")
                    continue
                base_image = doc.extract_image(xref)
                seen_xrefs.add(xref)
                extracted.append(
                    ExtractedImage(
                        page=page_number,
                        image_bytes=base_image["image"],
                        ext=base_image["ext"],
                        rendered=False,
                    )
                )
                _append_log(
                    logs,
                    (
                        f"Page {page_number}: extracted embedded image xref={xref} "
                        f"({len(base_image['image'])} bytes, ext={base_image['ext']})."
                    ),
                )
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
    finally:
        doc.close()
        _append_log(logs, "Closed PDF document handle.")

    records = [img.to_record() for img in extracted]
    _append_log(logs, f"Extraction complete: produced {len(records)} image result(s).")
    return ExtractionResult(images=records, logs=logs)
