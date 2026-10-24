"""Extract API, Pydantic fields and SQL declarations without importing the app."""
import ast
import hashlib
import re
from pathlib import Path


def build_inventory(root):
    root = Path(root)
    result = {"schema_version": "knowledge.source_inventory.v1", "routes": [], "models": [], "tables": []}
    app_path = root / "agent/app.py"
    app_tree = ast.parse(app_path.read_text(encoding="utf-8-sig"))
    imported_routers = {}
    mounts = {}
    for node in app_tree.body:
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("agent.api."):
            for alias in node.names:
                if alias.name == "router":
                    imported_routers[alias.asname or alias.name] = "agent/" + node.module.replace(".", "/") + ".py"
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call):
            call = node.value
            if isinstance(call.func, ast.Attribute) and call.func.attr == "include_router" and call.args:
                source = imported_routers.get(ast.unparse(call.args[0]))
                if source:
                    mounts.setdefault(source, []).append(next((ast.literal_eval(k.value) for k in call.keywords if k.arg == "prefix"), ""))
    files = [*sorted((root / "agent/agent/api").glob("*.py")), root / "agent/app.py"]
    for path in files:
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        prefixes = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call) and ast.unparse(node.value.func).endswith("APIRouter"):
                prefix = next((ast.literal_eval(k.value) for k in node.value.keywords if k.arg == "prefix"), "")
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        prefixes[target.id] = prefix
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for dec in node.decorator_list:
                if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute) or dec.func.attr not in {"get", "post", "put", "patch", "delete"}:
                    continue
                route = ast.literal_eval(dec.args[0]) if dec.args else ""
                source = path.relative_to(root).as_posix()
                router_path = prefixes.get(ast.unparse(dec.func.value), "") + route
                for mount in mounts.get(source, [""]):
                    result["routes"].append({"method": dec.func.attr.upper(), "path": mount + router_path,
                                             "handler": node.name, "source": source, "line": node.lineno})
    for path in (root / "agent/agent/schemas/chat.py", root / "agent/agent/schemas/tool_execution.py", root / "agent/agent/schemas/query_plan.py", root / "data-pipeline/models/document.py", root / "agent/agent/research/schemas.py", root / "agent/agent/jobs/models.py"):
        tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                fields = {n.target.id: ast.unparse(n.annotation) for n in node.body if isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name)}
                result["models"].append({"name": node.name, "fields": fields, "source": path.relative_to(root).as_posix(), "line": node.lineno})
    for path in sorted((root / "deploy/postgres").glob("*.sql")):
        sql = path.read_text(encoding="utf-8-sig")
        for match in re.finditer(r"CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\(", sql, re.I):
            start, depth, end = match.end(), 1, match.end()
            while end < len(sql) and depth:
                depth += (sql[end] == "(") - (sql[end] == ")")
                end += 1
            definition = sql[start:end - 1]
            # Preserve complete declaration, including nested checks and constraints.
            result["tables"].append({"name": match.group(1), "source": path.relative_to(root).as_posix(),
                                     "definition": definition.strip(), "sha256": hashlib.sha256(definition.encode()).hexdigest()})
    return result
