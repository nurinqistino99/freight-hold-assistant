"""Part 4: small PDF and OCR helpers used by the document pipeline.

pypdfium2  reads the PDF: the text layer of a page, and a picture of the page for OCR.
pytesseract runs Tesseract (installed on this computer) for OCR. Nothing is sent to the cloud.
"""
import re

import pypdfium2 as pdfium
import pytesseract
from PIL import Image, ImageFilter, ImageOps

from config import settings

pytesseract.pytesseract.tesseract_cmd = settings.tesseract_cmd
MIN_TEXT_CHARS = 40          # a page with less text than this is treated as a scan


def open_pdf(path) -> pdfium.PdfDocument:
    return pdfium.PdfDocument(str(path))


def page_text(pdf: pdfium.PdfDocument, index: int) -> str:
    """The text layer of a page ('' for a scanned page)."""
    page = pdf[index]
    text_page = page.get_textpage()
    try:
        return text_page.get_text_range()
    finally:
        text_page.close()
        page.close()


def page_image(pdf: pdfium.PdfDocument, index: int, dpi: int = 300) -> Image.Image:
    """A picture of the page. 300 dpi is the usual resolution for good OCR."""
    page = pdf[index]
    try:
        return page.render(scale=dpi / 72).to_pil().convert("L")      # grey scale
    finally:
        page.close()


def rotation_of(image: Image.Image) -> int:
    """Degrees the page is turned (0, 90, 180, 270), found by Tesseract's OSD. 0 if unsure."""
    try:
        osd = pytesseract.image_to_osd(image, config="--psm 0")
        match = re.search(r"Rotate: (\d+)", osd)
        return int(match[1]) if match else 0
    except pytesseract.TesseractError:
        return 0          # too little text to decide


POOR_CONFIDENCE = 60          # below this we try other clean-ups


def clean_for_ocr(image: Image.Image, variant: int = 0) -> Image.Image:
    """Clean-ups that help poor scans. Variant 0 is used first; 1-3 only when OCR is unsure.
      0: stretch contrast, then black/white at 160
      1: remove speckle noise (median filter) first, then black/white at 140
      2: enlarge 1.5x (small print), then black/white at 180 (faint print)
      3: contrast only, no black/white (keeps thin strokes)"""
    image = ImageOps.autocontrast(image)
    if variant == 1:
        image = image.filter(ImageFilter.MedianFilter(3))
        return image.point(lambda value: 255 if value > 140 else 0)
    if variant == 2:
        image = image.resize((int(image.width * 1.5), int(image.height * 1.5)))
        return image.point(lambda value: 255 if value > 180 else 0)
    if variant == 3:
        return image
    return image.point(lambda value: 255 if value > 160 else 0)


def ocr_page(image: Image.Image, langs: str = "eng+msa") -> tuple[str, float, int]:
    """OCR one page. Returns (text, mean confidence 0-100, rotation applied).

    OSD can be wrong on pages with little text (it once called an upright ID card upside down),
    so when it suggests a rotation we OCR BOTH ways and keep the more confident result."""
    suggested = rotation_of(image)
    best = _ocr_once(image, langs) + (0,)
    if suggested:
        turned = _ocr_once(image.rotate(-suggested, expand=True), langs) + (suggested,)
        if turned[1] > best[1]:
            best = turned
    if 20 <= best[1] < POOR_CONFIDENCE:        # poor scan: try the other clean-ups (not pure noise)
        upright = image.rotate(-best[2], expand=True) if best[2] else image
        for variant in (1, 2, 3):
            attempt = _ocr_once(upright, langs, variant) + (best[2],)
            if attempt[1] > best[1]:
                best = attempt
    return best


def _ocr_once(image: Image.Image, langs: str, variant: int = 0) -> tuple[str, float]:
    data = pytesseract.image_to_data(clean_for_ocr(image, variant), lang=langs, config="--psm 3",
                                     output_type=pytesseract.Output.DICT)
    # Rebuild the text line by line from Tesseract's word list (one OCR run, not two).
    lines: dict[tuple, list[str]] = {}
    confidences = []
    for i, word in enumerate(data["text"]):
        if word.strip() and float(data["conf"][i]) >= 0:
            key = (data["block_num"][i], data["par_num"][i], data["line_num"][i])
            lines.setdefault(key, []).append(word)
            confidences.append(float(data["conf"][i]))
    text = "\n".join(" ".join(words) for _, words in sorted(lines.items()))
    mean = sum(confidences) / len(confidences) if confidences else 0.0
    return text, round(mean, 1)


def available_languages() -> set[str]:
    try:
        return set(pytesseract.get_languages(config=""))
    except Exception:  # noqa: BLE001
        return set()