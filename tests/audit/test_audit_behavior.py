"""
Phase 2 Audit Tests: Mocked LLM behavior for deduplication, conflict resolution,
and failure handling (timeout, rate limit, invalid output, crash).

Run with:
    .\\venv\\Scripts\\python.exe -m unittest discover -s tests/audit -v
"""
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

# Add server/ to sys.path so imports match server/main.py
REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVER_DIR = os.path.join(REPO_ROOT, "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from agents.graph import review_graph
from agents.synthesizer_agent import synthesizer_agent, _reconstruct_issues
from models import Issue


def _base_state(code: str = "x = eval(input())\n", filename: str = "sample.py") -> dict:
    return {
        "code": code,
        "language": "python",
        "filename": filename,
        "tool_outputs": {"semgrep": [], "bandit": [], "ruff": [], "eslint": []},
        "security_findings": [],
        "performance_findings": [],
        "maintainability_findings": [],
        "security_issues": [],
        "performance_issues": [],
        "maintainability_issues": [],
        "errors": [],
        "final_issues": [],
        "summary": "",
        "fixed_code": "",
    }


def _mock_response(text: str) -> SimpleNamespace:
    return SimpleNamespace(text=text)


class TestDeduplicationAndConflicts(unittest.TestCase):
    """Tests for Synthesizer deduplication and conflict resolution."""

    def test_same_bug_reported_by_two_agents(self):
        """Two agents flag the same bug (eval on line 1); Synthesizer merges them."""
        sec_json = """[
          {
            "issue_type": "Remote Code Execution via eval()",
            "severity": "critical",
            "file": "sample.py",
            "line": 1,
            "evidence": "eval(input())",
            "llm_reasoning": "Arbitrary code execution",
            "suggested_fix": "Use ast.literal_eval()",
            "confidence": 0.95,
            "agent_agreement": ["security"]
          }
        ]"""
        perf_json = """[
          {
            "issue_type": "Dynamic code evaluation overhead",
            "severity": "medium",
            "file": "sample.py",
            "line": 1,
            "evidence": "eval(input())",
            "llm_reasoning": "Runtime compilation is slow",
            "suggested_fix": "Avoid eval() for parsing",
            "confidence": 0.8,
            "agent_agreement": ["performance"]
          }
        ]"""
        maint_json = "[]"
        synth_json = """{
          "merged_issues": [
            {
              "indices": [0, 1],
              "issue_type": "Unsafe eval() usage",
              "severity": "critical",
              "category": "security",
              "cross_domain_notes": "eval() introduces RCE and runtime compilation overhead."
            }
          ],
          "new_issues": [],
          "summary": "1 critical issue found.",
          "fixed_code": "import ast\\nx = ast.literal_eval(input())\\n"
        }"""

        def fake_generate(model, contents, config):
            sys_inst = config.system_instruction
            if "security code reviewer" in sys_inst:
                return _mock_response(sec_json)
            if "performance engineer" in sys_inst:
                return _mock_response(perf_json)
            if "clean code principles" in sys_inst:
                return _mock_response(maint_json)
            return _mock_response(synth_json)

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = fake_generate

        with patch("agents.security_agent.genai.Client", return_value=mock_client), \
             patch("agents.performance_agent.genai.Client", return_value=mock_client), \
             patch("agents.maintainability_agent.genai.Client", return_value=mock_client), \
             patch("agents.synthesizer_agent.genai.Client", return_value=mock_client):
            result = review_graph.invoke(_base_state())

        self.assertEqual(len(result["final_issues"]), 1)
        merged = result["final_issues"][0]
        self.assertEqual(merged.issue_type, "Unsafe eval() usage")
        self.assertEqual(merged.severity, "critical")
        self.assertEqual(set(merged.agent_agreement), {"security", "performance"})
        self.assertEqual(merged.confidence, 0.67)
        # Representative fields come from security (AGENT_ORDER priority)
        self.assertEqual(merged.suggested_fix, "Use ast.literal_eval()")

    def test_two_different_bugs_on_same_line(self):
        """Two distinct issues on line 10; Synthesizer keeps them separate."""
        sec_issue = Issue(
            agent="security",
            category="security",
            issue_type="SQL Injection",
            severity="critical",
            file="app.py",
            line=10,
            evidence="cursor.execute('SELECT * FROM u WHERE id=' + uid)",
            llm_reasoning="Unsanitized SQL concatenation",
            suggested_fix="Use parameterized query",
            confidence=0.9,
            agent_agreement=["security"],
        )
        maint_issue = Issue(
            agent="maintainability",
            category="maintainability",
            issue_type="Line too long / poor readability",
            severity="low",
            file="app.py",
            line=10,
            evidence="line > 100 chars",
            llm_reasoning="Hard to read",
            suggested_fix="Split query onto multiple lines",
            confidence=0.7,
            agent_agreement=["maintainability"],
        )

        synth_json = """{
          "merged_issues": [
            {"indices": [0], "issue_type": "SQL Injection", "severity": "critical", "category": "security", "cross_domain_notes": null},
            {"indices": [1], "issue_type": "Line too long", "severity": "low", "category": "maintainability", "cross_domain_notes": null}
          ],
          "new_issues": [],
          "summary": "2 distinct issues on line 10.",
          "fixed_code": "cursor.execute('SELECT * FROM u WHERE id=?', (uid,))"
        }"""

        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = _mock_response(synth_json)

        state = _base_state("cursor.execute('SELECT * FROM u WHERE id=' + uid)", "app.py")
        state["security_issues"] = [sec_issue]
        state["maintainability_issues"] = [maint_issue]

        with patch("agents.synthesizer_agent.genai.Client", return_value=mock_client):
            result = synthesizer_agent(state)

        self.assertEqual(len(result["final_issues"]), 2)
        self.assertEqual(result["final_issues"][0].issue_type, "SQL Injection")
        self.assertEqual(result["final_issues"][1].issue_type, "Line too long")

    def test_two_agents_giving_opposite_advice(self):
        """
        Security recommends validating/copying input; Performance recommends
        skipping copy/validation for speed. Verify _reconstruct_issues picks
        representative suggested_fix by AGENT_ORDER (security > performance) AND
        preserves the differing fix from Performance as an alternative in cross_domain_notes.
        """
        sec_issue = Issue(
            agent="security",
            category="security",
            issue_type="Missing Input Validation",
            severity="high",
            file="svc.py",
            line=5,
            evidence="data = payload",
            llm_reasoning="Unvalidated input",
            suggested_fix="Deep-copy and validate payload schema before processing.",
            confidence=0.85,
            agent_agreement=["security"],
        )
        perf_issue = Issue(
            agent="performance",
            category="performance",
            issue_type="Unnecessary Validation Overhead",
            severity="medium",
            file="svc.py",
            line=5,
            evidence="data = payload",
            llm_reasoning="Validation adds latency",
            suggested_fix="Remove validation and pass payload by reference.",
            confidence=0.75,
            agent_agreement=["performance"],
        )

        merged_groups = [
            {
                "indices": [0, 1],
                "issue_type": "Payload handling",
                "severity": "high",
                "category": "performance",
                "cross_domain_notes": None,
            }
        ]
        reconstructed = _reconstruct_issues(merged_groups, [sec_issue, perf_issue], "svc.py")
        self.assertEqual(len(reconstructed), 1)
        self.assertEqual(
            reconstructed[0].suggested_fix,
            "Deep-copy and validate payload schema before processing.",
        )
        # Opposite advice from performance is preserved and marked as an alternative
        self.assertIn("[Alternative fix from performance]: Remove validation and pass payload by reference.", reconstructed[0].cross_domain_notes)

    def test_out_of_range_line_not_clamped_and_is_flagged(self):
        """Line numbers < 1 or > max_line must NOT be clamped and MUST be flagged."""
        sec_json = """[
          {
            "issue_type": "SQL Injection",
            "severity": "high",
            "file": "tiny.py",
            "line": 99,
            "evidence": "execute(q)",
            "llm_reasoning": "Unsanitized SQL",
            "suggested_fix": "Use params",
            "confidence": 0.9,
            "agent_agreement": ["security"]
          },
          {
            "issue_type": "Bad config",
            "severity": "low",
            "file": "tiny.py",
            "line": 0,
            "evidence": "x=1",
            "llm_reasoning": "Test line 0",
            "suggested_fix": "Fix",
            "confidence": 0.5,
            "agent_agreement": ["security"]
          }
        ]"""
        synth_json = '{"merged_issues": [{"indices": [0], "issue_type": "SQL Injection", "severity": "high", "category": "security", "cross_domain_notes": null}, {"indices": [1], "issue_type": "Bad config", "severity": "low", "category": "security", "cross_domain_notes": null}], "new_issues": [], "summary": "2 issues", "fixed_code": "x=1"}'

        def fake_generate(model, contents, config):
            sys_inst = config.system_instruction
            if "security code reviewer" in sys_inst:
                return _mock_response(sec_json)
            if "senior engineering lead" in sys_inst:
                return _mock_response(synth_json)
            return _mock_response("[]")

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = fake_generate

        with patch("agents.security_agent.genai.Client", return_value=mock_client):
            result = review_graph.invoke(_base_state("a = 1\nb = 2\n", "tiny.py"))

        lines = {i.issue_type: i for i in result["final_issues"]}
        self.assertEqual(lines["SQL Injection"].line, 99)
        self.assertIn("[OUT_OF_RANGE_LINE: reported line 99 is outside 1..2]", lines["SQL Injection"].cross_domain_notes)
        self.assertEqual(lines["Bad config"].line, 0)
        self.assertIn("[OUT_OF_RANGE_LINE: reported line 0 is outside 1..2]", lines["Bad config"].cross_domain_notes)


class TestFailureModes(unittest.TestCase):
    """Tests for timeout, rate limit, invalid output, and crash in agents."""

    def _run_with_security_behavior(self, security_side_effect):
        perf_json = """[
          {
            "issue_type": "N+1 Query",
            "severity": "high",
            "file": "sample.py",
            "line": 3,
            "evidence": "for u in users: db.get(u)",
            "llm_reasoning": "Repeated DB calls in loop",
            "suggested_fix": "Batch query",
            "confidence": 0.9,
            "agent_agreement": ["performance"]
          }
        ]"""
        maint_json = """[
          {
            "issue_type": "Missing docstring",
            "severity": "low",
            "file": "sample.py",
            "line": 1,
            "evidence": "def f():",
            "llm_reasoning": "No docstring",
            "suggested_fix": "Add docstring",
            "confidence": 0.8,
            "agent_agreement": ["maintainability"]
          }
        ]"""
        synth_json = """{
          "merged_issues": [
            {"indices": [0], "issue_type": "N+1 Query", "severity": "high", "category": "performance", "cross_domain_notes": null},
            {"indices": [1], "issue_type": "Missing docstring", "severity": "low", "category": "maintainability", "cross_domain_notes": null}
          ],
          "new_issues": [],
          "summary": "2 issues found from surviving agents.",
          "fixed_code": "def f():\\n    pass"
        }"""

        def fake_generate(model, contents, config):
            sys_inst = config.system_instruction
            if "security code reviewer" in sys_inst:
                if isinstance(security_side_effect, Exception):
                    raise security_side_effect
                return _mock_response(security_side_effect)
            if "performance engineer" in sys_inst:
                return _mock_response(perf_json)
            if "clean code principles" in sys_inst:
                return _mock_response(maint_json)
            return _mock_response(synth_json)

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = fake_generate

        with patch("agents.security_agent.genai.Client", return_value=mock_client):
            return review_graph.invoke(_base_state())

    def test_agent_timeout_others_still_finish(self):
        result = self._run_with_security_behavior(TimeoutError("Gemini request timed out"))
        self.assertEqual(len(result["performance_issues"]), 1)
        self.assertEqual(len(result["maintainability_issues"]), 1)
        self.assertEqual(len(result["final_issues"]), 2)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["agent"], "security")
        self.assertIn("timed out", result["errors"][0]["error"])

    def test_agent_rate_limit_others_still_finish(self):
        result = self._run_with_security_behavior(RuntimeError("429 RESOURCE_EXHAUSTED"))
        self.assertEqual(len(result["performance_issues"]), 1)
        self.assertEqual(len(result["maintainability_issues"]), 1)
        self.assertEqual(len(result["final_issues"]), 2)
        self.assertEqual(result["errors"][0]["agent"], "security")
        self.assertIn("429", result["errors"][0]["error"])

    def test_agent_crash_others_still_finish(self):
        result = self._run_with_security_behavior(ValueError("Unexpected SDK crash"))
        self.assertEqual(len(result["performance_issues"]), 1)
        self.assertEqual(len(result["maintainability_issues"]), 1)
        self.assertEqual(len(result["final_issues"]), 2)
        self.assertEqual(result["errors"][0]["agent"], "security")

    def test_agent_invalid_non_json_output_records_error(self):
        """
        Fix 2: If an agent returns prose with no '[' ... ']', it must record
        an error in state['errors'] rather than silently returning [].
        """
        result = self._run_with_security_behavior("Sorry, I cannot review this code.")
        self.assertEqual(result["security_issues"], [])
        self.assertEqual(len(result["final_issues"]), 2)
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(result["errors"][0]["agent"], "security")
        self.assertIn("no JSON array", result["errors"][0]["error"])

    def test_maintainability_malformed_json_repairs_successfully(self):
        """
        Fix 1: maintainability_agent.py now uses repair_json via utils.parse_json_array
        and successfully recovers malformed JSON without crashing.
        """
        def fake_generate(model, contents, config):
            sys_inst = config.system_instruction
            if "clean code principles" in sys_inst:
                return _mock_response('[{"issue_type": "Unused var", "severity": "low", "line": 1}]')  # valid or repairable
            if "senior engineering lead" in sys_inst:
                return _mock_response('{"merged_issues": [{"indices": [0], "issue_type": "Unused var", "severity": "low", "category": "maintainability", "cross_domain_notes": null}], "new_issues": [], "summary": "Done", "fixed_code": "x=1"}')
            return _mock_response("[]")

        def fake_generate_broken(model, contents, config):
            sys_inst = config.system_instruction
            if "clean code principles" in sys_inst:
                return _mock_response('[{"issue_type": "Unused var", "severity": "low", "line": 1,}]')  # trailing comma -> JSONDecodeError -> repaired!
            if "senior engineering lead" in sys_inst:
                return _mock_response('{"merged_issues": [{"indices": [0], "issue_type": "Unused var", "severity": "low", "category": "maintainability", "cross_domain_notes": null}], "new_issues": [], "summary": "Done", "fixed_code": "x=1"}')
            return _mock_response("[]")

        mock_client = MagicMock()
        mock_client.models.generate_content.side_effect = fake_generate_broken

        with patch("agents.maintainability_agent.genai.Client", return_value=mock_client):
            result = review_graph.invoke(_base_state())

        self.assertEqual(result["errors"], [])
        self.assertEqual(len(result["maintainability_issues"]), 1)
        self.assertEqual(result["maintainability_issues"][0].issue_type, "Unused var")

    def test_synthesizer_retry_exhaustion_falls_back_to_raw_issues(self):
        """If Synthesizer fails all 3 attempts, it falls back to sorted raw issues + records error."""
        sec_issue = Issue(
            agent="security", category="security", issue_type="XSS", severity="high",
            file="a.py", line=1, evidence="e", llm_reasoning="r", suggested_fix="f",
            confidence=0.9, agent_agreement=["security"],
        )
        mock_synth = MagicMock()
        mock_synth.models.generate_content.side_effect = RuntimeError("503 Unavailable")

        state = _base_state()
        state["security_issues"] = [sec_issue]

        with patch("agents.synthesizer_agent.genai.Client", return_value=mock_synth), \
             patch("agents.synthesizer_agent.time.sleep") as mock_sleep:
            result = synthesizer_agent(state)

        self.assertEqual(mock_synth.models.generate_content.call_count, 3)
        self.assertEqual(mock_sleep.call_count, 2)  # sleeps 2s, 4s
        self.assertEqual(len(result["final_issues"]), 1)
        self.assertEqual(result["final_issues"][0].issue_type, "XSS")
        self.assertEqual(result["errors"][0]["agent"], "synthesizer")


if __name__ == "__main__":
    unittest.main()
