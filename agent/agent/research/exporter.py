from __future__ import annotations

import io
import json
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
        document = Document()
        document.add_heading(title, level=0)
        for line in job.report.splitlines():
            stripped = line.strip()
            if stripped.startswith("### "):
                document.add_heading(stripped[4:], level=3)
            elif stripped.startswith("## "):
                document.add_heading(stripped[3:], level=2)
            elif stripped.startswith("# "):
                document.add_heading(stripped[2:], level=1)
            elif stripped.startswith("- "):
                document.add_paragraph(stripped[2:], style="List Bullet")
            elif stripped:
                document.add_paragraph(stripped)
        output = io.BytesIO()
        document.save(output)
        return ExportedReport(output.getvalue(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "docx")
    if fmt == "pdf":
        import fitz
        pdf = fitz.open()
        page = pdf.new_page()
        y = 54.0
        for raw in ([title, ""] + job.report.splitlines()):
            line = raw.replace("#", "").strip()
            if y > 790:
                page = pdf.new_page(); y = 54.0
            page.insert_text((54, y), line or " ", fontsize=10, fontname="china-s")
            y += 16
        content = pdf.tobytes()
        pdf.close()
        return ExportedReport(content, "application/pdf", "pdf")
    raise ValueError("unsupported report format")
