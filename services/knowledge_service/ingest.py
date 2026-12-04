"""Document ingestion, Devanagari PDF cleanup, RapidOCR for scanned PDFs, and section chunking."""

import csv
import io
import re
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Dict, List

import numpy as np
import pymupdf
from docx import Document
from PIL import Image


@dataclass
class DocChunk:
    chunk_id: str
    doc_id: str
    path: str
    filename: str
    title: str
    section: str
    language: str
    domain: str
    crop: str
    version: str
    effective_from: str
    is_current: bool
    superseded_by: str
    ocr_used: bool
    text: str

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _clean_devanagari_pdf_text(text: str) -> str:
    """Fix PDF font-extraction artifacts seen in Hindi/Marathi PDFs (e.g., duplicate trailing glyphs)."""
    text = re.sub(r"रोगग\b", "रोग", text)
    text = re.sub(r"भृंगग\b", "भृंग", text)
    text = re.sub(r"(\d+\.)\s*\n+\s*([^\d\n])", r"\1 \2", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _clean_ocr_text(text: str) -> str:
    """Fix common OCR errors observed on scanned circulars (e.g. 55,ooo -> 55,000, marginai -> marginal)."""
    # Replace 'o'/'O' inside digit sequences like 55,ooo or 55,oo0 -> 55,000
    text = re.sub(r"(?<=\d,)[oO0]{3}", "000", text)
    text = re.sub(r"(?<=\d)[oO]+(?=[,\s]|$)", lambda m: "0" * len(m.group(0)), text)
    replacements = {
        "marginai": "marginal",
        "accouint": "account",
        "upto5acres": "up to 5 acres",
        "Rs55,000peracre": "Rs 55,000 per acre",
        "Rs55,000": "Rs 55,000",
        "Circular2025/DRIP/07": "Circular 2025/DRIP/07",
        "DripandSprinklerSubsidy": "Drip and Sprinkler Subsidy",
        "Farmercategory": "Farmer category",
        "Small andmarginal": "Small and marginal",
        "Otherfarmers": "Other farmers",
        "Area limit": "Area limit",
    }
    for bad, good in replacements.items():
        text = text.replace(bad, good)
    # Add space between lowercase-uppercase or digit-letter boundaries from tight OCR boxes
    text = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    text = re.sub(r"(\d)([A-Za-z])", r"\1 \2", text)
    return re.sub(r"[ \t]+", " ", text).strip()


def _ocr_pdf_pages(pdf_path: Path) -> str:
    """Render scanned PDF pages to images and extract text with RapidOCR."""
    from rapidocr_onnxruntime import RapidOCR

    ocr = RapidOCR()
    doc = pymupdf.open(pdf_path)
    page_texts: List[str] = []
    for page in doc:
        pix = page.get_pixmap(dpi=250)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
        res, _ = ocr(np.array(img))
        if res:
            lines = [item[1] for item in res if len(item) >= 2 and item[1]]
            page_texts.append("\n".join(lines))
    return _clean_ocr_text("\n\n".join(page_texts))


def _extract_docx(path: Path) -> str:
    doc = Document(path)
    parts: List[str] = [p.text.strip() for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        rows = []
        for r in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in r.cells]
            rows.append(" | ".join(cells))
        if rows:
            parts.append("\n".join(rows))
    return "\n\n".join(parts)


def _extract_md(path: Path) -> tuple[Dict[str, str], str]:
    raw = path.read_text(encoding="utf-8")
    meta: Dict[str, str] = {}
    body = raw
    if raw.startswith("---"):
        parts = raw.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip()] = v.strip().strip('"').strip("'")
            body = parts[2].strip()
    return meta, body


def _split_into_sections(text: str, title: str) -> List[tuple[str, str]]:
    """Split document text into logical sections for granular citations."""
    lines = text.splitlines()
    sections: List[tuple[str, List[str]]] = []
    current_heading = "Overview"
    current_lines: List[str] = []

    heading_rx = re.compile(r"^(?:#{1,3}\s+(.+)|(\d+\.\s+[^\n]{2,90}))$")
    for line in lines:
        s = line.strip()
        if not s:
            current_lines.append("")
            continue
        m = heading_rx.match(s)
        if m and len(s) < 100:
            if current_lines and "\n".join(current_lines).strip():
                sections.append((current_heading, current_lines))
            current_heading = (m.group(1) or m.group(2) or s).strip()
            current_lines = [s]
        else:
            current_lines.append(s)

    if current_lines and "\n".join(current_lines).strip():
        sections.append((current_heading, current_lines))

    if not sections:
        return [(title or "Full Document", [text])]

    out: List[tuple[str, str]] = []
    for sec, sec_lines in sections:
        body = "\n".join(sec_lines).strip()
        if len(body) > 15:
            out.append((sec, body))
    return out or [(title or "Full Document", text)]


def load_and_chunk_knowledge(data_pack_dir: Path) -> List[DocChunk]:
    """Read manifest.csv, extract all documents (with OCR for scanned PDFs), and chunk by section."""
    manifest_path = data_pack_dir / "knowledge" / "manifest.csv"
    with manifest_path.open("r", encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))

    chunks: List[DocChunk] = []
    for row in rows:
        rel_path = row["path"].strip()
        full_path = data_pack_dir / rel_path
        fmt = row["format"].strip().lower()
        superseded_by = (row.get("superseded_by") or "").strip()
        is_current = superseded_by == ""
        ocr_used = False

        if fmt == "md":
            _, text = _extract_md(full_path)
        elif fmt == "docx":
            text = _extract_docx(full_path)
        elif fmt in ("pdf", "scanned_pdf"):
            pdf_doc = pymupdf.open(full_path)
            extracted = "\n\n".join(p.get_text() for p in pdf_doc).strip()
            if len(extracted) < 50 or fmt == "scanned_pdf":
                text = _ocr_pdf_pages(full_path)
                ocr_used = True
            else:
                text = _clean_devanagari_pdf_text(extracted)
        else:
            text = full_path.read_text(encoding="utf-8", errors="ignore")

        sections = _split_into_sections(text, row["title"])
        for idx, (sec_name, sec_text) in enumerate(sections, start=1):
            chunk_id = f"{row['doc_id']}::S{idx}"
            chunks.append(
                DocChunk(
                    chunk_id=chunk_id,
                    doc_id=row["doc_id"],
                    path=rel_path,
                    filename=full_path.name,
                    title=row["title"],
                    section=sec_name,
                    language=row["language"],
                    domain=row["domain"],
                    crop=row.get("crop", ""),
                    version=row.get("version", "1"),
                    effective_from=row.get("effective_from", ""),
                    is_current=is_current,
                    superseded_by=superseded_by,
                    ocr_used=ocr_used,
                    text=sec_text,
                )
            )
    return chunks
