"""Render the same ordered content to editable OOXML or a paginated PDF in memory."""
from functools import cache
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import reportlab
from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.opc.constants import RELATIONSHIP_TYPE as RT
from docx.shared import Cm, Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import LongTable, Paragraph, SimpleDocTemplate, TableStyle

from app.document_models import NAMES
from app.services.document_content import REVIEW
from app.services.chat_history import ChatInputError

NAVY = "17263C"
TEAL = "116D69"
MIME = {"docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document", "pdf":"application/pdf"}


def blocks(doc):
    yield "title", doc.title
    yield "subtitle", NAMES[doc.kind]
    yield "table", [("Document details", "Value"), ("Project", doc.content.project), ("Prepared by", doc.content.prepared_by),
                    ("Created (UTC)", doc.created_at.strftime("%Y-%m-%d %H:%M")), ("Repository scope", doc.content.scope)]
    yield "note", REVIEW
    if doc.content.snapshots:
        yield "table", [("Repository / branch", "Pinned analysis and commit"), *[
            (f"{s.repository} ({s.provider})\n{s.branch}", f"{s.snapshot_id}\n{s.commit_sha}") for s in doc.content.snapshots]]
    for i, sec in enumerate(doc.content.sections, 1):
        yield "heading", f"{i}. {sec.heading}"
        for value in sec.paragraphs:
            yield "body", value
        for value in sec.bullets:
            yield "bullet", value
        for s in sec.sources:
            yield "source", f"[{s.evidence_id}] {s.repository} / {s.file} (lines {s.start_line}–{s.end_line})"
            yield "body", s.excerpt
            yield "link", (f"Open source at {s.commit_sha[:12]}", s.url)
    yield "heading", f"{len(doc.content.sections)+1}. Review and limitations"
    for value in doc.content.limitations:
        yield "bullet", value


def word(doc):
    out = BytesIO()
    file = Document()
    page = file.sections[0]
    page.page_width, page.page_height = Cm(21), Cm(29.7)
    page.left_margin = page.right_margin = Cm(2.1)
    page.top_margin = page.bottom_margin = Cm(2.2)
    page.header_distance = page.footer_distance = Cm(1)
    file.core_properties.title = doc.title
    file.core_properties.author = doc.content.prepared_by
    file.core_properties.subject = NAMES[doc.kind]
    for name, size, color in [("Normal",10,NAVY),("Title",25,NAVY),("Heading 1",15,TEAL),("Subtitle",12,TEAL)]:
        style = file.styles[name]
        style.font.name, style.font.size, style.font.color.rgb = "Calibri", Pt(size), RGBColor.from_string(color)
        if name != "Normal":
            style.paragraph_format.keep_with_next = True
    page.header.paragraphs[0].text = "AFA Studio"
    footer = page.footer.paragraphs[0]
    footer.add_run("AFA Studio   ·   Page ")
    number = OxmlElement("w:fldSimple")
    number.set(qn("w:instr"), "PAGE")
    footer._p.append(number)
    for kind, value in blocks(doc):
        if kind == "table":
            table = file.add_table(rows=0, cols=2)
            table.style = "Light Shading Accent 1"
            table.autofit = False
            width = page.page_width - page.left_margin - page.right_margin
            sizes = [int(width * .38), int(width * .62)]
            for col, size in zip(table.columns, sizes, strict=True):
                col.width = size
            for index, pair in enumerate(value):
                row = table.add_row()
                properties = row._tr.get_or_add_trPr()
                properties.append(OxmlElement("w:cantSplit"))
                if not index:
                    properties.append(OxmlElement("w:tblHeader"))
                for cell, label, size in zip(row.cells, pair, sizes, strict=True):
                    cell.width = size
                    cell.text = label
        elif kind == "link":
            label, url = value
            p = file.add_paragraph()
            link = OxmlElement("w:hyperlink")
            link.set(qn("r:id"), file.part.relate_to(url, RT.HYPERLINK, is_external=True))
            run = p.add_run(label)
            run.underline = True
            run.font.color.rgb = RGBColor.from_string(TEAL)
            link.append(run._r)
            p._p.append(link)
        else:
            style = {"title":"Title", "heading":"Heading 1", "subtitle":"Subtitle", "bullet":"List Bullet"}.get(kind,"Normal")
            p = file.add_paragraph(value, style)
            if kind in ("note","source"):
                p.runs[0].bold = True
    file.save(out)
    return out.getvalue()


@cache
def fonts():
    directory = Path(reportlab.__file__).parent / "fonts"
    for name, filename in [("AFA-Regular","Vera.ttf"),("AFA-Bold","VeraBd.ttf")]:
        pdfmetrics.registerFont(TTFont(name, str(directory / filename)))
    return "AFA-Regular", "AFA-Bold"


def pdf(doc):
    out = BytesIO()
    regular, bold = fonts()
    file = SimpleDocTemplate(out, pagesize=A4, leftMargin=48, rightMargin=48, topMargin=57, bottomMargin=51,
                             title=doc.title, author=doc.content.prepared_by, subject=NAMES[doc.kind])
    normal = ParagraphStyle("Body",fontName=regular,fontSize=9.5,leading=14,spaceAfter=6,
                            textColor=colors.HexColor("#"+NAVY),splitLongWords=1,alignment=TA_LEFT)
    header = ParagraphStyle("Section",parent=normal,fontName=bold,fontSize=14,leading=18,spaceBefore=9,
                            keepWithNext=True,textColor=colors.HexColor("#"+TEAL))
    title = ParagraphStyle("Title",parent=header,fontSize=23,leading=28)
    emphasis = ParagraphStyle("Label",parent=normal,fontName=bold,spaceBefore=4)
    story = []
    def markup(value):
        return escape(value).replace("\n","<br/>")
    for kind, value in blocks(doc):
        if kind == "table":
            rows = [[Paragraph(markup(v), emphasis if not i else normal) for v in pair] for i,pair in enumerate(value)]
            table = LongTable(rows, colWidths=[file.width*.38,file.width*.62], repeatRows=1, spaceAfter=9,
                              style=TableStyle([("VALIGN",(0,0),(-1,-1),"TOP"),("BACKGROUND",(0,0),(-1,0),colors.HexColor("#DFEFED")),
                                                ("LINEBELOW",(0,0),(-1,-1),.35,colors.lightgrey)]))
            story.append(table)
        elif kind == "link":
            label,url = value
            story.append(Paragraph(f'<link href={quoteattr(url)} color="#116D69"><u>{escape(label)}</u></link>', normal))
        else:
            style = {"title":title, "heading":header, "source":emphasis, "note":emphasis, "subtitle":emphasis}.get(kind,normal)
            story.append(Paragraph(markup(("• " if kind=="bullet" else "") + value),style))
    def frame(canvas, layout):
        canvas.setFillColor(colors.HexColor("#"+TEAL))
        canvas.setFont(bold,10)
        canvas.drawString(48,A4[1]-32,"AFA Studio")
        canvas.setFont(regular,8)
        canvas.drawRightString(A4[0]-48,27,f"AFA Studio   ·   Page {layout.page}")
    file.build(story,onFirstPage=frame,onLaterPages=frame)
    return out.getvalue()


def render(doc, fmt):
    binary = word(doc) if fmt == "docx" else pdf(doc)
    if len(binary) > 6 * 1024 * 1024:
        raise ChatInputError("Choose a smaller document scope.")
    return binary
