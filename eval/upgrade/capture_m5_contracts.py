import json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
for f in ('agent','data-pipeline','data-persistence','toolset'):sys.path.insert(0,str(ROOT/f))
from agent.knowledge.models import SourceSelection,SourceRef
from agent.knowledge.memory_v5 import MemoryProposal,MemoryDecision
from agent.knowledge.wiki_online import WikiQuery,WikiPageRequest,WikiEvidenceRequest
from agent.research.resources import ResourceBudget
from agent.research.schemas import ResearchRequest,ResearchApprovalDecision
models=[SourceSelection,SourceRef,MemoryProposal,MemoryDecision,WikiQuery,WikiPageRequest,WikiEvidenceRequest,ResourceBudget,ResearchRequest,ResearchApprovalDecision]
(ROOT/'datasets/m5_acceptance/final-schemas.json').write_text(json.dumps({m.__name__:m.model_json_schema() for m in models},indent=2),encoding='utf-8')
print(json.dumps({'models':len(models)}))
