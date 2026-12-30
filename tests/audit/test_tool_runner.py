"""Unit tests for static tool failure reporting in server/tool_runner.py (no Gemini calls)."""
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVER_DIR = os.path.join(REPO_ROOT, "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

import tool_runner


class TestToolRunnerErrors(unittest.TestCase):
    def test_missing_binary_reports_error(self):
        with patch("tool_runner._resolve_tool_cmd", return_value="nonexistent_tool_xyz"), \
             patch("tool_runner.shutil.which", return_value=None):
            res = tool_runner.run_tools("x = 1\n", "python")
        tools_errored = {e["tool"] for e in res["errors"]}
        self.assertEqual(tools_errored, {"semgrep", "bandit", "ruff"})

    def test_bandit_timeout_reports_error(self):
        def fake_run(cmd, **kwargs):
            if "bandit" in str(cmd[0]):
                raise subprocess.TimeoutExpired(cmd=cmd, timeout=30)
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("tool_runner._resolve_tool_cmd", side_effect=lambda t: t), \
             patch("tool_runner.shutil.which", return_value="C:\\fake\\tool.exe"), \
             patch("tool_runner.subprocess.run", side_effect=fake_run):
            res = tool_runner.run_tools("x = 1\n", "python")

        self.assertEqual(len(res["errors"]), 1)
        self.assertEqual(res["errors"][0]["tool"], "bandit")
        self.assertIn("timed out", res["errors"][0]["error"])

    def test_eslint_invalid_json_reports_error(self):
        def fake_run(cmd, **kwargs):
            if "eslint" in str(cmd[0]):
                return SimpleNamespace(returncode=1, stdout="{bad json", stderr="")
            return SimpleNamespace(returncode=0, stdout="", stderr="")

        with patch("tool_runner._resolve_tool_cmd", side_effect=lambda t: t), \
             patch("tool_runner.shutil.which", return_value="C:\\fake\\tool.exe"), \
             patch("tool_runner.subprocess.run", side_effect=fake_run):
            res = tool_runner.run_tools("var x = 1;\n", "javascript")

        self.assertEqual(len(res["errors"]), 1)
        self.assertEqual(res["errors"][0]["tool"], "eslint")
        self.assertIn("invalid JSON", res["errors"][0]["error"])


if __name__ == "__main__":
    unittest.main()
