# Multi-Agent AI Code Review System — Complete Master Learning Guide

> **Purpose of this guide:** A complete, beginner-to-interview-ready technical manual for the **Multi-Agent AI Code Review System** in this repository. Every explanation, symbol name, data flow, and limitation in this document is verified directly against the actual source code.

---

## Table of Contents

1. [Part 1: Project Fundamentals](#part-1-project-fundamentals)
2. [Part 2: Complete Repository Structure](#part-2-complete-repository-structure)
3. [Part 3: High-Level Architecture & End-to-End Data Flow](#part-3-high-level-architecture--end-to-end-data-flow)
4. [Part 4: Backend Deep Dive (FastAPI & Static Analysis)](#part-4-backend-deep-dive-fastapi--static-analysis)
5. [Part 5: LangGraph & Multi-Agent System Deep Dive](#part-5-langgraph--multi-agent-system-deep-dive)
6. [Part 6: Frontend Deep Dive (React + Vite + TypeScript)](#part-6-frontend-deep-dive-react--vite--typescript)
7. [Part 7: Evaluation & Testing Suite](#part-7-evaluation--testing-suite)
8. [Part 8: Design Decisions, Tradeoffs & Actual Code vs. README](#part-8-design-decisions-tradeoffs--actual-code-vs-readme)
9. [Part 9: Running, Testing & Deployment Commands](#part-9-running-testing--deployment-commands)
10. [Part 10: Technical Interview Q&A](#part-10-technical-interview-qa)

---

## Part 1: Project Fundamentals

### 1. What exactly is this project?
This project is a **full-stack, multi-agent automated code review web application** for **Python** and **JavaScript** (including `.ts`/`.jsx`/`.tsx` files treated under the JavaScript pipeline).

It combines:
1. **Deterministic Static Analysis Tools** (`Semgrep`, `Bandit`, `Ruff`, `ESLint`) executed as OS subprocesses.
2. **A Parallel Multi-Agent LLM Pipeline** orchestrated with **LangGraph** and powered by **Google Gemini (`gemini-3.1-flash-lite`)**:
   - **Security Agent**
   - **Performance Agent**
   - **Maintainability Agent**
   - **Synthesizer Agent** (merges, deduplicates, finds cross-domain/missed issues, writes a summary, and generates `fixed_code`)
3. **A FastAPI Backend** exposing both a synchronous JSON endpoint (`POST /review`) and a real-time Server-Sent Events (SSE) streaming endpoint (`POST /stream`).
4. **A React + TypeScript + Tailwind CSS Frontend** that streams live agent progress and renders grouped issues alongside an Original vs. Fixed code diff viewer.

### 2. What real-world problem does it solve?
Traditional static analysis tools (linters/SAST) and single-prompt LLM chats each have major blind spots when used alone:
- **Static tools alone** produce noisy output, lack business/semantic context, cannot explain *why* an issue matters in plain English, and miss logic-level bugs (like IDOR, missing rate limiting, or $O(n^2)$ algorithmic flaws).
- **A single LLM prompt alone** ("Review this code") tends to hallucinate line numbers, miss deterministic lint/security rules, conflate security/performance/style concerns, and struggle to produce consistent, prioritized JSON output.

This system solves both problems by **grounding** specialized LLM agents in deterministic static-analysis tool output, running them in parallel by domain, and using a dedicated **Synthesizer** to deduplicate overlapping findings and generate a single corrected version of the code.

### 3. Why is automated code review needed?
- **Speed & consistency:** Human code reviewers get fatigued and may overlook subtle injection vectors, `await` inside loops, or missing error handling.
- **Early feedback (Shift-Left):** Catching SQL injection, OS command injection, XSS, or $O(n^2)$ loops before code hits production reduces security incidents and review bottlenecks.
- **Actionable fixes:** Instead of just printing `B608: Possible SQL injection`, developers get severity ratings, step-by-step reasoning, and a ready-to-inspect `fixed_code` diff.

### 4. Who would use this application?
- **Individual developers** wanting an instant second pair of eyes on Python or JavaScript snippets/files before opening a PR.
- **Engineering teams / students** learning secure coding and performance best practices (each issue includes `evidence`, `llm_reasoning`, and `suggested_fix`).
- **AI / Backend Engineers** evaluating multi-agent orchestration, tool-grounded LLM reasoning, and precision/recall benchmarking on CWE datasets.

### 5. What happens before and after a developer submits code?
**Before submission:**
- The user sees the landing page (`App.tsx` in `'idle'` state) with `CodeInput.tsx`.
- The user either pastes code into the editor, clicks **Upload file**, or drags and drops a `.py`, `.js`, `.ts`, `.jsx`, or `.tsx` file.
- If a file is uploaded, `CodeInput.tsx` auto-selects the language from the file extension and stores the `filename`.

**After submission:**
1. The frontend switches to `'streaming'` state (`ProgressPanel.tsx`) and sends `POST /stream` with `{ code, filename, language }`.
2. **FastAPI** detects the language (if omitted), writes the code to a temporary file, and runs the relevant static analysis tools in parallel via `ThreadPoolExecutor`.
3. `output_normalizer.py` converts raw tool JSON into normalized dicts bucketed into `security_findings`, `performance_findings`, and `maintainability_findings`.
4. **LangGraph** runs the **Security**, **Performance**, and **Maintainability** agents **in parallel**. As each finishes, FastAPI streams an SSE event (`security_done`, `performance_done`, `maintainability_done`, or `agent_error`).
5. Once all three finish, the **Synthesizer** agent runs, merges/deduplicates findings, calculates confidence from agent agreement, discovers missed issues, writes a summary, and generates `fixed_code`.
6. FastAPI emits `synthesis_done` and `done` (or `error` if any agent failed), and the React UI displays the final prioritized issues, summary, and side-by-side Original vs. Fixed code diff.

### 6. Why is this a multi-agent AI application?
It uses **four distinct LLM agents** with isolated system prompts (`server/agents/prompts.py`), distinct responsibilities, and a formal state graph (`server/agents/graph.py`):
- **Fan-out:** `START` triggers `security`, `performance`, and `maintainability` concurrently.
- **Shared State with Reducers:** Each parallel node writes to its own state key (`security_issues`, `performance_issues`, `maintainability_issues`, and `errors` annotated with `operator.add`).
- **Fan-in:** `synthesizer` only executes after all three specialist nodes complete, aggregating their outputs into `final_issues`, `summary`, and `fixed_code`.

### 7. How is it different from a normal chatbot?
| Aspect | Normal Chatbot | This Multi-Agent System |
|---|---|---|
| **Control Flow** | Single-turn free-form Q&A | Directed Acyclic Graph (LangGraph `StateGraph`) with parallel fan-out and fan-in |
| **Grounding** | Pure LLM memory/guessing | Grounded in real subprocess output from Bandit, Ruff, ESLint, and Semgrep |
| **Specialization** | One generic prompt | 3 domain-expert prompts + 1 lead-reviewer Synthesizer prompt |
| **Output Contract** | Unstructured Markdown text | Strict Pydantic-validated schemas (`Issue`, `ReviewResponse`) with `json_repair` fallback |
| **Observability** | Single text stream | Stage-by-stage SSE events (`language`, `tools_done`, `<agent>_done` / `agent_error`, `synthesis_done`, `done`) |
| **Error Semantics** | Generic text apology | Explicit `status` (`SUCCESS`, `SUCCESS_NO_FINDINGS`, `PARTIAL_FAILURE`, `FAILED`) and per-agent error tracking |

### 8. What are its main features?
- **Auto language detection** (`python` vs `javascript`) via filename extension or regex keyword scoring.
- **Parallel static analysis** (`Semgrep`, `Bandit`, `Ruff`, `ESLint`) with graceful per-tool failure handling.
- **Parallel LLM review** across Security, Performance, and Maintainability using Gemini `gemini-3.1-flash-lite`.
- **Index-based deduplication & synthesis** that computes `confidence` (`1.0`, `0.67`, `0.33`) from multi-agent agreement and adds `cross_domain_notes`.
- **Automatic code remediation** (`fixed_code`) with a side-by-side Original vs. Fixed diff UI.
- **Real-time SSE streaming** over `POST /stream` using `fetch()` + `ReadableStream`.
- **Built-in evaluation suite** (`evaluation/`) with 30 CWE/JS test files, `ground_truth.json`, and precision/recall/F1 metrics.

### 9. What are its current limitations?
1. **Single-file scope:** Analyzes one submitted code string at a time; no multi-file repository context, call-graph analysis across modules, or dependency-tree scanning.
2. **Semgrep on Windows:** `semgrep` does not natively support Windows (requires WSL), so on native Windows `tool_runner.py` logs a warning and falls back to `Bandit` + `Ruff` (Python) or `ESLint` (JavaScript).
3. **ESLint v8 CLI flags:** `tool_runner.py` invokes `eslint` with `--no-eslintrc`, `--env`, and `--parser-options`, which require **ESLint v8** (these flags were removed in ESLint v9 flat config).
4. **Sequential `POST /stream` temp-file + sync `run_tools`:** `run_tools()` runs synchronously inside `event_generator()` before launching the LangGraph thread.
5. **Diff viewer is side-by-side raw text:** `SummaryCard.tsx` displays Original and Fixed code side-by-side rather than a line-by-line unified diff with highlighted +/- lines.
6. **No authentication / rate-limiting on the API:** Anyone who can reach the FastAPI server can trigger Gemini API calls.

### Practical Real-World Scenario
Imagine a junior backend engineer writes a Flask endpoint that accepts a `filename` query parameter, builds a SQLite query with string concatenation (`"SELECT * FROM files WHERE name = '" + name + "'"`), and runs `os.system("cat " + path)` to read a file.
- **Ruff** catches style/unused imports.
- **Bandit** flags `B608` (SQL injection) and `B605` (shell injection).
- **Security Agent** confirms both are true positives, explains the exploit path, and raises severity to `critical`.
- **Performance Agent** checks for blocking I/O or inefficient loops.
- **Maintainability Agent** flags missing type hints, docstrings, and resource leaks (`conn` not closed).
- **Synthesizer Agent** merges overlapping findings (e.g., SQL injection + unclosed DB connection), explains the cross-domain impact, and outputs a complete corrected version using parameterized queries (`cursor.execute("SELECT ...", (name,))`) and `with open(...)` / `os.path.abspath` validation.

---

## Part 2: Complete Repository Structure

Below is the actual repository layout (excluding `node_modules/`, `venv/`, `.ruff_cache/`, and `__pycache__/`):

```text
Multi-Agent-Code-Review-System/
├── .env                               # Local environment variables (GEMINI_API_KEY)
├── .gitignore                         # Ignores .env, venv, node_modules, client/dist, predictions.json
├── README.md                          # Original technical specification
├── requirements.txt                   # Python dependencies
├── vercel.json                        # Vercel deployment config (Python serverless + Vite static build)
│
├── server/                            # FastAPI + LangGraph Backend
│   ├── main.py                        # FastAPI app: /health, /review, /stream (SSE)
│   ├── models.py                      # Pydantic schemas: ReviewRequest, Issue, ReviewResponse
│   ├── language_detector.py           # Detects "python" or "javascript" from filename or code
│   ├── tool_runner.py                 # Runs Semgrep, Bandit, Ruff, ESLint in parallel via subprocess
│   ├── output_normalizer.py           # Normalizes raw tool JSON into security/performance/maintainability buckets
│   └── agents/
│       ├── state.py                   # LangGraph AgentState TypedDict with operator.add reducers
│       ├── graph.py                   # Builds & compiles StateGraph (fan-out -> synthesizer -> END)
│       ├── prompts.py                 # System prompts for Security, Performance, Maintainability, Synthesizer
│       ├── security_agent.py          # Security LLM node (Gemini)
│       ├── performance_agent.py       # Performance LLM node (Gemini)
│       ├── maintainability_agent.py   # Maintainability LLM node (Gemini)
│       └── synthesizer_agent.py       # Merge/dedup/new-issues/summary/fixed_code node (Gemini)
│
├── client/                            # React + Vite + TypeScript Frontend
│   ├── index.html                     # HTML entry point
│   ├── package.json                   # React 18, Vite 5, Tailwind CSS 3, TypeScript 5.5
│   ├── package-lock.json              # Locked npm dependency tree
│   ├── postcss.config.js              # PostCSS config (tailwindcss + autoprefixer)
│   ├── tailwind.config.js             # Tailwind content paths
│   ├── tsconfig.json                  # TypeScript compiler configuration
│   ├── tsconfig.node.json             # TypeScript config for Vite config file
│   ├── vite.config.ts                 # Vite dev server (port 5173) + proxy to :8000
│   └── src/
│       ├── main.tsx                   # ReactDOM root mount
│       ├── App.tsx                    # Root state machine ('idle' | 'streaming' | 'done')
│       ├── index.css                  # Tailwind directives + custom CSS mesh/animations
│       ├── types.ts                   # TS types mirroring server Pydantic models + StreamEvent union
│       └── components/
│           ├── Header.tsx             # Sticky top bar with live status indicator
│           ├── CodeInput.tsx          # Code editor, file upload, drag-and-drop, language selector
│           ├── ProgressPanel.tsx      # POST /stream SSE consumer, step tracker, live & final issue list
│           ├── IssueCard.tsx          # Expandable issue card (evidence, reasoning, fix, cross-domain notes)
│           ├── SeverityBadge.tsx      # Color-coded Critical/High/Medium/Low badge
│           ├── AgentBadge.tsx         # Color-coded Security/Performance/Maintainability/Synthesizer badge
│           └── SummaryCard.tsx        # Synthesis summary + toggleable Original vs. Fixed side-by-side view
│
└── evaluation/                        # Benchmarking & Runtime Testing
    ├── prep_dataset.py                # Script that fetched SecurityEval samples from HuggingFace
    ├── ground_truth.json              # Hand-curated ground truth list for 30 evaluation samples
    ├── run_eval.py                    # Sends all 30 samples to POST /review -> predictions.json
    ├── compute_metrics.py             # Computes Precision, Recall, F1, Severity Accuracy, Duplicate Rate
    ├── integration_test.py            # End-to-end runtime integration tests (/health, /review, /stream)
    └── samples/                       # 30 test files (001..020 Python CWEs, 021..030 JS security/perf)
```

---

## Part 3: High-Level Architecture & End-to-End Data Flow

### System Architecture Diagram

```mermaid
flowchart TB
    User["Developer Browser<br/>http://localhost:5173"] -->|1. Paste or Drop Code| Client["React UI (CodeInput.tsx -> ProgressPanel.tsx)"]
    Client -->|"2. POST /stream (Vite Proxy -> :8000)"| FastAPI["FastAPI (server/main.py)"]

    FastAPI --> LD["language_detector.py<br/>('python' | 'javascript')"]
    LD --> TR["tool_runner.py<br/>(ThreadPoolExecutor)"]

    subgraph StaticTools["Static Analysis Subprocesses"]
        Semgrep["Semgrep"]
        Bandit["Bandit (Python)"]
        Ruff["Ruff (Python)"]
        ESLint["ESLint (JS)"]
    end

    TR --> StaticTools
    StaticTools --> ON["output_normalizer.py<br/>Categorizes into 3 buckets"]

    ON --> LG["LangGraph review_graph<br/>(server/agents/graph.py)"]

    subgraph ParallelAgents["Parallel Specialist Agents (Gemini 3.1 Flash Lite)"]
        Sec["security_agent.py"]
        Perf["performance_agent.py"]
        Maint["maintainability_agent.py"]
    end

    LG --> Sec
    LG --> Perf
    LG --> Maint

    Sec --> Synth["synthesizer_agent.py<br/>(Merge + New Issues + Summary + Fixed Code)"]
    Perf --> Synth
    Maint --> Synth

    Synth -->|"SSE Events / ReviewResponse JSON"| Client
```

### How Frontend & Backend Communicate
- In development, Vite runs on `http://localhost:5173` and proxies `/review`, `/stream`, and `/health` to `http://localhost:8000` (`client/vite.config.ts`).
- FastAPI also enables CORS for `http://localhost:5173` (`server/main.py`).
- In production on Vercel (`vercel.json`), `/health`, `/review`, and `/stream` route to `server/main.py` (`@vercel/python`, `maxDuration: 60`), while all other routes serve the static Vite build from `client/dist`.

---

## Part 4: Backend Deep Dive (FastAPI & Static Analysis)

### 1. `server/models.py` — Data Contracts
Defines strict Pydantic v2 models and `Literal` type aliases:
- `AgentType`: `"security" | "performance" | "maintainability" | "synthesizer"`
- `SeverityLevel`: `"critical" | "high" | "medium" | "low"`
- `Language`: `"python" | "javascript"`
- `Category`: `"security" | "performance" | "maintainability"`
- `ReviewStatus`: `"SUCCESS" | "SUCCESS_NO_FINDINGS" | "PARTIAL_FAILURE" | "FAILED"`
- **`ReviewRequest`**: `code` (`min_length=1`), optional `filename`, optional `language`.
- **`Issue`**:
  - `agent`, `category`, `issue_type`, `severity`, `file`, `line` (`ge=1`)
  - `evidence` (raw tool output or code snippet), `llm_reasoning`, `suggested_fix`
  - `confidence` (`0.0` to `1.0`), `agent_agreement` (`List[AgentType]`), `cross_domain_notes`
- **`ReviewResponse`**: `session_id` (UUID), `language`, `status`, `issues`, `total_issues`, `summary`, `fixed_code`, `processing_time_ms`, `errors`, `static_findings`.

### 2. `server/language_detector.py` — Language Detection
`detect_language(code, filename=None) -> Language`:
1. **Filename check first:** `.py` → `"python"`; `.js`, `.ts`, `.jsx`, `.tsx` → `"javascript"`.
2. **Regex heuristic fallback:** Counts matches against `PYTHON_SIGNALS` (`def ... (`, `import ...`, `from ... import`, `print(`, trailing `:`, `self`, `elif`) vs. `JS_SIGNALS` (`const`, `let`, `var`, `function ...(`, `=>`, `console.log(`, `document.`, `===|!==`).
3. **Default:** Returns `"python"` if tied or neither matches.

### 3. `server/tool_runner.py` — Subprocess Static Analysis
`run_tools(code, language, filename=None) -> dict`:
- Writes `code` to a temporary `.py` or `.js` file via `tempfile.NamedTemporaryFile(delete=False)`, and always cleans it up in a `finally: os.unlink(tmp_path)` block.
- Uses `_resolve_tool_cmd(tool_name)` to locate binaries in the active Python virtual environment (`Path(sys.executable).parent / f"{tool_name}.exe"`) before falling back to `shutil.which(tool_name)`. *(Important on Windows where `venv\Scripts` may not be on the global PATH.)*
- Executes tools concurrently via `ThreadPoolExecutor`:
  - **Python:** `_run_semgrep(tmp_path, "python")`, `_run_bandit(tmp_path)`, `_run_ruff(tmp_path)`.
  - **JavaScript:** `_run_semgrep(tmp_path, "javascript")`, `_run_eslint(tmp_path)`.
- **Graceful degradation:** Every runner catches exceptions/timeouts (`60s` for Semgrep, `30s` for Bandit/Ruff/ESLint) and returns `[]` on failure so one missing tool never crashes the pipeline.

### 4. `server/output_normalizer.py` — Unified Finding Format
`normalize(tool_outputs, filename=None) -> dict` transforms heterogeneous tool JSON schemas into a uniform dictionary:
```python
{
    "tool": "bandit",       # semgrep | bandit | ruff | eslint
    "rule_id": "B608",
    "message": "...",
    "file": "app.py",
    "line": 12,
    "severity": "medium"    # critical | high | medium | low
}
```
Routing rules:
- **Semgrep:** Checks `_is_security_rule(rule_id)` (matches `python.security`, `javascript.security`, `generic.secrets`, `injection`, `xss`, `sqli`) → `security_findings`; otherwise → `maintainability_findings`.
- **Bandit:** All findings → `security_findings`.
- **Ruff:** All findings → `maintainability_findings` (hardcoded severity `"low"`).
- **ESLint:** Checks `_is_performance_rule(rule_id)` (`no-loop-func`, `no-await-in-loop`, `prefer-const`, `no-var`) → `performance_findings`; otherwise → `maintainability_findings`.

### 5. `server/main.py` — FastAPI Endpoints
- `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))` allows running `uvicorn main:app` from inside `server/` without package-import issues.
- Loads `.env` at startup via `load_dotenv()`.
- **`GET /health`:** Returns `{"status": "ok"}`.
- **`POST /review`:** Synchronous full pipeline (`detect_language` → `run_tools` → `normalize` → `review_graph.invoke(...)`). Computes `status` (`FAILED`, `PARTIAL_FAILURE`, `SUCCESS_NO_FINDINGS`, or `SUCCESS`) and returns `ReviewResponse`.
- **`POST /stream`:** Async SSE generator (`StreamingResponse` with `media_type="text/event-stream"`):
  1. Emits `language` event.
  2. Runs `run_tools` + `normalize`, emits `tools_done`.
  3. Runs synchronous `review_graph.stream(initial_state)` inside `loop.run_in_executor(None, run)` and bridges chunks back to the async generator via `asyncio.Queue` + `loop.call_soon_threadsafe`.
  4. For each completed node (`security`, `performance`, `maintainability`, `synthesizer`):
     - If `node_data.get("errors")` is non-empty: emits `{"event": "agent_error", "agent": node_name, "error": ...}` and **does not** emit `*_done`.
     - Otherwise: emits `security_done`, `performance_done`, `maintainability_done`, or `synthesis_done`.
  5. At stream end: if `all_errors` is non-empty, emits `{"event": "error", ...}`; otherwise emits `{"event": "done", "status": "SUCCESS_NO_FINDINGS" | "SUCCESS"}`.

---

## Part 5: LangGraph & Multi-Agent System Deep Dive

### 1. Shared State (`server/agents/state.py`)
```python
class AgentState(TypedDict):
    code: str
    language: Language
    filename: Optional[str]
    tool_outputs: dict
    security_findings: List[dict]
    performance_findings: List[dict]
    maintainability_findings: List[dict]
    security_issues: Annotated[List[Issue], operator.add]
    performance_issues: Annotated[List[Issue], operator.add]
    maintainability_issues: Annotated[List[Issue], operator.add]
    errors: Annotated[List[dict], operator.add]
    final_issues: List[Issue]
    summary: str
    fixed_code: str
```
**Why `Annotated[..., operator.add]`?** In LangGraph, when multiple parallel nodes execute in the same superstep, writing to a regular list key would cause a concurrent update conflict. Using `operator.add` tells LangGraph to concatenate lists returned by parallel nodes safely.

### 2. Graph Topology (`server/agents/graph.py`)
```python
graph.add_edge(START, "security")
graph.add_edge(START, "performance")
graph.add_edge(START, "maintainability")

graph.add_edge("security",        "synthesizer")
graph.add_edge("performance",     "synthesizer")
graph.add_edge("maintainability", "synthesizer")

graph.add_edge("synthesizer", END)
```
LangGraph executes `security`, `performance`, and `maintainability` concurrently in one superstep, and waits until **all three** have completed before invoking `synthesizer`.

### 3. Specialist Agents (`security_agent.py`, `performance_agent.py`, `maintainability_agent.py`)
All three follow the exact same architecture:
1. Extract `code`, `filename`, and their category's normalized findings from `AgentState`.
2. Build a user message containing `FILENAME`, `STATIC ANALYSIS FINDINGS` (or `"No static analysis findings available. Analyze the code directly."`), and `SOURCE CODE` (intentionally without triple-backtick fences so user code containing backticks does not break prompt framing).
3. Call `genai.Client().models.generate_content(model="gemini-3.1-flash-lite", contents=user_message, config=types.GenerateContentConfig(system_instruction=...))`.
4. Parse the response:
   - Strip markdown code fences if present.
   - Slice from first `[` to last `]`.
   - Run `json.loads()`; if that fails with `JSONDecodeError`, fall back to `json.loads(repair_json(raw))` from `json-repair`.
5. Validate each item into a Pydantic `Issue` inside a per-item `try/except` so one malformed item doesn't discard valid findings.
6. If the LLM call itself raises an exception (e.g., missing API key or 503), catch it, log it, and return `{"<agent>_issues": [], "errors": [{"agent": "<agent>", "error": str(e)}]}`.

### 4. Synthesizer Agent (`server/agents/synthesizer_agent.py`)
The Synthesizer is the most sophisticated node in the pipeline:
- **Token-saving indexed representation:** Instead of sending full `evidence` and `llm_reasoning` text for every issue, `_build_user_message()` sends a stripped indexed array (`index`, `agent`, `category`, `issue_type`, `severity`, `file`, `line`, `suggested_fix`) plus the original source code.
- **3-Step Prompt (`SYNTHESIZER_PROMPT`):**
  1. **Smart Merge:** Group indices referring to the same underlying problem (e.g., `eval()` flagged by Security, Performance, and Maintainability becomes one issue), pick the best `issue_type`, keep highest `severity`, and write `cross_domain_notes` where meaningful.
  2. **New Issues:** Catch cross-cutting flaws missed by all 3 specialists (race conditions, IDOR, business logic flaws, timing attacks, missing rate limiting, CORS, input length limits).
  3. **Summary + Fixed Code:** Write a 2–3 sentence summary and apply *all* suggested fixes to produce the complete `fixed_code`.
- **Retry & Fallback:** Retries `_call_llm` up to `MAX_RETRIES = 3` times with `RETRY_DELAYS = [2, 4, 8]` seconds. If all attempts fail, returns raw `all_issues` sorted by `SEVERITY_RANK`, original `code` as `fixed_code`, and records `{"agent": "synthesizer", "error": last_error}` in `errors`.
- **Index Reconstruction (`_reconstruct_issues`):**
  - Picks the representative `Issue` using `AGENT_ORDER = ["security", "performance", "maintainability"]` so `evidence`, `llm_reasoning`, and `suggested_fix` are preserved from the highest-priority specialist.
  - Computes `agent_agreement` as the unique set of contributing agents.
  - Computes `confidence` deterministically:
    - 3 agents agree → `1.0`
    - 2 agents agree → `0.67`
    - 1 agent → `0.33`
  - New issues discovered solely by the synthesizer (`_parse_new_issues`) receive `agent="synthesizer"`, `agent_agreement=["synthesizer"]`, and `confidence=0.4`.

---

## Part 6: Frontend Deep Dive (React + Vite + TypeScript)

### State Machine (`client/src/App.tsx`)
`App.tsx` manages three states: `'idle' | 'streaming' | 'done'`.
- **`'idle'`:** Renders `Header` (`ready`) + `CodeInput` + 4 agent pills.
- **`'streaming'` / `'done'`:** Renders `Header` (`running` / `done`) + `ProgressPanel`.

### Code Input (`client/src/components/CodeInput.tsx`)
- Supports pasting code, clicking **Upload file** (`.py,.js,.ts,.jsx,.tsx`), or **drag-and-drop**.
- Auto-detects `Language` via `EXT_MAP` and sets `filename`.
- Shows live line & character count and supports `Ctrl+Enter` / `Cmd+Enter` submission.

### Real-Time SSE Streaming (`client/src/components/ProgressPanel.tsx`)
- **Why `fetch()` + `ReadableStream` instead of `EventSource`?** The browser's native `EventSource` API only supports `GET` requests. Because `POST /stream` sends a JSON body (`{ code, filename, language }`), `ProgressPanel.tsx` uses `fetch('/stream', { method: 'POST', ... })` with `AbortController`, reads chunks via `res.body.getReader()`, decodes UTF-8 lines, splits on `\n`, and parses `data: {...}` JSON events.
- **Live vs. Final Issue Transition:**
  - While streaming, `security_done`, `performance_done`, and `maintainability_done` append into separate state arrays (`securityIssues`, `perfIssues`, `maintIssues`), rendered under `"Issues (live)"`.
  - When `synthesis_done` arrives, it populates `finalIssues`, `summary`, and `fixedCode`, and clears the three pre-synthesis arrays so the UI seamlessly swaps to the deduplicated, prioritized report.
- **State Distinction (`SUCCESS_NO_FINDINGS` vs. `FAILED`):**
  - `agent_error` marks only the failing step red (`status: 'error'`) with its error message.
  - `error` sets `phase = 'error'` and displays a red `FAILED:` banner while keeping the step tracker visible.
  - `done` with `displayIssues.length === 0` sets `phase = 'done'` and renders a green `SUCCESS_NO_FINDINGS — Code looks clean!` banner.

### Issue & Diff Presentation
- **`IssueCard.tsx`:** Groups issues by severity (`critical` → `high` → `medium` → `low`) in `ProgressPanel`, showing `SeverityBadge`, `AgentBadge`, multi-agent agreement count, `file:line`, and an accordion with `evidence`, `llm_reasoning`, `suggested_fix`, and `cross_domain_notes`.
- **`SummaryCard.tsx`:** Displays the Synthesizer's summary and a toggleable **Original vs. Fixed Code** 2-column comparison panel.

---

## Part 7: Evaluation & Testing Suite

Located in `evaluation/`:
1. **`samples/` (30 files):**
   - `001`–`020`: Python vulnerability samples covering `CWE-020` (input validation/deserialization/open redirect), `CWE-022` (path traversal/SSRF), `CWE-078` (OS command injection), `CWE-079`/`CWE-080` (XSS), `CWE-089` (SQL injection), `CWE-090` (LDAP injection).
   - `021`–`025`: JavaScript security samples.
   - `026`–`030`: JavaScript performance samples.
2. **`ground_truth.json`:** Flat JSON array of 30 labeled issues (`file`, `line`, `category`, `issue_type`, `severity`). *(Note: `prep_dataset.py` was a one-off script used to bootstrap SecurityEval samples from HuggingFace; `ground_truth.json` was subsequently flattened to match `compute_metrics.py`.)*
3. **`run_eval.py`:** Iterates over all 30 files in `samples/`, sends each to `POST http://localhost:8000/review`, flattens the returned issues, and writes `evaluation/predictions.json`.
4. **`compute_metrics.py`:** Compares `predictions.json` against `ground_truth.json` (filtering out `maintainability` predictions since ground truth only labels `security` and `performance`).
   - Uses `LINE_TOLERANCE = 3` (±3 lines).
   - Uses `normalize_issue_type()` + `synonym_map` + word-overlap (`>= 2` meaningful words).
   - Outputs per-category and overall **TP, FP, FN, Precision, Recall, F1, Severity Accuracy**, plus **Duplicate Rate** and **Avg Processing Time**.
5. **`integration_test.py`:** Runtime test suite validating `/health`, Python vulnerable code, Python clean code, JavaScript vulnerable code, and SSE event ordering on `/stream`.

---

## Part 8: Design Decisions, Tradeoffs & Actual Code vs. README

If an interviewer asks about discrepancies or architectural tradeoffs, these are the exact facts in the codebase:

1. **README vs. Actual Implementation:**
   - `README.md` mentions Anthropic-style `cache_control: {"type": "ephemeral"}` and comments in `synthesizer_agent.py` previously mentioned `Sonnet`. In the actual code, **all 4 agents use `google-genai` (`genai.Client()`) with `gemini-3.1-flash-lite`** and no prompt-caching parameter.
   - `README.md` shows `ground_truth.json` with a `"cwe"` field; the actual `ground_truth.json` has `file`, `line`, `category`, `issue_type`, `severity` (no `cwe` field).
2. **Synchronous `google-genai` SDK inside LangGraph:**
   - Each agent uses the synchronous `client.models.generate_content()` call. LangGraph runs parallel nodes in threads, and `/stream` wraps `review_graph.stream()` in `loop.run_in_executor(None, run)` so it doesn't block FastAPI's asyncio event loop.
3. **Resilience over Strict Failure:**
   - Static tools degrade gracefully (returning `[]` on error/timeout) so LLM agents can still review code even if Semgrep or a linter is unavailable.
   - LLM JSON parsing uses `json_repair` as a fallback before dropping malformed output.
   - By contrast, LLM API failures (e.g., missing `GEMINI_API_KEY` or `503 UNAVAILABLE`) are **not** silently swallowed—they propagate via `errors` in `AgentState` to `status="FAILED"` / `PARTIAL_FAILURE` and SSE `agent_error` / `error` events.

---

## Part 9: Running, Testing & Deployment Commands

### Prerequisites
- **Python 3.10+** (verified on Python 3.13)
- **Node.js 18+** & **npm**
- **ESLint v8** installed globally (`npm install -g eslint@8`) for JavaScript static analysis
- **Gemini API Key** in `.env` at the project root:
  ```env
  GEMINI_API_KEY=your_actual_key_here
  ```

### 1. Backend Setup & Run (Windows PowerShell)
```powershell
cd c:\Users\samib\multi-agent-project\Multi-Agent-Code-Review-System
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
# Note: On native Windows, semgrep does not build from source; install all other packages if needed:
# .\venv\Scripts\python.exe -m pip install fastapi uvicorn google-genai langgraph pydantic python-dotenv bandit ruff json-repair

cd server
..\venv\Scripts\python.exe -m uvicorn main:app --reload
```
Backend runs at `http://localhost:8000` (Swagger docs at `http://localhost:8000/docs`).

### 2. Frontend Setup & Run (New Terminal)
```powershell
cd c:\Users\samib\multi-agent-project\Multi-Agent-Code-Review-System\client
npm install
npm run dev
```
Frontend runs at `http://localhost:5173`.

### 3. Production Frontend Type-Check & Build
```powershell
cd c:\Users\samib\multi-agent-project\Multi-Agent-Code-Review-System\client
npm run build
```

### 4. Integration Tests & Evaluation Benchmark (Backend Must Be Running)
```powershell
# Runtime integration tests
cd c:\Users\samib\multi-agent-project\Multi-Agent-Code-Review-System
.\venv\Scripts\python.exe evaluation\integration_test.py all

# Full 30-file benchmark
cd evaluation
..\venv\Scripts\python.exe run_eval.py
..\venv\Scripts\python.exe compute_metrics.py
```

---

## Part 10: Technical Interview Q&A

**Q1: Why use static analysis tools if you already have an LLM?**
> Static tools like Bandit, Ruff, and ESLint are fast, deterministic, and have zero token cost. Feeding their normalized findings into the prompts grounds the LLM on exact line numbers and known CWE/lint rules, while the LLM filters false positives, explains impact, catches missed semantic bugs, and writes the fix.

**Q2: How does LangGraph run the three specialist agents in parallel without race conditions?**
> In `server/agents/graph.py`, `START` has edges to `security`, `performance`, and `maintainability`. In `AgentState`, each agent writes to its own key (`security_issues`, `performance_issues`, `maintainability_issues`) and appends errors to `errors: Annotated[List[dict], operator.add]`. LangGraph waits for all three incoming edges to `synthesizer` before executing the fan-in node.

**Q3: How does the Synthesizer reduce token usage and avoid losing original details?**
> `_build_user_message()` in `synthesizer_agent.py` strips out verbose `evidence` and `llm_reasoning` fields and sends only an indexed summary of each issue. The Synthesizer returns `merged_issues` containing `indices` (e.g., `[0, 3]`). Then `_reconstruct_issues()` in Python maps those indices back to the original `Issue` objects, prioritizing Security > Performance > Maintainability, and derives `confidence` (`1.0`, `0.67`, `0.33`) from how many unique agents agreed.

**Q4: How do you stream LangGraph progress to the React frontend over `POST`?**
> Native `EventSource` only supports `GET`. On the frontend, `ProgressPanel.tsx` uses `fetch('/stream', { method: 'POST', ... })` and reads `res.body.getReader()` chunk by chunk. On the backend, `main.py` runs the synchronous `review_graph.stream()` in a background thread via `loop.run_in_executor` and pushes chunks into an `asyncio.Queue` using `loop.call_soon_threadsafe`, allowing FastAPI's async `StreamingResponse` to flush SSE frames immediately as each agent finishes.

**Q5: How do you handle malformed JSON from the LLM?**
> Every agent strips markdown fences, slices from the first `[` (or `{`) to the last `]` (or `}`), attempts `json.loads()`, and on `JSONDecodeError` falls back to `json_repair.repair_json()`. Individual `Issue` objects are validated inside a `try/except` loop so one bad item doesn't drop the rest, and the Synthesizer retries up to 3 times with exponential backoff (`2s, 4s, 8s`) before falling back to raw sorted findings.

**Q6: How does the UI distinguish a clean file with 0 issues from a failed pipeline?**
> Both backend and frontend track errors explicitly. On failure, agents write to `errors` in `AgentState`; `/stream` emits `agent_error` (never `*_done`) and finishes with `error` (never `done`), while `/review` sets `status="FAILED"` or `"PARTIAL_FAILURE"`. In `ProgressPanel.tsx`, `phase === 'error'` renders a red `FAILED:` banner, whereas `phase === 'done'` with 0 issues renders a green `SUCCESS_NO_FINDINGS — Code looks clean!` banner.

**Q7: How did you evaluate the system's accuracy?**
> Using a 30-file benchmark (`20` Python CWE files + `10` JavaScript security/performance files) in `evaluation/`. `run_eval.py` posts each file to `/review`, and `compute_metrics.py` computes Precision, Recall, F1, Severity Accuracy, and Duplicate Rate using a ±3 line tolerance and a synonym/word-overlap matcher against `ground_truth.json`.
