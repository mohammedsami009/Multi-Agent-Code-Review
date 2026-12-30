import json
import logging
from google import genai
from google.genai import types
from agents.state import AgentState
from agents.prompts import SECURITY_PROMPT
from agents.utils import parse_json_array, build_validated_issue
from models import Issue


logger = logging.getLogger(__name__)

def security_agent(state: AgentState) -> dict:
    code = state["code"]
    filename = state.get("filename") or "submitted_code"
    security_findings = state.get("security_findings", [])
    max_line = max(1, len(code.splitlines()))

    # build user message — code + tool findings
    user_message = _build_user_message(code, filename, security_findings)

    try:
        issues = _call_llm(user_message, filename, max_line)
    except Exception as e:
        logger.error(f"Security agent LLM call failed: {e}")
        return {"security_issues": [], "errors": [{"agent": "security", "error": str(e)}]}

    return {"security_issues": issues}
    

def _build_user_message(code: str, filename: str, findings: list) -> str:
    if findings:
        findings_text = json.dumps(findings, indent=2)
    else:
        findings_text = "No static analysis findings available. Analyze the code directly."

    # no backtick fences around code — avoids breaking if user code contains backticks
    return f"""
FILENAME: {filename}

STATIC ANALYSIS FINDINGS (Semgrep + Bandit):
{findings_text}

SOURCE CODE:
{code}

Review the code and findings above. Return your findings as a JSON array.
"""

def _call_llm(user_message: str, filename: str, max_line: int = 10000) -> list[Issue]:
    client = genai.Client()
    response = client.models.generate_content(
        model="gemini-3.1-flash-lite",
        contents=user_message,
        config=types.GenerateContentConfig(
            system_instruction=SECURITY_PROMPT,
        )
    )

    parsed = parse_json_array(response.text, "Security agent")

    issues = []
    for item in parsed:
        try:
            issues.append(build_validated_issue(item, "security", "security", filename, max_line))
        except Exception as e:
            # one bad issue shouldn't lose the whole response
            logger.warning(f"Skipping malformed issue from security agent: {e}")
            continue

    return issues