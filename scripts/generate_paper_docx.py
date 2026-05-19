from __future__ import annotations

from pathlib import Path

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Pt


WORKSPACE_ROOT = Path(__file__).resolve().parents[1]
SOURCE_PATH = WORKSPACE_ROOT / "exports" / "langgraph_memory_tamperproof_paper.md"
OUTPUT_PATH = WORKSPACE_ROOT / "exports" / "基于LangGraph的多Agent系统记忆防篡改机制设计与实现_论文初稿.docx"


def set_font(run, east_asia: str, ascii_name: str, size: int, bold: bool = False) -> None:
    run.font.name = ascii_name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), east_asia)
    run.font.size = Pt(size)
    run.bold = bold


def configure_styles(document: Document) -> None:
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")
    normal.font.size = Pt(12)

    for style_name, size in [("Heading 1", 16), ("Heading 2", 14), ("Heading 3", 12)]:
        style = document.styles[style_name]
        style.font.name = "Times New Roman"
        style._element.rPr.rFonts.set(qn("w:eastAsia"), "黑体")
        style.font.size = Pt(size)
        style.font.bold = True


def add_title_page(document: Document, title: str, meta_lines: list[str]) -> None:
    paragraph = document.add_paragraph()
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run = paragraph.add_run(title)
    set_font(run, "黑体", "Times New Roman", 18, bold=True)

    document.add_paragraph()
    for line in meta_lines:
        paragraph = document.add_paragraph()
        paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
        run = paragraph.add_run(line)
        set_font(run, "宋体", "Times New Roman", 12)

    document.add_page_break()


def add_paragraph(document: Document, text: str) -> None:
    paragraph = document.add_paragraph()
    paragraph.paragraph_format.first_line_indent = Pt(24)
    run = paragraph.add_run(text)
    set_font(run, "宋体", "Times New Roman", 12)


def add_bullet(document: Document, text: str) -> None:
    paragraph = document.add_paragraph(style="List Bullet")
    run = paragraph.add_run(text)
    set_font(run, "宋体", "Times New Roman", 12)


def render_markdown(document: Document, lines: list[str]) -> None:
    title = ""
    meta_lines: list[str] = []
    index = 0

    while index < len(lines):
        line = lines[index].strip()
        if line.startswith("# "):
            title = line[2:].strip()
            index += 1
            while index < len(lines):
                current = lines[index].strip()
                if not current:
                    index += 1
                    continue
                if current.startswith("## "):
                    break
                meta_lines.append(current)
                index += 1
            break
        index += 1

    add_title_page(document, title, meta_lines)

    while index < len(lines):
        raw = lines[index].rstrip()
        stripped = raw.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("### "):
            document.add_heading(stripped[4:].strip(), level=3)
        elif stripped.startswith("## "):
            document.add_heading(stripped[3:].strip(), level=2)
        elif stripped.startswith("# "):
            document.add_heading(stripped[2:].strip(), level=1)
        elif stripped.startswith("- "):
            add_bullet(document, stripped[2:].strip())
        else:
            add_paragraph(document, stripped)
        index += 1


def main() -> None:
    if not SOURCE_PATH.exists():
        raise FileNotFoundError(f"未找到论文源稿: {SOURCE_PATH}")

    document = Document()
    configure_styles(document)
    lines = SOURCE_PATH.read_text(encoding="utf-8").splitlines()
    render_markdown(document, lines)
    document.save(OUTPUT_PATH)
    print(f"DOCX generated: {OUTPUT_PATH}")


if __name__ == "__main__":
    main()