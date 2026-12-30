import json
import logging
from json_repair import repair_json
from models import AgentType, Category, Issue

logger = logging.getLogger(__name__)


def parse_json_array(raw: str, agent_label: str) -> list:
    """Extract and parse a JSON array from LLM output, raising ValueError on failure."""
    text = raw.strip()
    if "```" in text:
        parts = text.split("```")
        if len(parts) > 1:
            text = parts[1]
            if text.startswith("json"):
                text = text[4:]
            text = text.strip()

    start = text.find("[")
    end = text.rfind("]")
    if start == -1 or end == -1:
        logger.warning(f"{agent_label}: no JSON array found in response")
        raise ValueError(f"{agent_label}: no JSON array found in response")

    text = text[start:end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as e:
        logger.warning(f"{agent_label}: JSON parse failed: {e} — attempting repair")
        try:
            parsed = json.loads(repair_json(text))
            logger.info(f"{agent_label}: JSON repaired successfully")
        except Exception as repair_err:
            logger.warning(f"{agent_label}: repair failed too")
            raise ValueError(f"{agent_label}: invalid JSON response ({repair_err})") from repair_err

    if not isinstance(parsed, list):
        raise ValueError(f"{agent_label}: expected JSON array, got {type(parsed).__name__}")
    return parsed


def flag_out_of_range_line(raw_line: int, max_line: int, existing_notes: str | None) -> str | None:
    """Return updated notes flagging out-of-range line numbers without clamping them."""
    if 1 <= raw_line <= max_line:
        return existing_notes
    flag = f"[OUT_OF_RANGE_LINE: reported line {raw_line} is outside 1..{max_line}]"
    return f"{existing_notes}\n{flag}" if existing_notes else flag


def build_validated_issue(
    item: dict,
    agent: AgentType,
    category: Category,
    filename: str,
    max_line: int,
) -> Issue:
    """Construct an Issue without clamping line numbers, flagging out-of-range lines."""
    raw_line = int(item.get("line", 1))
    notes = flag_out_of_range_line(raw_line, max_line, item.get("cross_domain_notes", None))
    return Issue(
        agent=agent,
        category=category,
        issue_type=item.get("issue_type", "Unknown"),
        severity=item.get("severity", "low"),
        file=item.get("file", filename),
        line=raw_line,
        evidence=item.get("evidence", ""),
        llm_reasoning=item.get("llm_reasoning", ""),
        suggested_fix=item.get("suggested_fix", ""),
        confidence=float(item.get("confidence", 0.5)),
        agent_agreement=item.get("agent_agreement", [agent]),
        cross_domain_notes=notes,
    )
