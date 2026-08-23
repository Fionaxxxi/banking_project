from pathlib import Path

from feishu_sync import FeishuClient, blocks_to_markdown, load_config


class Response:
    def __init__(self, payload, status=200): self.payload = payload; self.status_code = status
    def raise_for_status(self):
        if self.status_code >= 400: raise RuntimeError(self.status_code)
    def json(self): return self.payload


class Session:
    def __init__(self): self.get_calls = []
    def post(self, url, **kwargs): return Response({"code": 0, "tenant_access_token": "token", "expire": 7200})
    def get(self, url, **kwargs):
        self.get_calls.append((url, kwargs.get("params", {})))
        parent = kwargs.get("params", {}).get("parent_node_token", "")
        if parent == "root":
            return Response({"code": 0, "data": {"items": [{"node_token": "child", "obj_token": "doc2", "obj_type": "docx"}], "has_more": False}})
        return Response({"code": 0, "data": {"items": [{"node_token": "root", "obj_token": "doc1", "obj_type": "docx", "has_child": True}], "has_more": False}})


def test_load_config_from_file(tmp_path: Path):
    path = tmp_path / ".feishu.env"
    path.write_text("FEISHU_APP_ID=cli_test\nFEISHU_APP_SECRET=secret\nFEISHU_TENANT_ID=tenant-a\n", encoding="utf-8")
    config = load_config(path)
    assert config["app_id"] == "cli_test"
    assert config["tenant_id"] == "tenant-a"
    assert config["base_url"] == "https://open.feishu.cn"


def test_walk_nodes_recurses_and_reuses_token():
    session = Session()
    client = FeishuClient({"app_id": "a", "app_secret": "s", "base_url": "https://open.feishu.cn"}, session=session)
    nodes = client.walk_nodes("space")
    assert [node["node_token"] for node in nodes] == ["root", "child"]
    assert client.token() == "token"


def test_blocks_render_headings_lists_and_table_cells():
    blocks = [
        {"block_type": 3, "heading1": {"elements": [{"text_run": {"content": "季度报告"}}]}},
        {"block_type": 12, "bullet": {"elements": [{"text_run": {"content": "收入增长"}}]}},
        {"block_type": 32, "table_cell": {"elements": [{"text_run": {"content": "100万元"}}]}},
    ]
    markdown = blocks_to_markdown(blocks)
    assert "# 季度报告" in markdown
    assert "- 收入增长" in markdown
    assert "| 100万元 |" in markdown
