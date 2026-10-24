from agent.schemas.intent_policy import IntentPolicy
from agent.schemas.query_plan import QueryIntent, QueryPlan


class IntentPolicyRouter:
    """Map QueryIntent to an allowlisted, immutable execution policy."""

    _POLICIES = {
        QueryIntent.KNOWLEDGE_QA: IntentPolicy(
            candidate_tools=("search_documents", "get_document", "search_tables", "calculate", "recall_memory"),
            max_tool_calls=4,
        ),
        QueryIntent.DOCUMENT_SEARCH: IntentPolicy(
            candidate_tools=("search_documents", "get_document"),
            retrieval_strategy="bm25",
            evidence_policy="document_identity",
            assembly_strategy="document_order",
            answer_style="document_list",
            top_k=10,
            max_tool_calls=3,
        ),
        QueryIntent.SUMMARIZATION: IntentPolicy(
            candidate_tools=("search_documents", "get_document", "search_tables", "generate_report"),
            retrieval_strategy="hybrid",
            evidence_policy="topic_coverage",
            assembly_strategy="document_order",
            answer_style="structured_summary",
            top_k=10,
            max_tool_calls=4,
        ),
        QueryIntent.COMPARISON: IntentPolicy(
            candidate_tools=("search_documents", "get_document", "search_tables", "calculate", "compare_evidence"),
            retrieval_strategy="hybrid",
            evidence_policy="bilateral_coverage",
            assembly_strategy="group_by_target",
            answer_style="comparison_table",
            top_k=5,
            max_tool_calls=5,
        ),
        QueryIntent.CASUAL_CHAT: IntentPolicy(
            retrieval_strategy="none",
            evidence_policy="none",
            assembly_strategy="none",
            answer_style="direct_chat",
            top_k=0,
            max_iterations=1,
            max_tool_calls=0,
            max_retrieval_attempts=0,
            requires_citations=False,
        ),
        QueryIntent.SYSTEM_HELP: IntentPolicy(
            retrieval_strategy="none",
            evidence_policy="none",
            assembly_strategy="none",
            answer_style="capability_help",
            top_k=0,
            max_iterations=1,
            max_tool_calls=0,
            max_retrieval_attempts=0,
            requires_citations=False,
        ),
        QueryIntent.UNSUPPORTED: IntentPolicy(
            retrieval_strategy="none",
            evidence_policy="none",
            assembly_strategy="none",
            answer_style="unsupported",
            top_k=0,
            max_iterations=0,
            max_tool_calls=0,
            max_retrieval_attempts=0,
            requires_citations=False,
        ),
    }
    def route(self, query_plan: QueryPlan) -> IntentPolicy:
        """Return the fixed policy for the plan's validated intent."""
        policy=self._POLICIES[query_plan.intent]
        import os,re
        if policy.max_tool_calls and any(os.getenv(k,'false')=='true' for k in ('KNOWLEDGE_WIKI_ENTERPRISE_ONLINE','KNOWLEDGE_WIKI_PERSONAL_ONLINE')) and re.search(r'\b(?:overview|across documents|alias|synonym|wiki)\b|跨文档|别名|概览',query_plan.original_query,re.I):
            policy=policy.model_copy(update={'candidate_tools':(*policy.candidate_tools,'wiki_search','wiki_read_page','wiki_read_sources','wiki_search_evidence')})
        if os.getenv('KNOWLEDGE_MULTIMODAL_ENABLED','false').lower()!='true' or not policy.max_tool_calls:return policy
        query=query_plan.original_query
        additional=[]
        if re.search(r'\b(?:accepted|reviewed|table)\s+cells?\b|单元格',query,re.I):additional+=['query_table_cells','calculate_from_evidence']
        if re.search(r'\b(?:analy[sz]e|inspect|interpret|describe)\b.{0,60}\b(?:image|chart|visual|region)\b|(?:分析|解读).{0,20}(?:图表|图片|区域)',query,re.I):additional+=['inspect_document_region']
        return policy.model_copy(update={'candidate_tools':tuple(dict.fromkeys((*policy.candidate_tools,*additional)))}) if additional else policy
