import subprocess
import tempfile
import json
import os
import sys
import shutil
import logging
from pathlib import Path
from models import Language
from concurrent.futures import ThreadPoolExecutor, as_completed

logger = logging.getLogger(__name__)


def _resolve_tool_cmd(tool_name: str) -> str:
    """Resolve tool binary path from current python environment or PATH."""
    scripts_dir = Path(sys.executable).parent
    candidate = scripts_dir / f"{tool_name}.exe"
    if candidate.exists():
        return str(candidate)
    candidate_no_ext = scripts_dir / tool_name
    if candidate_no_ext.exists():
        return str(candidate_no_ext)
    which_path = shutil.which(tool_name)
    return which_path or tool_name


def run_tools(code: str, language: Language, filename: str | None = None) -> dict:
    suffix = ".py" if language == "python" else ".js"

    with tempfile.NamedTemporaryFile(mode="w", suffix=suffix, delete=False) as tmp:
        tmp.write(code)
        tmp_path = tmp.name

    try:
        results = {"semgrep": [], "bandit": [], "ruff": [], "eslint": [], "errors": []}

        if language == "python":
            tasks = {
                "semgrep": lambda: _run_semgrep(tmp_path, "python"),
                "bandit":  lambda: _run_bandit(tmp_path),
                "ruff":    lambda: _run_ruff(tmp_path),
            }
        else:
            tasks = {
                "semgrep": lambda: _run_semgrep(tmp_path, "javascript"),
                "eslint":  lambda: _run_eslint(tmp_path),
            }

        with ThreadPoolExecutor() as executor:
            futures = {executor.submit(fn): name for name, fn in tasks.items()}
            for future in as_completed(futures):
                name = futures[future]
                try:
                    results[name] = future.result()
                except Exception as e:
                    logger.warning(f"{name} failed in thread: {e}")
                    results["errors"].append({"tool": name, "error": str(e)})

        return results

    finally:
        os.unlink(tmp_path)


def _to_wsl_path(win_path: str) -> str:
    p = Path(win_path).resolve()
    drive = p.drive.rstrip(":").lower()
    rest = "/".join(p.parts[1:])
    return f"/mnt/{drive}/{rest}"


def _run_semgrep(path: str, language: str = "python") -> list:
    semgrep_cmd = _resolve_tool_cmd("semgrep")
    config = "p/python" if language == "python" else "p/javascript"
    if Path(semgrep_cmd).exists() or shutil.which(semgrep_cmd):
        cmd = [
            semgrep_cmd, "--json", f"--config={config}",
            "--no-git-ignore", "--quiet", path,
        ]
    elif sys.platform == "win32" and shutil.which("wsl"):
        wsl_path = _to_wsl_path(path)
        cmd = [
            "wsl", "-d", "Ubuntu", "--", "bash", "-c",
            f'export PATH="$HOME/.local/bin:$PATH"; semgrep --json --config={config} --no-git-ignore --quiet "{wsl_path}"',
        ]
    else:
        raise RuntimeError("Semgrep binary not found on system PATH or WSL")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=60
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Semgrep timed out after 60s") from e

    if not result.stdout.strip():
        if result.returncode != 0:
            raise RuntimeError(f"Semgrep failed (exit {result.returncode}): {result.stderr.strip()}")
        return []

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Semgrep returned invalid JSON: {e}") from e

    return data.get("results", [])


def _run_bandit(path: str) -> list:
    bandit_cmd = _resolve_tool_cmd("bandit")
    if not (Path(bandit_cmd).exists() or shutil.which(bandit_cmd)):
        raise RuntimeError(f"Bandit binary not found: {bandit_cmd}")

    try:
        result = subprocess.run(
            [bandit_cmd, "-f", "json", "-q", path],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Bandit timed out after 30s") from e

    if result.returncode not in (0, 1):
        raise RuntimeError(f"Bandit failed (exit {result.returncode}): {result.stderr.strip()}")

    if not result.stdout.strip():
        if result.stderr.strip():
            raise RuntimeError(f"Bandit returned empty stdout: {result.stderr.strip()}")
        return []

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Bandit returned invalid JSON: {e}") from e

    return data.get("results", [])


def _run_ruff(path: str) -> list:
    ruff_cmd = _resolve_tool_cmd("ruff")
    if not (Path(ruff_cmd).exists() or shutil.which(ruff_cmd)):
        raise RuntimeError(f"Ruff binary not found: {ruff_cmd}")

    try:
        result = subprocess.run(
            [ruff_cmd, "check", "--output-format=json", path],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("Ruff timed out after 30s") from e

    if result.returncode not in (0, 1):
        raise RuntimeError(f"Ruff failed (exit {result.returncode}): {result.stderr.strip()}")

    if not result.stdout.strip():
        return []

    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"Ruff returned invalid JSON: {e}") from e


def _run_eslint(path: str) -> list:
    eslint_cmd = _resolve_tool_cmd("eslint")
    if not (Path(eslint_cmd).exists() or shutil.which(eslint_cmd)):
        raise RuntimeError(f"ESLint binary not found: {eslint_cmd}")

    rules = json.dumps({
        "no-var": "error",
        "no-unused-vars": "error",
        "no-eval": "error",
        "no-implied-eval": "error",
        "no-new-func": "error",
        "no-await-in-loop": "error",
        "no-loop-func": "error",
        "no-constant-condition": "error",
        "no-unreachable": "error",
        "no-duplicate-case": "error",
        "no-empty": "error",
        "eqeqeq": "error",
        "curly": "error",
        "no-throw-literal": "error",
        "prefer-const": "error",
        "no-console": "warn",
        "handle-callback-err": "error",
        "no-process-exit": "warn",
        "complexity": ["warn", 10],
        "max-depth": ["warn", 4],
        "max-params": ["warn", 5],
    })

    try:
        result = subprocess.run(
            [
                eslint_cmd,
                "--format=json",
                "--no-eslintrc",
                "--rule", rules,
                "--env", "node",
                "--env", "es2021",
                "--parser-options", "ecmaVersion:2021",
                path
            ],
            capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=30
        )
    except subprocess.TimeoutExpired as e:
        raise RuntimeError("ESLint timed out after 30s") from e

    if result.returncode not in (0, 1):
        raise RuntimeError(f"ESLint failed (exit {result.returncode}): {result.stderr.strip()}")

    if not result.stdout.strip():
        return []

    try:
        data = json.loads(result.stdout)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"ESLint returned invalid JSON: {e}") from e

    messages = []
    for file_result in data:
        messages.extend(file_result.get("messages", []))
    return messages
