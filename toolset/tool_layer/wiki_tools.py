from .base_tool import BaseTool


class WikiTool(BaseTool):
    def __init__(self,name,model,search_tool):self._name=name;self.model=model;self.search_tool=search_tool
    @property
    def name(self):return self._name
    @property
    def description(self):return 'Scope-authorized Wiki navigation only. Wiki pages are NOT citation evidence. Always use wiki_search_evidence or search_documents to retrieve original passages before answering facts. Unavailable Wiki falls back to original search.'
    @property
    def parameters(self):return self.model.model_json_schema()
    def execute(self,**arguments):
        from agent.knowledge.wiki_online import execute
        return execute(self.name,self.model.model_validate(arguments),self.search_tool)


def build_wiki_tools(search_tool):
    from agent.knowledge.wiki_online import WikiQuery,WikiPageRequest,WikiEvidenceRequest
    return [WikiTool(n,m,search_tool) for n,m in [('wiki_search',WikiQuery),('wiki_read_page',WikiPageRequest),('wiki_read_sources',WikiPageRequest),('wiki_search_evidence',WikiEvidenceRequest)]]
