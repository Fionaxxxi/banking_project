from agent.knowledge.runtime import catalog
with catalog().transaction() as c:
 c.execute("SELECT build_id,actor_id,kb_id,status FROM knowledge_wiki_builds ORDER BY created_at")
 print(c.fetchall())
