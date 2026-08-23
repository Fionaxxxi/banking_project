import os
import sys
import time
import signal
import subprocess
import glob
import json
import shutil
from pathlib import Path


# Resolve project root
project_root = Path(__file__).resolve().parent
os.chdir(str(project_root))

# Standard paths for PYTHONPATH
python_paths = [
    str(project_root),
    str(project_root / "data-pipeline"),
    str(project_root / "data-persistence"),
    str(project_root / "toolset")
]
env_pythonpath = os.path.pathsep.join(python_paths)

def run_command(cmd, cwd=None, env=None, check=True, stdout=None, stderr=None):
    """Utility to run shell command and check exit code"""
    print(f"Executing: {' '.join(cmd) if isinstance(cmd, list) else cmd} (Cwd: {cwd or '.'})")
    res = subprocess.run(cmd, cwd=cwd, env=env, shell=False, check=check, stdout=stdout, stderr=stderr)
    return res

def cleanup_port(port: int):
    """Kill any process listening on the given port."""
    try:
        import urllib.request
        # Try a soft ping first — if nothing responds, skip
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=1)
        except Exception:
            return  # Nothing on this port, good to go

        # Something is running — kill it
        if os.name == 'nt':
            # Windows
            result = subprocess.run(
                f'netstat -ano | findstr ":{port}"',
                shell=True, capture_output=True, text=True, timeout=5
            )
            for line in result.stdout.splitlines():
                parts = line.strip().split()
                if len(parts) >= 5 and parts[1].endswith(f":{port}"):
                    pid = parts[-1]
                    subprocess.run(["taskkill", "/F", "/PID", pid], shell=False,
                                   capture_output=True, timeout=5)
                    print(f"  Killed existing process on port {port} (PID {pid})")
        else:
            # macOS / Linux
            result = subprocess.run(
                ["lsof", "-ti", f":{port}"],
                capture_output=True, text=True, timeout=5
            )
            for pid in result.stdout.strip().splitlines():
                if pid:
                    os.kill(int(pid), signal.SIGKILL)
                    print(f"  Killed existing process on port {port} (PID {pid})")
    except Exception as e:
        print(f"  Warning: could not clean port {port}: {e}")


# 1. Check and install dependencies
print("\n=== [1/5] Checking and Installing Dependencies ===")
try:
    # Always install into the interpreter that launched this script. This
    # avoids silently mixing a Conda environment with a repository .venv.
    run_command([
        sys.executable,
        "-m",
        "pip",
        "install",
        "-r",
        "requirements.txt",
        "-i",
        "https://mirrors.aliyun.com/pypi/simple/",
    ])
    print(f"Python dependencies are up to date in {sys.prefix}.")
except Exception as e:
    print(f"Warning: Failed to verify dependencies: {e}")

web_dir = project_root / "web"
pnpm_path = shutil.which("pnpm.cmd") or shutil.which("pnpm")
if pnpm_path is None:
    print("Error: pnpm was not found. Install pnpm before starting the Web service.")
    sys.exit(1)

# A pull may update package.json/lockfile while leaving an old node_modules.
# Install only when a required runtime package from the current lockfile is
# absent, keeping ordinary restarts fast.
if not (web_dir / "node_modules" / "pino").exists():
    print("Web dependencies are stale or incomplete. Installing from pnpm-lock.yaml...")
    # The current dev branch package.json and pnpm-lock.yaml have a small
    # top-level specifier mismatch, so local setup must allow pnpm to reconcile
    # the lockfile. Keep the resulting lockfile change local unless the Web
    # owner decides to publish a canonical lockfile update.
    run_command([pnpm_path, "install", "--no-frozen-lockfile"], cwd=str(web_dir))
else:
    print("Web dependencies are up to date.")

# 2. Start Milvus Container
print("\n=== [2/5] Checking Milvus Container ===")
try:
    # Check if docker is running
    res = subprocess.run(["docker", "ps"], shell=False, capture_output=True, text=True, errors="ignore")
    if res.returncode != 0:
        print("Warning: Docker daemon is not running! Milvus will be unavailable.")
        print("  (Search functionality will fall back to BM25 if configured.)")
    else:
        # Check if Milvus container is running
        if "milvus-standalone" not in res.stdout:
            print("Milvus standalone is not running. Starting Docker Compose...")
            compose_dir = project_root / "data-persistence"
            run_command(["docker", "compose", "up", "-d"], cwd=str(compose_dir))

            # Wait for Milvus to be ready
            print("Waiting for Milvus container to initialize (approx 10s)...")
            time.sleep(10)
        else:
            print("Milvus container is already running.")
except Exception as e:
    print(f"Warning: Error checking Docker containers: {e}")
    print("  (Continuing without Milvus. BM25 fallback will be used.)")

# 3. Check and process raws via data-pipeline
print("\n=== [3/5] Checking Document Pipeline ===")
documents_dir = project_root / "data-persistence" / "data" / "documents"
json_docs = glob.glob(str(documents_dir / "*.json"))
json_docs = [f for f in json_docs if not f.endswith(".gitkeep")]

if not json_docs:
    print("No unified JSON documents detected in data-persistence/data/documents/.")
    raws_dir = str(project_root / "data-persistence" / "data" / "raws" / "测试数据")
    print(f"Starting data-pipeline to process raw files in {raws_dir}...")
    python_path = sys.executable

    env = os.environ.copy()
    env["PYTHONPATH"] = env_pythonpath

    # Run the pipeline processing script
    run_command(
        [python_path, "-m", "pipeline.process", raws_dir],
        env=env
    )
    print("Data-pipeline finished processing raw files. Documents are stored and indexed!")
