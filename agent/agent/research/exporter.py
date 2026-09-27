from __future__ import annotations

import io
import json
import textwrap
from dataclasses import dataclass

from .schemas import ResearchJob, ResearchStatus


@dataclass(frozen=True)
class ExportedReport:
    content: bytes
    media_type: str
    extension: str


def export_report(job: ResearchJob, output_format: str) -> ExportedReport:
    if job.status != ResearchStatus.COMPLETED or (job.request.require_report_approval and job.approved_report_version != job.report_version):
        raise ValueError("research report is not complete")
    fmt = output_format.strip().lower()
    title = job.plan.report_spec.title if job.plan else "研究报告"
    if fmt in {"md", "markdown"}:
        return ExportedReport(job.report.encode("utf-8"), "text/markdown; charset=utf-8", "md")
    if fmt == "json":
        payload = {
            "research_id": job.research_id,
            "title": title,
            "objective": job.plan.objective if job.plan else job.request.query,
            "report": job.report,
            "evidence_ids": job.evidence_ids,
            "generated_at": job.updated_at.isoformat(),
        }
        return ExportedReport(json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8"), "application/json", "json")
    if fmt == "docx":
        from docx import Document
        from docx.shared import Pt
        document = Document()
        document.core_properties.title = title
        document.core_properties.subject = job.plan.objective if job.plan else job.request.query
        document.add_heading(title, level=0)
        for index, line in enumerate(job.report.splitlines()):
            stripped = line.strip()
            if index == 0 and stripped.startswith("# "):
                continue
            if stripped.startswith("### "):
                document.add_heading(stripped[4:], level=3)
            elif stripped.startswith("## "):
                document.add_heading(stripped[3:], level=2)
            elif stripped.startswith("# "):
                document.add_heading(stripped[2:], level=1)
            elif stripped.startswith("- "):
                document.add_paragraph(stripped[2:], style="List Bullet")
            elif stripped.startswith("> "):
                paragraph = document.add_paragraph(stripped[2:])
                paragraph.style = document.styles["Quote"]
            elif stripped.startswith("|"):
                document.add_paragraph(stripped.strip("| "))
            elif stripped:
                document.add_paragraph(stripped)
        document.styles["Normal"].font.size = Pt(10.5)
        output = io.BytesIO()
        document.save(output)
        return ExportedReport(output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx")
    if fmt == "pdf":
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        y = 54.0
        pdf.set_metadata({"title": title, "subject": job.plan.objective if job.plan else job.request.query})
        for index, raw in enumerate(job.report.splitlines()):
            if index == 0 and raw.startswith("# "):
                raw = title
            clean = raw.lstrip("#>- ").replace("**", "").strip()
            heading = raw.startswith("#")
            font_size = 15 if raw.startswith("# ") else 12 if raw.startswith("## ") else 10
            line_height = 22 if heading else 16
            wrapped = textwrap.wrap(clean, width=48 if font_size >= 12 else 72, break_long_words=True) or [""]
            for line in wrapped:
                if y > 790:
                    page = pdf.new_page(); y = 54.0
                page.insert_text((54, y), line or " ", fontsize=font_size, fontname="china-s")
                y += line_height
            if heading:
                y += 4
        content = pdf.tobytes()
        pdf.close()
        return ExportedReport(content, "application/pdf", "pdf")
    raise ValueError("unsupported report format")
