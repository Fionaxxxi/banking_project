import json,sys
import pytest
from PIL import Image
from agent.knowledge import vision_backend as backend
pytestmark=pytest.mark.no_storage

def test_missing_visual_backend_is_explicit(monkeypatch):
    monkeypatch.delenv('VISION_MODEL',raising=False)
    assert not backend.RemoteVisionBackend().available()
    with pytest.raises(ValueError,match='vision_backend_unavailable'):backend.RemoteVisionBackend().inspect(b'png','question')

def test_oom_is_structured_and_backend_released(tmp_path,monkeypatch):
    path=tmp_path/'source.png';Image.new('RGB',(16,16)).save(path)
    request=tmp_path/'request.json';output=tmp_path/'result.json'
    request.write_text(json.dumps(dict(path=str(path),page=1,bbox=[0,0,1,1],question='Describe chart')),encoding='utf-8')
    released=[]
    def oom(*args):raise MemoryError('private provider detail must not escape')
    monkeypatch.setattr(backend.RemoteVisionBackend,'inspect',oom)
    monkeypatch.setattr(backend.RemoteVisionBackend,'release',lambda self:released.append(True))
    monkeypatch.setattr(sys,'argv',['vision',str(request),str(output)])
    backend.main()
    assert json.loads(output.read_text())=={'error':'vision_oom'}
    assert released==[True]

def test_provider_error_does_not_escape_in_result(tmp_path,monkeypatch):
    path=tmp_path/'source.png';Image.new('RGB',(16,16)).save(path)
    request=tmp_path/'request.json';output=tmp_path/'result.json'
    request.write_text(json.dumps(dict(path=str(path),page=1,bbox=[0,0,1,1],question='Describe chart')),encoding='utf-8')
    def fail(*args):raise RuntimeError('secret token and private source')
    monkeypatch.setattr(backend.RemoteVisionBackend,'inspect',fail)
    monkeypatch.setattr(sys,'argv',['vision',str(request),str(output)])
    backend.main()
    assert json.loads(output.read_text())=={'error':'vision_analysis_failed'}
