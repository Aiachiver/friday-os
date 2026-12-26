"""Inspect a user-selected local image without sending it to any service."""

from __future__ import annotations

from pathlib import Path

from PIL import Image, ImageOps

from app.vision.ocr import ocr_pil_image


def inspect_photo(path: str) -> str:
    try:
        file = Path(path)
        if file.stat().st_size > 25 * 1024 * 1024:
            return "This photo exceeds the 25 MiB limit."
        with Image.open(file) as opened:
            if opened.width * opened.height > 40_000_000:
                return "This photo exceeds the 40 megapixel limit."
            image = ImageOps.exif_transpose(opened)
            image.info.clear()
            width, height = image.size
            result = ocr_pil_image(image)
    except (OSError, ValueError, Image.DecompressionBombError):
        return "I couldn't read this photo. Please choose a valid image."
    details = f"Photo: {width} × {height} pixels. Inspected locally."
    if not result.get("success"):
        return details + "\nLocal text recognition is unavailable. Install/configure Tesseract to read text."
    text = str(result.get("text", "")).strip()
    if not text:
        return details + "\nNo readable text found. Scene understanding needs an approved vision model."
    return details + "\nExtracted text:\n" + text[:8000]
