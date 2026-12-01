"""
DevPilot AI — Final Submission Deliverables Exporter
Generates:
1. submission/research_paper/DEV_PILOT_RESEARCH_PAPER.pdf
2. submission/viva/FINAL_NUMBERS_SHEET.pdf
3. submission/viva/VIVA_MASTER.pdf
4. submission/presentation/DEV_PILOT_PRESENTATION.pptx
"""

import os
import re
import sys
import subprocess
import markdown
import pptx
from pptx import Presentation
from pptx.util import Inches, Pt
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.enum.shapes import MSO_SHAPE

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.abspath(os.path.join(BASE_DIR, ".."))
CHROME_PATH = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
if not os.path.isfile(CHROME_PATH):
    CHROME_PATH = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"

def get_html_template(title: str, body_html: str, doc_type: str = "paper") -> str:
    """Generates styled HTML with print-ready CSS for academic documents."""
    font_family = "'Times New Roman', Times, Georgia, serif" if doc_type == "paper" else "-apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>{title}</title>
<style>
@page {{
    size: A4;
    margin: 20mm 18mm 20mm 18mm;
    @bottom-center {{
        content: counter(page);
        font-size: 9pt;
        color: #64748b;
    }}
}}
body {{
    font-family: {font_family};
    font-size: 10.5pt;
    line-height: 1.55;
    color: #1e293b;
    margin: 0;
    padding: 0;
}}
h1 {{
    font-size: 20pt;
    font-weight: bold;
    color: #0f172a;
    border-bottom: 2px solid #0f172a;
    padding-bottom: 6px;
    margin-top: 0;
    margin-bottom: 12px;
    page-break-after: avoid;
}}
h2 {{
    font-size: 14pt;
    font-weight: bold;
    color: #1e293b;
    border-bottom: 1px solid #cbd5e1;
    padding-bottom: 4px;
    margin-top: 18px;
    margin-bottom: 8px;
    page-break-after: avoid;
}}
h3 {{
    font-size: 11.5pt;
    font-weight: bold;
    color: #334155;
    margin-top: 14px;
    margin-bottom: 6px;
    page-break-after: avoid;
}}
p {{
    margin-top: 0;
    margin-bottom: 8px;
    text-align: justify;
}}
table {{
    width: 100%;
    border-collapse: collapse;
    margin-top: 10px;
    margin-bottom: 14px;
    font-size: 9pt;
    page-break-inside: avoid;
}}
th, td {{
    border: 1px solid #cbd5e1;
    padding: 5px 8px;
    text-align: left;
    vertical-align: top;
}}
th {{
    background-color: #f1f5f9;
    font-weight: bold;
    color: #0f172a;
}}
tr:nth-child(even) td {{
    background-color: #f8fafc;
}}
code {{
    font-family: 'Consolas', 'Courier New', monospace;
    font-size: 9pt;
    background-color: #f1f5f9;
    padding: 1px 4px;
    border-radius: 3px;
    border: 1px solid #e2e8f0;
}}
pre {{
    background-color: #f8fafc;
    border: 1px solid #cbd5e1;
    border-left: 3px solid #3b82f6;
    padding: 8px 12px;
    border-radius: 4px;
    overflow-x: auto;
    font-size: 8.5pt;
    line-height: 1.4;
    page-break-inside: avoid;
    margin-top: 6px;
    margin-bottom: 10px;
}}
pre code {{
    background: none;
    border: none;
    padding: 0;
}}
blockquote {{
    border-left: 3px solid #3b82f6;
    background-color: #f8fafc;
    margin: 8px 0;
    padding: 6px 12px;
    color: #334155;
    font-style: italic;
}}
ul, ol {{
    margin-top: 4px;
    margin-bottom: 8px;
    padding-left: 20px;
}}
li {{
    margin-bottom: 4px;
}}
hr {{
    border: 0;
    height: 1px;
    background: #e2e8f0;
    margin: 16px 0;
}}
.header-badge {{
    display: inline-block;
    padding: 2px 6px;
    font-size: 8pt;
    font-weight: bold;
    border-radius: 3px;
    background-color: #e0f2fe;
    color: #0369a1;
    margin-bottom: 10px;
}}
</style>
</head>
<body>
{body_html}
</body>
</html>
"""

def md_to_pdf(src_md: str, dest_pdf: str, doc_type: str = "paper") -> bool:
    """Converts a Markdown file to high-quality PDF using Python-Markdown and headless Chrome."""
    print(f"[PDF] Converting {src_md} -> {dest_pdf}...")
    with open(src_md, "r", encoding="utf-8") as f:
        md_text = f.read()

    # Pre-process LaTeX equations to clean HTML representation if needed
    processed_md = re.sub(r"\$\$(.*?)\$\$", r"\n```text\n\1\n```\n", md_text, flags=re.DOTALL)

    md_conv = markdown.Markdown(extensions=["tables", "fenced_code", "toc"])
    body_html = md_conv.convert(processed_md)
    title = os.path.basename(src_md).replace(".md", "").replace("_", " ").title()
    full_html = get_html_template(title, body_html, doc_type)

    temp_html = dest_pdf.replace(".pdf", "_temp.html")
    with open(temp_html, "w", encoding="utf-8") as f:
        f.write(full_html)

    abs_html = os.path.abspath(temp_html)
    abs_pdf = os.path.abspath(dest_pdf)

    cmd = [
        CHROME_PATH,
        "--headless=new",
        "--no-sandbox",
        "--disable-gpu",
        "--run-all-compositor-stages-before-draw",
        "--no-pdf-header-footer",
        f"--print-to-pdf={abs_pdf}",
        abs_html
    ]

    res = subprocess.run(cmd, capture_output=True, text=True)
    if os.path.isfile(temp_html):
        os.remove(temp_html)

    if res.returncode == 0 and os.path.isfile(abs_pdf):
        size_kb = round(os.path.getsize(abs_pdf) / 1024, 1)
        print(f"[PDF] SUCCESS: Generated {abs_pdf} ({size_kb} KB)")
        return True
    else:
        print(f"[PDF] ERROR: Failed with code {res.returncode}: {res.stderr}")
        return False


def md_to_pptx(src_md: str, dest_pptx: str) -> bool:
    """Converts the presentation markdown file into a polished 16:9 widescreen PowerPoint presentation."""
    print(f"[PPTX] Converting {src_md} -> {dest_pptx}...")
    with open(src_md, "r", encoding="utf-8") as f:
        text = f.read()

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank_layout = prs.slide_layouts[6]

    # Color Palette
    BG_DARK = RGBColor(15, 23, 42)      # #0f172a
    TEXT_MAIN = RGBColor(30, 41, 59)     # #1e293b
    TEXT_MUTED = RGBColor(71, 85, 105)   # #475569
    ACCENT_BLUE = RGBColor(37, 99, 235)  # #2563eb
    HEADER_BG = RGBColor(241, 245, 249)  # #f1f5f9
    BORDER_COLOR = RGBColor(203, 213, 225) # #cbd5e1

    raw_slides = text.split("## Slide ")
    # raw_slides[0] contains the pre-slide document frontmatter; slides 1..15 are raw_slides[1:]
    slide_chunks = [s.strip() for s in raw_slides[1:] if s.strip()]

    for idx, chunk in enumerate(slide_chunks, 1):
        slide = prs.slides.add_slide(blank_layout)
        lines = chunk.splitlines()
        header_line = lines[0].strip() if lines else f"Slide {idx}"

        # Determine slide title
        match = re.search(r"^\d+:\s*(.*)", header_line)
        slide_title = match.group(1).strip() if match else header_line

        is_title_slide = (idx == 1)

        if is_title_slide:
            # Title Slide Layout
            top_bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.4))
            top_bar.fill.solid()
            top_bar.fill.fore_color.rgb = ACCENT_BLUE
            top_bar.line.color.rgb = ACCENT_BLUE

            # Title Box
            title_box = slide.shapes.add_textbox(Inches(1.2), Inches(1.5), Inches(10.9), Inches(2.2))
            tf = title_box.text_frame
            tf.word_wrap = True
            p = tf.paragraphs[0]
            p.text = "Adaptive Adversarial Evaluation of Repository-Level Code Language Models"
            p.font.size = Pt(32)
            p.font.bold = True
            p.font.color.rgb = BG_DARK

            p2 = tf.add_paragraph()
            p2.text = "Exposing Operational Boundaries Beyond Static Benchmarks"
            p2.font.size = Pt(20)
            p2.font.color.rgb = ACCENT_BLUE
            p2.space_before = Pt(12)

            # Metadata box
            meta_box = slide.shapes.add_textbox(Inches(1.2), Inches(4.0), Inches(10.9), Inches(2.5))
            mtf = meta_box.text_frame
            mtf.word_wrap = True

            p_auth = mtf.paragraphs[0]
            p_auth.text = "DevPilot AI Research Team • Academic Defense & Submission Deck"
            p_auth.font.size = Pt(14)
            p_auth.font.bold = True
            p_auth.font.color.rgb = TEXT_MUTED

            content_lines = [l for l in lines[1:] if l.strip().startswith("- ")]
            for cl in content_lines:
                p_c = mtf.add_paragraph()
                p_c.text = cl.replace("- ", "• ").strip()
                p_c.font.size = Pt(13)
                p_c.font.color.rgb = TEXT_MAIN
                p_c.space_before = Pt(6)

        else:
            # Content Slide Layout
            # Top Banner
            banner = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(1.1))
            banner.fill.solid()
            banner.fill.fore_color.rgb = HEADER_BG
            banner.line.color.rgb = BORDER_COLOR

            # Title
            tbox = slide.shapes.add_textbox(Inches(0.8), Inches(0.15), Inches(11.5), Inches(0.8))
            ttf = tbox.text_frame
            ttf.word_wrap = True
            tp = ttf.paragraphs[0]
            tp.text = f"{idx}. {slide_title}"
            tp.font.size = Pt(22)
            tp.font.bold = True
            tp.font.color.rgb = BG_DARK

            # Slide Footer
            footer_box = slide.shapes.add_textbox(Inches(0.8), Inches(6.9), Inches(11.7), Inches(0.4))
            ftf = footer_box.text_frame
            fp = ftf.paragraphs[0]
            fp.text = f"DevPilot AI — Academic Submission Presentation  |  Slide {idx} of {len(slide_chunks)}"
            fp.font.size = Pt(10)
            fp.font.color.rgb = TEXT_MUTED

            # Check if slide contains a markdown table
            table_lines = [l for l in lines if "|" in l]
            code_blocks = re.findall(r"```(?:text)?\n(.*?)\n```", chunk, flags=re.DOTALL)

            body_top = Inches(1.3)
            body_left = Inches(0.8)
            body_width = Inches(11.7)
            body_height = Inches(5.4)

            if len(table_lines) >= 3 and not code_blocks:
                # Render Table
                header_row = [c.strip() for c in table_lines[0].split("|") if c.strip()]
                data_rows = []
                for tl in table_lines[2:]:
                    cols = [c.strip() for c in tl.split("|") if c.strip()]
                    if cols:
                        data_rows.append(cols)

                if data_rows and header_row:
                    num_rows = len(data_rows) + 1
                    num_cols = len(header_row)
                    table_shape = slide.shapes.add_table(num_rows, num_cols, body_left, body_top, body_width, Inches(0.4 * num_rows))
                    table = table_shape.table

                    # Header
                    for col_idx, h_text in enumerate(header_row):
                        cell = table.cell(0, col_idx)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = RGBColor(226, 232, 240)
                        cp = cell.text_frame.paragraphs[0]
                        cp.text = re.sub(r"[*`]", "", h_text)
                        cp.font.size = Pt(11)
                        cp.font.bold = True
                        cp.font.color.rgb = BG_DARK

                    # Data Rows
                    for row_idx, r_data in enumerate(data_rows):
                        for col_idx in range(min(num_cols, len(r_data))):
                            cell = table.cell(row_idx + 1, col_idx)
                            if row_idx % 2 == 1:
                                cell.fill.solid()
                                cell.fill.fore_color.rgb = RGBColor(248, 250, 252)
                            cp = cell.text_frame.paragraphs[0]
                            cp.text = re.sub(r"[*`]", "", r_data[col_idx])
                            cp.font.size = Pt(10.5)
                            cp.font.color.rgb = TEXT_MAIN

                    # Add trailing bullet notes if any
                    non_table_bullets = [l for l in lines[1:] if l.strip().startswith("- ") and "|" not in l]
                    if non_table_bullets:
                        bullet_top = body_top + Inches(0.4 * num_rows) + Inches(0.2)
                        bbox = slide.shapes.add_textbox(body_left, bullet_top, body_width, Inches(1.5))
                        btf = bbox.text_frame
                        btf.word_wrap = True
                        for b_idx, b_text in enumerate(non_table_bullets[:3]):
                            bp = btf.paragraphs[0] if b_idx == 0 else btf.add_paragraph()
                            clean_b = re.sub(r"[*`]", "", b_text.replace("- ", "• "))
                            bp.text = clean_b
                            bp.font.size = Pt(11.5)
                            bp.font.color.rgb = TEXT_MAIN
                            bp.space_before = Pt(4)

            elif code_blocks:
                # Render Code Block + Bullets
                code_text = code_blocks[0].strip()
                cbox = slide.shapes.add_textbox(body_left, body_top, body_width, Inches(2.6))
                cbox.fill.solid()
                cbox.fill.fore_color.rgb = RGBColor(248, 250, 252)
                cbox.line.color.rgb = BORDER_COLOR
                ctf = cbox.text_frame
                ctf.word_wrap = True
                cp = ctf.paragraphs[0]
                cp.text = code_text
                cp.font.size = Pt(9.5)
                cp.font.name = "Consolas"
                cp.font.color.rgb = BG_DARK

                # Add bullet explanations below
                bullets = [l for l in lines[1:] if l.strip().startswith("- ") or l.strip().startswith("### ")]
                if bullets:
                    bbox = slide.shapes.add_textbox(body_left, body_top + Inches(2.8), body_width, Inches(2.4))
                    btf = bbox.text_frame
                    btf.word_wrap = True
                    for b_idx, b_text in enumerate(bullets[:4]):
                        bp = btf.paragraphs[0] if b_idx == 0 else btf.add_paragraph()
                        clean_b = re.sub(r"[*`#]", "", b_text.replace("- ", "• ")).strip()
                        bp.text = clean_b
                        bp.font.size = Pt(12)
                        bp.font.color.rgb = TEXT_MAIN
                        bp.space_before = Pt(6)

            else:
                # Standard Bullet / Text Slide
                cbox = slide.shapes.add_textbox(body_left, body_top, body_width, body_height)
                ctf = cbox.text_frame
                ctf.word_wrap = True
                
                content_paras = []
                for l in lines[1:]:
                    l_s = l.strip()
                    if l_s and not l_s.startswith("---") and not l_s.startswith("## Slide"):
                        content_paras.append(l_s)

                for p_idx, para in enumerate(content_paras[:8]):
                    p = ctf.paragraphs[0] if p_idx == 0 else ctf.add_paragraph()
                    if para.startswith("### "):
                        p.text = para.replace("### ", "").strip()
                        p.font.size = Pt(14)
                        p.font.bold = True
                        p.font.color.rgb = ACCENT_BLUE
                        p.space_before = Pt(8)
                    elif para.startswith("- "):
                        clean_text = re.sub(r"[*`]", "", para.replace("- ", "• "))
                        p.text = clean_text
                        p.font.size = Pt(12.5)
                        p.font.color.rgb = TEXT_MAIN
                        p.space_before = Pt(6)
                    else:
                        clean_text = re.sub(r"[*`]", "", para)
                        p.text = clean_text
                        p.font.size = Pt(12)
                        p.font.color.rgb = TEXT_MUTED
                        p.space_before = Pt(6)

    abs_dest = os.path.abspath(dest_pptx)
    prs.save(abs_dest)
    size_kb = round(os.path.getsize(abs_dest) / 1024, 1)
    print(f"[PPTX] SUCCESS: Generated {abs_dest} ({size_kb} KB, {len(slide_chunks)} slides)")
    return True


def main():
    print("=== DEVPILOT AI DELIVERABLES EXPORTER ===")
    
    tasks = [
        # 1. Research Paper PDF
        ("pdf", os.path.join(PROJECT_ROOT, "submission", "research_paper", "DEV_PILOT_RESEARCH_PAPER.md"),
                os.path.join(PROJECT_ROOT, "submission", "research_paper", "DEV_PILOT_RESEARCH_PAPER.pdf"), "paper"),
        # 2. Numbers Sheet PDF
        ("pdf", os.path.join(PROJECT_ROOT, "submission", "viva", "FINAL_NUMBERS_SHEET.md"),
                os.path.join(PROJECT_ROOT, "submission", "viva", "FINAL_NUMBERS_SHEET.pdf"), "sheet"),
        # 3. Viva Master PDF
        ("pdf", os.path.join(PROJECT_ROOT, "submission", "viva", "VIVA_MASTER.md"),
                os.path.join(PROJECT_ROOT, "submission", "viva", "VIVA_MASTER.pdf"), "viva"),
        # 4. Presentation PPTX
        ("pptx", os.path.join(PROJECT_ROOT, "submission", "presentation", "DEV_PILOT_PRESENTATION.md"),
                 os.path.join(PROJECT_ROOT, "submission", "presentation", "DEV_PILOT_PRESENTATION.pptx"), None)
    ]

    successes = 0
    for task_type, src, dest, doc_type in tasks:
        if task_type == "pdf":
            ok = md_to_pdf(src, dest, doc_type)
        elif task_type == "pptx":
            ok = md_to_pptx(src, dest)
        if ok:
            successes += 1

    print(f"\nCompleted: {successes}/{len(tasks)} deliverables generated successfully.")
    return 0 if successes == len(tasks) else 1

if __name__ == "__main__":
    sys.exit(main())

