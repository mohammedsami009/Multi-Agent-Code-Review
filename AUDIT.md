# Multi-Agent Code Review System — Technical Audit (`AUDIT.md`)

> **Scope:** Based strictly on static code inspection (Phase 1), mocked unit/integration tests in `tests/audit/test_audit_behavior.py` (Phase 2), and static-tools-only evaluation on 32 labelled samples in `tests/audit/eval_labels.json` (Phase 3). No application code was modified.

---

## Phase 1 — Interview Answers (With File & Line References)

### 1. How does the Synthesizer resolve conflicting findings between agents?
**Short answer:** Deterministic conflict resolution between opposite recommendations is **NOT IMPLEMENTED** in code; conflict resolution is delegated entirely to the LLM prompt (`SYNTHESIZER_PROMPT` in `server/agents/prompts.py:L138-145`), and Python reconstruction (`_reconstruct_issues` in `server/agents/synthesizer_agent.py:L96-144`) breaks ties purely by a fixed agent-priority list.

- **Prompt-level merging:** `SYNTHESIZER_PROMPT` (`server/agents/prompts.py:L138-145`) instructs the LLM to group issues referring to the same underlying problem, pick the most descriptive `issue_type`, keep the highest `severity`, and optionally add `cross_domain_notes`.
- **Code-level tie-breaking:** `_reconstruct_issues` (`server/agents/synthesizer_agent.py:L110-138`) selects a single representative `Issue` from each merged `indices` group using `AGENT_ORDER = ["security", "performance", "maintainability"]` (`server/agents/synthesizer_agent.py:L17`). It takes `file`, `line`, `evidence`, `llm_reasoning`, and `suggested_fix` from the highest-priority agent in that group and silently drops the other agents' `suggested_fix` and `llm_reasoning`—even if two agents gave opposite advice.

### 2. How are duplicate findings detected and merged (exact match, line overlap, semantic similarity, or only an LLM prompt)?
**Short answer:** **Only an LLM prompt.** Exact-match, line-overlap, and embedding/semantic-similarity deduplication in Python are **NOT IMPLEMENTED**.

- `_build_user_message` (`server/agents/synthesizer_agent.py:L67-93`) builds an indexed JSON array (`index`, `agent`, `category`, `issue_type`, `severity`, `file`, `line`, `suggested_fix`) from `security_issues + performance_issues + maintainability_issues` (`L24-28`) and asks Gemini (`SYNTHESIZER_PROMPT`, `server/agents/prompts.py:L138-145`) to return `merged_issues` containing `indices` arrays.
- `_reconstruct_issues` (`server/agents/synthesizer_agent.py:L99-123`) only validates that indices are in range (`0 <= i < len(all_issues)`), derives `agent_agreement` (`L118`), and computes `confidence` (`1.0` for 3 unique agents, `0.67` for 2, `0.33` for 1, `L122`).

### 3. How is an AI-generated finding checked for correctness?
**Short answer:** **Schema-level validation only; semantic/factual verification is NOT IMPLEMENTED.**

- **Schema validation:** Each specialist agent (`server/agents/security_agent.py:L91-104`, `performance_agent.py:L89-102`, `maintainability_agent.py:L88-101`) and `synthesizer_agent.py:L125-138, L151-164` instantiates the Pydantic `Issue` model (`server/models.py:L21-33`), which enforces `Literal` enums for `agent`, `category`, `severity`, `line >= 1`, and `0.0 <= confidence <= 1.0`.
- **What is NOT checked:** There is no check that `line <= total_lines_in_code`, no check that `evidence` actually appears in the submitted `code` or `tool_outputs`, and no check that `fixed_code` is syntactically valid or passes static analysis.

### 4. What happens if one agent times out, hits a rate limit, returns invalid output or crashes? Do the others still finish?
**Short answer:** **Yes, the other specialist agents and Synthesizer still finish**, because each agent catches `Exception` around its LLM call. However, **invalid non-JSON output is silently treated as 0 issues** instead of an error.

