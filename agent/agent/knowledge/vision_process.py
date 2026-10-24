"""The deadline owns the process, including on cancellation and worker shutdown."""
import os
import signal
import subprocess
import time


def execute(command,guard,*,timeout=90,env=None):
    start=time.monotonic()
    process=subprocess.Popen(command,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=os.name!='nt',env=env)
    try:
        while process.poll() is None:
            if time.monotonic()-start>timeout:raise ValueError('vision_timeout')
            guard();time.sleep(.1)
        guard()
        if process.returncode:raise ValueError('vision_subprocess_failed')
    finally:
        if process.poll() is None:
            if os.name=='nt':process.kill()
            else:os.killpg(process.pid,signal.SIGKILL)
            process.wait(timeout=5)