else:
    print(f"Detected {len(json_docs)} unified documents. Skipping pipeline processing.")

# 4. Configure Agent .env (preserve existing API key if env var not set)
print("\n=== [4/5] Configuring Agent Layer ===")
agent_env_path = project_root / "agent" / ".env"
if not agent_env_path.exists():
    env_content = (
        "DEFAULT_TOP_K=5\n"
        "MIN_RETRIEVAL_SCORE=0.0\n"
        "DEFAULT_RETRIEVAL_MODE=hybrid\n"
        "TOOL_LAYER_IMPORT=toolset.tool_layer\n"
        "TOOL_LAYER_CLASS=SearchTool\n"
        "RETRIEVAL_BACKEND=milvus\n"
        "LOG_LEVEL=INFO\n"
        "\n"
        "# Team default: local Ollama. Override these values in this ignored\n"
        "# agent/.env file when using an online OpenAI-compatible provider.\n"
        "LLM_API_BASE=http://127.0.0.1:11434/v1\n"
        "LLM_MODEL=llama3.1\n"
        "LLM_API_KEY=ollama\n"
        "LLM_TEMPERATURE=0.1\n"
        "LLM_MAX_TOKENS=2000\n"
        "LLM_TIMEOUT=60\n"
    )
    agent_env_path.write_text(env_content, encoding="utf-8")
    print("Created agent/.env with the team default Ollama configuration.")
else:
    # agent/.env is intentionally ignored by Git. Preserve local online API
    # credentials and never print the API key to the terminal.
    configured = {}
    for raw_line in agent_env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        configured[key.strip()] = value.strip()
    print("Preserving existing local agent/.env (API key is not displayed).")
    print(f"- LLM_API_BASE: {configured.get('LLM_API_BASE', '<not configured>')}")
    print(f"- LLM_MODEL:    {configured.get('LLM_MODEL', '<not configured>')}")
    print(f"- API key set:  {bool(configured.get('LLM_API_KEY'))}")

# 5. Start Servers (Agent Backend & Web Frontend)
print("\n=== [5/5] Launching Servers ===")
python_path = sys.executable


# --- 5a. Clean up any leftover process on port 8000 ---
cleanup_port(8000)

# --- 5b. Start Agent Backend ---
print("Starting Agent Backend service on port 8000...")
agent_env = os.environ.copy()
agent_env["PYTHONPATH"] = env_pythonpath
agent_log = open(project_root / "agent" / "agent_stdout.log", "w", encoding="utf-8")
agent_err = open(project_root / "agent" / "agent_stderr.log", "w", encoding="utf-8")

agent_proc = subprocess.Popen(
    [python_path, "-m", "uvicorn", "app:app", "--host", "127.0.0.1", "--port", "8000",
     "--log-level", "info"],
    cwd=str(project_root / "agent"),
    env=agent_env,
    stdout=agent_log,
    stderr=agent_err,
    shell=False
)

# Wait for the backend-managed retrieval preload to complete.
print("Waiting for Agent Backend to start and preloading RAG models (cold start)...")
import urllib.request

backend_url = "http://127.0.0.1:8000/ready"
backend_ready = False
preloaded = False
start_time = time.time()
while time.time() - start_time < 60:
    if agent_proc.poll() is not None:
        # Process died
        agent_err.flush()
        with open(project_root / "agent" / "agent_stderr.log", "r", encoding="utf-8") as f:
            err_text = f.read().strip()
        print(f"ERROR: Agent Backend process exited prematurely (code={agent_proc.returncode})!")
        if err_text:
            print(f"  stderr: {err_text[:1000]}")
        break
    try:
        # Application startup performs retrieval preloading before this endpoint
        # becomes available. Do not send a synthetic chat request here: startup
        # work must bypass intent classification and clarification.
        with urllib.request.urlopen(backend_url, timeout=2) as response:
            if response.status == 200:
                payload = json.loads(response.read().decode("utf-8"))
                backend_ready = True
                if payload.get("retrieval_ready") is True:
                    print("Agent Backend is online and retrieval preload is ready!")
                    preloaded = True
                else:
                    print(
                        "Agent Backend is online, but retrieval preload is degraded: "
                        f"{payload.get('detail') or 'unknown error'}"
                    )
                break
    except Exception as e:
        # Wait and retry
        time.sleep(1.0)

if not backend_ready and agent_proc.poll() is None:
    print("  Agent Backend process is running but not responding to health checks yet.")
    print("  (Will continue startup — the backend may need more time.)")


# --- 5d. Start Web Frontend ---
print("Starting Web Frontend service...")
web_dir = project_root / "web"
web_env = os.environ.copy()
web_env["SESSION_SECRET"] = "a_very_secret_key_123456_for_qa_assistant"
web_proc = subprocess.Popen(
    ["node", str(web_dir / "node_modules" / "vite" / "bin" / "vite.js"), "--host", "0.0.0.0", "--port", "3000"],
    cwd=str(web_dir),
    env=web_env,
    shell=False
)

time.sleep(2)
if web_proc.poll() is not None:
    print(f"Error: Web Frontend exited with code {web_proc.returncode}.")
    agent_proc.terminate()
    sys.exit(1)

print("\n" + "="*60)
print("ALL COMPONENTS LAUNCHED SUCCESSFULLY!")
print("- Agent API: http://127.0.0.1:8000")
print("- Web UI:    http://localhost:3000")
print("Press Ctrl+C in this terminal to shutdown all services.")
print("="*60 + "\n")

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print("\nShutting down services...")
    agent_proc.terminate()
    web_proc.terminate()
    agent_log.close()
    agent_err.close()
    print("All servers stopped. Goodbye!")