- **Parallel isolation:** `review_graph` (`server/agents/graph.py:L19-26`) fans out from `START` to `security`, `performance`, and `maintainability` and fans in to `synthesizer`.
- **Timeout / Rate limit / SDK crash in a specialist agent:**
  - `security_agent.py:L21-27`, `performance_agent.py:L20-26`, and `maintainability_agent.py:L19-25` catch `Exception`, log it, and return `{"<agent>_issues": [], "errors": [{"agent": "<agent>", "error": str(e)}]}`.
  - Other agents still complete and `synthesizer_agent` still runs.
  - In `/stream` (`server/main.py:L187-194`), a node with `errors` emits `agent_error` (not `*_done`), and the stream ends with `event: error` (`L213-215`). In `/review` (`L97-105`), `status` becomes `"PARTIAL_FAILURE"` or `"FAILED"`.
- **Invalid output (non-JSON / malformed JSON):**
  - If no `[`..`]` is found (`security_agent.py:L71-73`, `performance_agent.py:L70-72`, `maintainability_agent.py:L69-71`), or if `json_repair` fails (`L84-86` in `security_agent.py`), `_call_llm` returns `[]` **without** adding an entry to `state["errors"]`.
  - **Bug in `maintainability_agent.py:L79`:** `maintainability_agent.py` calls `repair_json(raw)` on `JSONDecodeError`, but never imports `repair_json` (missing from `L1-8`). That raises `NameError`, which is silently caught by `except Exception:` at `L81` and returns `[]` with no error in `state["errors"]`.
- **Synthesizer failure:** `synthesizer_agent.py:L33-49` retries up to `MAX_RETRIES = 3` times (`RETRY_DELAYS = [2, 4, 8]`). If all fail, it falls back to `sorted(all_issues)` by `SEVERITY_RANK`, returns original `code` as `fixed_code`, and records `{"agent": "synthesizer", "error": last_error}` in `errors`.

### 5. Are false positives measured? How?
**Short answer:** **Partially—offline in `evaluation/compute_metrics.py`, NOT at runtime, and NOT on clean samples.**

- **Offline benchmark (`evaluation/compute_metrics.py:L141-215`):** `compute_matches()` compares `evaluation/predictions.json` against `evaluation/ground_truth.json` (30 vulnerable samples, 0 clean samples). Any predicted `security` or `performance` issue that does not match a ground-truth entry within `LINE_TOLERANCE = 3` (`L8`) and `issue_type_matches()` (`L101-118`) is counted as a **False Positive (`fp`)**, yielding `Precision = TP / (TP + FP)` (`L199, L248`).
- **Caveats in `compute_metrics.py`:**
  - `maintainability` predictions are stripped before scoring (`L235`: `predictions = [p for p in predictions if p["category"] != "maintainability"]`), so maintainability false positives are never measured.
  - `evaluation/ground_truth.json` contains **zero clean samples**, so false-positive rate on clean code is not measured in the existing evaluation suite.
  - Runtime feedback / user-dismissed FP tracking is **NOT IMPLEMENTED**.

---

## Phase 2 — Test Results (`tests/audit/test_audit_behavior.py`)

Command run: `.\venv\Scripts\python.exe -m unittest discover -s tests/audit -v`  
Result: **9/9 tests passed (0.062s)** with mocked `genai.Client`.

