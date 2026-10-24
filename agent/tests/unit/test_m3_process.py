import sys,time
import pytest
from agent.knowledge.vision_process import execute

@pytest.mark.parametrize('mode',['timeout','cancel','revoke'])
def test_process_is_dead_on_return(tmp_path,mode):
    sentinel=tmp_path/'leaked.txt'
    code='import time,pathlib; time.sleep(1); pathlib.Path('+repr(str(sentinel))+').write_text("leak")'
    def guard():
        if mode!='timeout':raise ValueError(mode)
    with pytest.raises(ValueError,match='vision_timeout' if mode=='timeout' else mode):
        execute([sys.executable,'-c',code],guard,timeout=.15)
    time.sleep(1.1)
    assert not sentinel.exists()

def test_nonzero_child_refuses_success():
    with pytest.raises(ValueError,match='vision_subprocess_failed'):execute([sys.executable,'-c','raise MemoryError()'],lambda:None)
