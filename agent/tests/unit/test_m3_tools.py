import pytest
from toolset.tool_layer.registry import ToolRegistry
from toolset.tool_layer.multimodal_tools import build_multimodal_tools
from agent.knowledge.runtime import current_manifest
pytestmark=pytest.mark.no_storage

def test_duplicate_name_cannot_replace_authorized_tool():
    tools=build_multimodal_tools();registry=ToolRegistry(tools=tools)
    with pytest.raises(ValueError,match='duplicate_tool_name'):registry.register_tool(tools[0])
    assert registry.get_tool(tools[0].name) is tools[0]

def test_tools_require_server_manifest():
    from fastapi import HTTPException
    token=current_manifest.set(None)
    try:
        for tool in build_multimodal_tools():
            with pytest.raises(HTTPException) as error:tool.execute()
            assert error.value.detail=='authorized_manifest_required'
    finally:current_manifest.reset(token)