| Test | Scenario | Observed Result |
|---|---|---|
| `test_same_bug_reported_by_two_agents` | Security + Performance flag `eval()` on line 1 | Merged into 1 issue; `agent_agreement={"security", "performance"}`, `confidence=0.67`, fix taken from Security. |
| `test_two_different_bugs_on_same_line` | SQLi + Line-too-long on line 10 | Preserved as 2 separate issues on line 10 when Synthesizer keeps distinct `indices`. |
| `test_two_agents_giving_opposite_advice` | Security says validate/copy; Performance says skip validation | `_reconstruct_issues` blindly picks Security's fix via `AGENT_ORDER`; Performance's opposite advice is silently dropped. |
| `test_agent_timeout_others_still_finish` | `TimeoutError` on `security_agent` | `performance` & `maintainability` finish; `synthesizer` produces 2 issues; `errors` records `security` timeout. |
| `test_agent_rate_limit_others_still_finish` | `429 RESOURCE_EXHAUSTED` on `security_agent` | `performance` & `maintainability` finish; `synthesizer` produces 2 issues; `errors` records `security` 429. |
| `test_agent_crash_others_still_finish` | `ValueError` SDK crash on `security_agent` | `performance` & `maintainability` finish; `synthesizer` produces 2 issues; `errors` records `security` crash. |
| `test_agent_invalid_non_json_output_silently_returns_empty` | `security_agent` returns plain prose (no `[`..`]`) | **Silent failure confirmed:** returns `[]` and `state["errors"]` remains `[]`. |
| `test_maintainability_malformed_json_triggers_missing_repair_json_import` | `maintainability_agent` receives malformed JSON | **Bug confirmed:** `repair_json` is not imported, raising `NameError`, which is silently swallowed by inner `except Exception:` (`errors == []`). |
| `test_synthesizer_retry_exhaustion_falls_back_to_raw_issues` | `synthesizer_agent` fails all 3 attempts | Retries 3 times (sleeps 2s, 4s), falls back to sorted raw issues, records `synthesizer` error. |

---

## Phase 3 — Evaluation Dataset & Baseline (Static Tools Alone)

- Created **32 labelled samples** in `tests/audit/eval_labels.json`:
  - **12** vulnerable Python samples (`SQLi`, `OS Command Injection`, `eval()`, `pickle`, `yaml.load`, hardcoded secret, MD5, `subprocess shell=True`, path traversal, $O(n^2)$ loop, unused import, bare `except`)
  - **10** vulnerable JavaScript samples (`eval()`, `innerHTML` XSS, `child_process.exec`, `await` in loop, `new Function`, $O(n^2)$ loop, `var`/`==`, unused var, hardcoded secret, string concat in loop)
  - **10** clean samples (**5 Python, 5 JavaScript**) with `expected_issues: []`
- **Static tools alone (`--static-only`, 0 Gemini calls):**
  - `TP = 5`, `FP = 11`, `FN = 17`, `clean_sample_fps = 0`, **Precision = `0.3125`**, **Recall = `0.2273`**
  - *Note:* In this run, `Semgrep` failed (`[WinError 2]` on native Windows) and `Bandit` timed out after 30s on the Python temp files; `Ruff` and `ESLint` executed normally.
- **Full system (3 runs with real Gemini API):** **Pending your label verification and explicit approval to make real Gemini API calls.**

---

## Top 3 Gaps & Smallest Fix for Each

1. **Missing `repair_json` import in `server/agents/maintainability_agent.py`**
   - **Gap:** Line 79 calls `repair_json(raw)` on `JSONDecodeError`, but `repair_json` is never imported (`L1-8`), causing a `NameError` that is silently swallowed at `L81`.
   - **Smallest fix:** Add `from json_repair import repair_json` to `server/agents/maintainability_agent.py` imports.

2. **Silent swallowing of invalid/unparseable LLM JSON in specialist agents**
   - **Gap:** When an agent returns non-JSON prose or unrepairable JSON (`security_agent.py:L71-86`, `performance_agent.py:L70-84`, `maintainability_agent.py:L69-83`), it returns `[]` without recording anything in `state["errors"]`, making an LLM parse failure indistinguishable from `SUCCESS_NO_FINDINGS`.
   - **Smallest fix:** Raise a `ValueError` in `_call_llm` when JSON extraction or `repair_json` fails so the outer `except Exception as e:` records it in `state["errors"]`.

3. **No line-bounds/grounding check and silent dropping of conflicting fixes in `synthesizer_agent.py`**
   - **Gap:** `Issue` line numbers are only checked for `>= 1` (`server/models.py:L27`), not `<= len(code.splitlines())`, and `_reconstruct_issues` (`synthesizer_agent.py:L110-138`) drops alternative `suggested_fix` text when merging conflicting agents via `AGENT_ORDER`.
   - **Smallest fix:** Clamp/flag out-of-range lines against `len(code.splitlines())` and append non-selected agents' distinct `suggested_fix` notes into `cross_domain_notes` when `len(valid) > 1`.
