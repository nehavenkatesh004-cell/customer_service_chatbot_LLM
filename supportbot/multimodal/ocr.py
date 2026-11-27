"""OCR and text extraction with image-quality measurement.

TesseractOCR (pytesseract) is used when available. PDFs use their text layer
(pypdf) and fall back to OCR of embedded page images for scanned PDFs.
Every result carries a confidence score and quality metrics, so blurred or
low-resolution images can be sent back to the customer instead of guessed at.
"""
from __future__ import annotations

import io
import os
import shutil
import time
from pathlib import Path
from dataclasses import dataclass, field

from PIL import Image, ImageFilter, ImageOps, ImageStat


@dataclass
class OCRResult:
    text: str
    confidence: float                 # 0-100 (mean word confidence)
    quality: dict = field(default_factory=dict)
    source: str = "ocr"               # ocr | pdf_text | text
    hidden_text: str = ""             # low-contrast text revealed by thresholding (checked for injections)


def sharpness(img: Image.Image) -> float:
    """Variance of a Laplacian-filtered greyscale image (low = blurry)."""
    g = ImageOps.grayscale(img)
    if max(g.size) > 1600:
        g.thumbnail((1600, 1600))
    lap = g.filter(ImageFilter.Kernel((3, 3), [0, 1, 0, 1, -4, 1, 0, 1, 0], scale=1, offset=128))
    return ImageStat.Stat(lap).var[0]


WINDOWS_DEFAULT = Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe")


def tesseract_cmd() -> str | None:
    """TESSERACT_CMD env var, then PATH, then the default Windows install folder."""
    for cand in (os.environ.get("TESSERACT_CMD"), shutil.which("tesseract"), str(WINDOWS_DEFAULT)):
        if cand and Path(cand).exists():
            return cand
    return None


class TesseractOCR:
    def __init__(self, languages: str = "eng", delay_seconds: float = 0.0):
        self.languages = languages
        self.delay = delay_seconds          # used to simulate slow processing in tests/demos
        cmd = tesseract_cmd()
        if cmd:
            try:
                import pytesseract
                pytesseract.pytesseract.tesseract_cmd = cmd
            except ImportError:
                pass

    @staticmethod
    def available() -> bool:
        try:
            import pytesseract  # noqa: F401
        except ImportError:
            return False
        return tesseract_cmd() is not None

    def image(self, img: Image.Image) -> OCRResult:
        import pytesseract
        if self.delay:
            time.sleep(self.delay)
        img = ImageOps.exif_transpose(img).convert("RGB")
        quality = {"width": img.width, "height": img.height, "sharpness": round(sharpness(img), 1)}
        work = ImageOps.grayscale(img)
        if work.width < 1200:                                   # upscale small images for tesseract
            f = 1200 / work.width
            work = work.resize((int(work.width * f), int(work.height * f)), Image.LANCZOS)
        work = ImageOps.autocontrast(work)
        data = pytesseract.image_to_data(work, lang=self.languages, output_type=pytesseract.Output.DICT,
                                         config="--psm 6")
        words, confs, lines, cur_key = [], [], [], None
        for i, word in enumerate(data["text"]):
            conf = float(data["conf"][i])
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            if key != cur_key:
                if words:
                    lines.append(" ".join(words))
                words, cur_key = [], key
            if word.strip() and conf >= 0:
                words.append(word)
                confs.append(conf)
        if words:
            lines.append(" ".join(words))
        mean = sum(confs) / len(confs) if confs else 0.0
        quality["ocr_confidence"] = round(mean, 1)
        quality["words"] = len(confs)
        text = "\n".join(lines)
        # second pass: binarise to expose faint / near-white text that a human would not notice
        revealed = pytesseract.image_to_string(work.point(lambda p: 0 if p < 235 else 255), lang=self.languages,
                                               config="--psm 6")
        known = {ln.strip() for ln in lines}
        hidden = "\n".join(ln for ln in revealed.splitlines() if ln.strip() and ln.strip() not in known)
        return OCRResult(text, round(mean, 1), quality, "ocr", hidden)

    def extract(self, data: bytes, kind: str) -> OCRResult:
        if kind == "text":
            if self.delay:
                time.sleep(self.delay)
            return OCRResult(data.decode("utf-8"), 100.0, {"words": len(data.split())}, "text")
        if kind == "image":
            with Image.open(io.BytesIO(data)) as im:
                return self.image(im)
        if kind == "pdf":
            return self._pdf(data)
        raise ValueError(kind)

    def _pdf(self, data: bytes) -> OCRResult:
        from pypdf import PdfReader
        if self.delay:
            time.sleep(self.delay)
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:10]).strip()
        if len(text.split()) >= 5:
            return OCRResult(text, 95.0, {"pages": len(reader.pages), "words": len(text.split())}, "pdf_text")
        # scanned PDF: OCR the page images
        results = []
        for page in reader.pages[:5]:
            for img in page.images:
                with Image.open(io.BytesIO(img.data)) as im:
                    results.append(self.image(im))
        if not results:
            return OCRResult("", 0.0, {"pages": len(reader.pages), "words": 0}, "ocr")
        conf = sum(r.confidence for r in results) / len(results)
        hidden = "\n".join(r.hidden_text for r in results if r.hidden_text)
        quality = {"pages": len(reader.pages), "sharpness": min(r.quality.get("sharpness", 0) for r in results),
                   "width": min(r.quality.get("width", 0) for r in results), "ocr_confidence": round(conf, 1)}
        return OCRResult("\n".join(r.text for r in results), round(conf, 1), quality, "ocr", hidden)
