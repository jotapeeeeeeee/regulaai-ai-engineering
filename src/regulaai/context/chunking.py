"""Contextual chunking preserving document, regulation, and section lineage (Chip Huyen Ch. 6)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class DocumentChunk:
    chunk_id: str
    doc_id: str
    title: str
    regulation: str
    category: str
    section: str
    content: str
    contextual_text: str


def parse_markdown_document(path: Path) -> tuple[dict[str, str], list[tuple[str, str]]]:
    """Parse header metadata and `##` sections from a regulatory markdown circular."""
    raw = path.read_text(encoding="utf-8")
    lines = raw.splitlines()
    title = path.stem
    meta: dict[str, str] = {"doc_id": path.stem, "regulation": path.stem, "category": "general"}
    sections: list[tuple[str, str]] = []
    cur_section = "Overview"
    buf: list[str] = []
    in_header = True

    for line in lines:
        stripped = line.strip()
        if in_header and stripped.startswith("# "):
            title = stripped[2:].strip()
            continue
        if in_header and ":" in stripped and not stripped.startswith("##"):
            key, val = stripped.split(":", 1)
            k = key.strip().lower()
            if k in ("doc_id", "regulation", "category", "effective_date"):
                meta[k] = val.strip()
                continue
        if stripped.startswith("## "):
            in_header = False
            text = "\n".join(buf).strip()
            if text:
                sections.append((cur_section, text))
            cur_section = stripped[3:].strip()
            buf = []
            continue
        if stripped or not in_header:
            in_header = False
            buf.append(line)

    tail = "\n".join(buf).strip()
    if tail:
        sections.append((cur_section, tail))
    meta["title"] = title
    return meta, sections


def chunk_corpus_dir(corpus_dir: Path) -> list[DocumentChunk]:
    """Convert all regulatory markdown files into contextualized section chunks."""
    chunks: list[DocumentChunk] = []
    for path in sorted(corpus_dir.glob("*.md")):
        meta, sections = parse_markdown_document(path)
        doc_id = meta["doc_id"]
        title = meta["title"]
        regulation = meta["regulation"]
        category = meta["category"]
        for idx, (section, body) in enumerate(sections, start=1):
            chunk_id = f"{doc_id}#c{idx}"
            prefix = f"[{doc_id} | {regulation} | {title} | {section}]"
            contextual_text = f"{prefix}\n{body}"
            chunks.append(
                DocumentChunk(
                    chunk_id=chunk_id,
                    doc_id=doc_id,
                    title=title,
                    regulation=regulation,
                    category=category,
                    section=section,
                    content=body,
                    contextual_text=contextual_text,
                )
            )
    return chunks
