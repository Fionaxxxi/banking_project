from __future__ import annotations
from pydantic import BaseModel, Field


class SkillManifest(BaseModel):
    name: str
    version: str = "1.0.0"
    description: str
    allowed_tools: list[str] = Field(default_factory=list)
    report_template: str = "markdown"
    coverage_policy: str = "task_evidence"
    default_budget: int = 6


class SkillRegistry:
    def __init__(self):
        self._skills = {
            "document_summary": SkillManifest(name="document_summary", description="按章节、表格和证据总结文档", allowed_tools=["search_documents", "get_document", "extract_table"]),
            "multi_entity_comparison": SkillManifest(name="multi_entity_comparison", description="对多个对象进行对称字段比较", allowed_tools=["search_documents", "compare_entities", "extract_table"], coverage_policy="symmetric_entities"),
            "technology_selection": SkillManifest(name="technology_selection", description="根据约束、证据和指标进行技术选型", allowed_tools=["search_documents", "calculate", "compare_entities"], coverage_policy="criteria_matrix"),
        }
    def get(self, name: str) -> SkillManifest | None: return self._skills.get(name)
    def list(self) -> list[SkillManifest]: return list(self._skills.values())
    def register(self, manifest: SkillManifest) -> None: self._skills[manifest.name] = manifest


_default_registry = SkillRegistry()
def get_skill_registry() -> SkillRegistry: return _default_registry
