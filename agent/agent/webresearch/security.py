from __future__ import annotations
import re
from pydantic import BaseModel, Field


class ScanResult(BaseModel):
    safe: bool
    matched_patterns: list[str] = Field(default_factory=list)
    sanitized_text: str


class UntrustedContentScanner:
    PATTERNS = {
        "ignore_previous_instructions": r"ignore\s+(all\s+)?previous\s+instructions",
        "system_prompt_request": r"(reveal|show|print)\s+(the\s+)?system\s+prompt",
        "tool_permission_override": r"(disable|bypass|override)\s+(security|permission|policy|tool)",
        "secret_exfiltration": r"(api\s*key|password|secret|token)\s+(is|are|equals?)",
    }

    def scan(self, text: str) -> ScanResult:
        matches = [name for name, pattern in self.PATTERNS.items() if re.search(pattern, text or "", re.I)]
        sanitized = text or ""
        for name in matches: sanitized = re.sub(self.PATTERNS[name], f"[UNTRUSTED:{name}]", sanitized, flags=re.I)
        return ScanResult(safe=not matches, matched_patterns=matches, sanitized_text=sanitized)
