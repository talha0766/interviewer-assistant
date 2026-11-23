"""Text extraction for uploaded documents: PDF, DOCX, PPTX, TXT/MD/CSV, HTML, and images.
Scanned PDFs and images are read with Gemini (the `ocr` callback) because they contain no text layer."""
import io
import re

TEXT_EXT = (".txt", ".md", ".csv", ".json", ".rtf")
IMAGE_MIME = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp",
              ".heic": "image/heic", ".heif": "image/heif"}
SUPPORTED = ".pdf .docx .pptx .txt .md .csv .json .html .htm " + " ".join(IMAGE_MIME)


class UnsupportedFile(ValueError):
    pass


def extract_text(filename: str, data: bytes, ocr=None) -> str:
    """ocr(data, mime) -> str is used for scanned PDFs and images."""
    name = (filename or "").lower()
    ext = name[name.rfind("."):] if "." in name else ""

    if ext == ".pdf":
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        text = "\n".join((p.extract_text() or "") for p in reader.pages).strip()
        # little or no text layer -> scanned / image-only PDF
        if ocr and len(text) < 80 * max(1, len(reader.pages)):
            text = ocr(data, "application/pdf") or text
        return text
    if ext in IMAGE_MIME:
        if not ocr:
            raise UnsupportedFile(f"image files need Gemini OCR")
        return ocr(data, IMAGE_MIME[ext])
    if ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [p.text for p in d.paragraphs]
        for table in d.tables:  # resumes often lay out skills/experience in tables
            for row in table.rows:
                parts.append(" | ".join(c.text.strip() for c in row.cells))
        return "\n".join(p for p in parts if p.strip()).strip()
    if ext == ".pptx":
        from pptx import Presentation
        prs = Presentation(io.BytesIO(data))
        slides = []
        for i, slide in enumerate(prs.slides, 1):
            lines = [sh.text_frame.text for sh in slide.shapes if sh.has_text_frame and sh.text_frame.text.strip()]
            slides.append(f"[Slide {i}]\n" + "\n".join(lines))
        return "\n\n".join(slides).strip()
    if ext in (".html", ".htm"):
        html = data.decode("utf-8", errors="ignore")
        html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
        text = re.sub(r"<[^>]+>", " ", html)
        return re.sub(r"[ \t]+", " ", re.sub(r"\n\s*\n+", "\n\n", text)).strip()
    if ext in TEXT_EXT or not ext:
        return data.decode("utf-8", errors="ignore").strip()
    if ext == ".doc":
        raise UnsupportedFile(f"old .doc format - save it as .docx or PDF")
    raise UnsupportedFile(f"unsupported type (supported: {SUPPORTED})")


def guess_name(filename: str, text: str) -> str:
    """Best-effort candidate name: first short non-empty line of the resume, else the file name."""
    for line in text.splitlines():
        line = line.strip().strip("#*").strip()
        if 2 <= len(line.split()) <= 4 and len(line) < 40 and not any(ch.isdigit() for ch in line) and "@" not in line:
            return line
    return (filename or "Candidate").rsplit(".", 1)[0].replace("_", " ").replace("-", " ").title()