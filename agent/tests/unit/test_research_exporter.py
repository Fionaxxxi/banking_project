from agent.research.exporter import export_report
from agent.research.schemas import ResearchJob, ResearchPlan, ResearchRequest, ResearchStatus


def _job():
    return ResearchJob(
        research_id="research-test",
        request=ResearchRequest(query="test", require_approval=False),
        plan=ResearchPlan(research_id="research-test", objective="test"),
        status=ResearchStatus.COMPLETED,
        report="# 标题\n\n## 结论\n\n- 证据一",
        evidence_ids=["e1"],
    )


def test_markdown_and_json_exports():
    markdown = export_report(_job(), "markdown")
    assert markdown.extension == "md" and "结论" in markdown.content.decode()
    payload = export_report(_job(), "json")
    assert payload.extension == "json" and '"e1"' in payload.content.decode()


def test_docx_and_pdf_exports_have_real_file_signatures():
    assert export_report(_job(), "docx").content.startswith(b"PK")
    assert export_report(_job(), "pdf").content.startswith(b"%PDF")
