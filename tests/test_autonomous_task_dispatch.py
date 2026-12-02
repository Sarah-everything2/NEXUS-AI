import ast
from pathlib import Path


def test_run_autonomous_task_passes_autonomous_flag():
    path = (
        Path(__file__).resolve().parents[1]
        / "core" / "agent.py"
    )
    tree = ast.parse(path.read_text(encoding="utf-8"))

    method = next(
        (
            node for node in ast.walk(tree)
            if isinstance(node, ast.AsyncFunctionDef)
            and node.name == "run_autonomous_task"
        ),
        None,
    )
    assert method is not None

    calls = [
        node for node in ast.walk(method)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "use_tool"
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
        and node.args
        and isinstance(node.args[0], ast.Name)
        and node.args[0].id == "tool_name"
    ]
    assert calls
    assert any(
        keyword.arg == "_autonomous"
        and isinstance(keyword.value, ast.Constant)
        and keyword.value.value is True
        for call in calls
        for keyword in call.keywords
    )
