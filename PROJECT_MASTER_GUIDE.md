# Multi-Agent AI Code Review System

## A visual, beginner-friendly project guide

> **What this guide is based on:** The repository guide you pasted in
> the chat. The implementation details below reflect that document;
> verify exact behavior against the source files before using them as
> interview claims.

------------------------------------------------------------------------

## 1. The project in one sentence

A developer submits code; static-analysis tools detect known patterns,
three AI agents review the code from different perspectives, and a
Synthesizer combines their findings into one report with suggested
fixes.

## 2. The whole system at a glance

``` mermaid
flowchart TD
    U[Developer] --> UI[React frontend]
    UI --> API[FastAPI backend]
    API --> LANG[Detect language]
    LANG --> TOOLS[Run static-analysis tools]
    TOOLS --> NORM[Normalize findings]
    NORM --> GRAPH[LangGraph]
    GRAPH --> SEC[Security agent]
    GRAPH --> PERF[Performance agent]
    GRAPH --> MAINT[Maintainability agent]
    SEC --> SYN[Synthesizer]
    PERF --> SYN
    MAINT --> SYN
    SYN --> RESULT[Final review report + fixed code]
    RESULT --> UI
```

**Remember:** React collects and displays. FastAPI coordinates the
request. Static tools inspect known rules. LangGraph coordinates the AI
agents. The Synthesizer creates the combined result.

## 3. What happens when you click Analyze?

``` mermaid
sequenceDiagram
    actor User
    participant React
    participant API as FastAPI
    participant Tools as Static tools
    participant Graph as LangGraph
    participant Agents as 3 specialist agents
    participant Synth as Synthesizer

    User->>React: Submit code
    React->>API: POST /stream
    API->>API: Detect language
    API->>Tools: Run relevant tools
    Tools-->>API: Raw findings
    API->>API: Normalize findings
    API->>Graph: Start review graph
    par Specialist reviews
        Graph->>Agents: Security review
        Graph->>Agents: Performance review
        Graph->>Agents: Maintainability review
    end
    Agents-->>Graph: Their findings
    Graph->>Synth: Combine after all 3 finish
    Synth-->>Graph: Final issues, summary, fixed code
    Graph-->>API: Node updates
    API-->>React: SSE progress and final events
    React-->>User: Display report
```

### The sequence in plain English

1.  **React** sends the code, filename and selected language.
2.  **FastAPI** validates the request and determines the language if
    needed.
3.  **Tool runner** writes the submitted code to a temporary file and
    runs the applicable static tools.
4.  **Normalizer** converts different tool outputs into a common finding
    format.
5.  **LangGraph** starts the three specialist agents in parallel.
6.  **Synthesizer** waits for all three agents, combines their results
    and prepares the final response.
7.  **FastAPI** sends progress and result events to React using SSE.
8.  **React** displays the issues, summary and original/fixed code.

------------------------------------------------------------------------

## 4. Static analysis: the first review stage

Static analysis means checking source code without running the
application.

  Tool      Main role in this project
  --------- ----------------------------------------------------
  Semgrep   Pattern-based code and security checks
  Bandit    Python security checks
  Ruff      Python linting and code-quality checks
  ESLint    JavaScript/TypeScript linting and configured rules

The project runs relevant tools concurrently using `ThreadPoolExecutor`.

``` mermaid
flowchart TD
    C[Submitted code] --> T{Language?}
    T -->|Python| P[Semgrep + Bandit + Ruff]
    T -->|JavaScript| J[Semgrep + ESLint]
    P --> O[Raw tool outputs]
    J --> O
    O --> N[Output normalizer]
    N --> S[security_findings]
    N --> PF[performance_findings]
    N --> M[maintainability_findings]
```

**Why normalize?** Each tool returns data in its own format. The AI
pipeline needs a consistent structure, such as:

``` json
{
  "tool": "bandit",
  "rule_id": "B605",
  "message": "Possible shell command execution",
  "file": "app.py",
  "line": 5,
  "severity": "medium"
}
```

The normalizer sorts findings into security, performance and
maintainability buckets. This is categorization, not proof that every
finding is correct.

------------------------------------------------------------------------

## 5. The three specialist agents

Think of three reviewers examining the same code, each with a different
responsibility.

``` mermaid
flowchart TD
    CODE[Same source code + relevant static findings]
    CODE --> S[Security agent]
    CODE --> P[Performance agent]
    CODE --> M[Maintainability agent]
    S --> SF[Security issues]
    P --> PF[Performance issues]
    M --> MF[Maintainability issues]
```

  -----------------------------------------------------------------------
  Agent                               What it looks for
  ----------------------------------- -----------------------------------
  Security                            Injection, unsafe input handling,
                                      insecure operations and
                                      vulnerabilities

  Performance                         Inefficient algorithms, unnecessary
                                      work and performance bottlenecks

  Maintainability                     Readability, structure, code
                                      quality and maintainability
                                      problems
  -----------------------------------------------------------------------

Each specialist uses a domain-specific prompt and calls Gemini. It
returns structured issues for its category.

### Example

``` python
import os

def run_command():
    user_input = input("Enter command: ")
    os.system(user_input)

run_command()
```

-   **Security agent:** Should investigate whether user-controlled input
    reaches shell execution.
-   **Performance agent:** Reviews for performance problems; it may find
    none.
-   **Maintainability agent:** Reviews code quality and maintainability;
    it may find none.

An agent returning zero findings does not mean the entire application is
secure or perfect. It only means that agent returned no findings for
that review.

------------------------------------------------------------------------

## 6. LangGraph: how the agents are coordinated

LangGraph is the workflow controller. It decides which agent runs and
when the next stage can start.

``` mermaid
flowchart TD
    START((START)) --> SEC[Security]
    START --> PERF[Performance]
    START --> MAIN[Maintainability]
    SEC --> SYN[Synthesizer]
    PERF --> SYN
    MAIN --> SYN
    SYN --> END((END))
```

### Key terms

-   **State:** Shared data passed through the graph, including code,
    language, findings, errors and final output.
-   **Node:** A function that performs one task, such as a specialist
    review.
-   **Edge:** A connection that determines what runs next.
-   **Fan-out:** One starting point branches to multiple agents.
-   **Fan-in:** Multiple agent results converge at the Synthesizer.
-   **Reducer:** Defines how updates to a shared state field are
    combined.

In this project, the specialist agents write to separate issue fields.
The `errors` list uses `operator.add` so updates are appended.

**Important:** Parallel means the three specialist tasks can run in the
same graph superstep. The Synthesizer runs after all three have
completed.

------------------------------------------------------------------------

## 7. The Synthesizer: turning separate reviews into one report

The Synthesizer is the final review stage.

``` mermaid
flowchart TD
    A[Security findings] --> D[Collect agent findings]
    B[Performance findings] --> D
    C[Maintainability findings] --> D
    D --> E[Ask Synthesizer to merge and inspect]
    E --> F[Reconstruct merged issues]
    F --> G[Final issues + summary + fixed code]
```

It is responsible for:

1.  Combining findings from the three agents.
2.  Asking the model to identify overlapping reports.
3.  Reconstructing merged issues from the original issue objects.
4.  Recording which agents agreed.
5.  Producing a summary and proposed corrected code.

### Confidence in this implementation

The pasted repository guide describes a deterministic agreement score:

    Number of specialist agents agreeing   Confidence
  -------------------------------------- ------------
                                       1         0.33
                                       2         0.67
                                       3         1.00

Synthesizer-only findings are assigned `0.4` in the described
implementation.

**Do not confuse this with a calibrated probability.** It is an
agreement-based score, not proof that an issue is correct with that
statistical probability.

If synthesis fails, the guide says the fallback is to return the raw
issues, sorted by severity, keep the original code as `fixed_code`, and
record an error.

------------------------------------------------------------------------

## 8. How the backend files fit together

  ------------------------------------------------------------------------------
  File                                       Responsibility
  ------------------------------------------ -----------------------------------
  `server/main.py`                           FastAPI endpoints: `/health`,
                                             `/review`, `/stream`

  `server/models.py`                         Pydantic request, issue and
                                             response schemas

  `server/language_detector.py`              Detects Python or JavaScript

  `server/tool_runner.py`                    Executes static-analysis tools

  `server/output_normalizer.py`              Converts tool output into common
                                             finding buckets

  `server/agents/state.py`                   Defines the LangGraph shared state

  `server/agents/graph.py`                   Connects and compiles the graph

  `server/agents/prompts.py`                 Holds agent instructions

  `server/agents/security_agent.py`          Security specialist node

  `server/agents/performance_agent.py`       Performance specialist node

  `server/agents/maintainability_agent.py`   Maintainability specialist node

  `server/agents/synthesizer_agent.py`       Merges findings and prepares final
                                             output
  ------------------------------------------------------------------------------

### Backend request path

``` text
POST /stream
   |
   v
ReviewRequest validation (Pydantic)
   |
   v
detect_language()
   |
   v
run_tools()
   |
   v
normalize()
   |
   v
review_graph.stream()
   |
   v
SSE events returned to frontend
```

`POST /review` is the non-streaming endpoint described in the repository
guide. It runs the review pipeline and returns a final JSON response.

------------------------------------------------------------------------

## 9. How the frontend works

The frontend is the user-facing layer.

``` mermaid
flowchart TD
    APP[App.tsx] --> INPUT[CodeInput.tsx]
    APP --> PROGRESS[ProgressPanel.tsx]
    PROGRESS --> BADGE[AgentBadge.tsx]
    PROGRESS --> ISSUE[IssueCard.tsx]
    ISSUE --> SEV[SeverityBadge.tsx]
    PROGRESS --> SUMMARY[SummaryCard.tsx]
```

  -----------------------------------------------------------------------
  Component                           Purpose
  ----------------------------------- -----------------------------------
  `App.tsx`                           Controls the main UI state: idle,
                                      streaming, done

  `CodeInput.tsx`                     Accepts pasted or uploaded code

  `ProgressPanel.tsx`                 Calls `/stream`, reads events and
                                      updates progress

  `IssueCard.tsx`                     Displays an individual finding

  `SeverityBadge.tsx`                 Shows issue severity

  `AgentBadge.tsx`                    Shows which agent reported an issue

  `SummaryCard.tsx`                   Displays summary and original/fixed
                                      code
  -----------------------------------------------------------------------

### How React receives live updates

The frontend uses `fetch()` with a POST request and reads the response
stream using `ReadableStream`. It parses SSE data events and updates the
UI as progress arrives.

The project uses `POST /stream` with a JSON body. The native browser
`EventSource` API is GET-oriented and does not support sending that POST
body, which is why this implementation uses `fetch()`.

------------------------------------------------------------------------

## 10. What is SSE?

**Server-Sent Events (SSE)** let the server send a sequence of updates
over one HTTP response.

Instead of making the user wait without feedback, the backend can send
progress events as the graph runs.

The pasted guide describes events such as:

  Event                    Meaning
  ------------------------ ---------------------------------
  `language`               Language selected/detected
  `tools_done`             Static analysis finished
  `security_done`          Security agent finished
  `performance_done`       Performance agent finished
  `maintainability_done`   Maintainability agent finished
  `agent_error`            A particular agent failed
  `synthesis_done`         Synthesizer returned its result
  `done`                   Pipeline completed
  `error`                  Pipeline ended with an error

The exact event payloads and ordering should be checked in
`server/main.py` and `client/src/components/ProgressPanel.tsx`.

------------------------------------------------------------------------

## 11. The important data structures

### An issue

The guide describes an `Issue` model containing fields such as:

-   `agent`: which agent reported it
-   `category`: security, performance or maintainability
-   `issue_type`: kind of problem
-   `severity`: critical, high, medium or low
-   `file` and `line`: location
-   `evidence`: supporting code/tool evidence
-   `llm_reasoning`: explanation
-   `suggested_fix`: proposed remediation
-   `confidence` and `agent_agreement`: synthesis metadata

### Final review response

The `ReviewResponse` is described as containing:

-   `session_id`
-   `language`
-   `status`
-   `issues`
-   `total_issues`
-   `summary`
-   `fixed_code`
-   `processing_time_ms`
-   `errors`
-   `static_findings`

Pydantic models define and validate the structure of backend data.

------------------------------------------------------------------------

## 12. Evaluation: how do we measure whether it works?

The repository guide describes a benchmark with 30 sample files and a
ground-truth file.

``` mermaid
flowchart LR
    S[30 sample files] --> RUN[run_eval.py]
    RUN --> APP[POST /review]
    APP --> P[predictions.json]
    P --> MET[compute_metrics.py]
    GT[ground_truth.json] --> MET
    MET --> R[Precision, Recall, F1 and other metrics]
```

  -----------------------------------------------------------------------
  Metric                              Meaning
  ----------------------------------- -----------------------------------
  True Positive (TP)                  A real labelled issue was detected

  False Positive (FP)                 The system reported an issue not
                                      matched by ground truth

  False Negative (FN)                 A labelled issue was missed

  Precision                           Of reported issues, how many
                                      matched ground truth

  Recall                              Of labelled issues, how many were
                                      detected

  F1                                  Harmonic mean of precision and
                                      recall

  Severity accuracy                   How often predicted severity
                                      matches the label
  -----------------------------------------------------------------------

Formulas:

\[ Precision = `\frac{TP}{TP+FP}`{=tex} \]

\[ Recall = `\frac{TP}{TP+FN}`{=tex} \]

\[ F1 = 2
`\times `{=tex}`\frac{Precision \times Recall}{Precision+Recall}`{=tex}
\]

The guide describes a line tolerance of ±3 lines and issue-type matching
using normalization and word overlap. These matching rules affect the
reported metrics. **Do not claim a benchmark score until you have run
the evaluation and inspected its output.**

------------------------------------------------------------------------

## 13. Important limitations to understand

The pasted repository guide identifies these limitations:

1.  **Single-file analysis:** The application reviews one submitted code
    string, not an entire repository with cross-file context.
2.  **Tool availability:** Static-analysis results depend on the tools
    being installed and configured correctly.
3.  **Windows Semgrep limitation:** The guide says native Windows
    execution falls back to other tools when Semgrep is unavailable.
4.  **ESLint version compatibility:** The described CLI flags require
    ESLint v8; ESLint v9 changed configuration behavior.
5.  **Synchronous tool execution in streaming path:** The described
    `/stream` flow runs `run_tools()` before starting the graph worker
    thread.
6.  **No API authentication or rate limiting:** The guide says these
    protections are absent.
7.  **AI-generated fixes need review:** `fixed_code` is a proposed
    result, not a guarantee of correctness.

------------------------------------------------------------------------

## 14. The 10 files you should study first

Read these in this order. Do not try to understand every line on the
first pass.

1.  `client/src/App.tsx` --- understand the UI states.
2.  `client/src/components/CodeInput.tsx` --- understand how code is
    submitted.
3.  `client/src/components/ProgressPanel.tsx` --- understand the
    streaming connection.
4.  `server/main.py` --- understand the API and request lifecycle.
5.  `server/models.py` --- understand the data format.
6.  `server/language_detector.py` --- understand language selection.
7.  `server/tool_runner.py` --- understand static analysis execution.
8.  `server/output_normalizer.py` --- understand how findings are
    categorized.
9.  `server/agents/state.py` and `server/agents/graph.py` --- understand
    orchestration.
10. The four agent files --- understand specialist review and synthesis.

## 15. Check whether you really understand it

Try answering these without looking:

1.  Why does the project use static analysis before LLM review?
2.  What does the normalizer do?
3.  Why are there three specialist agents instead of one?
4.  What is the shared LangGraph state?
5.  What is fan-out? What is fan-in?
6.  Why does the Synthesizer run last?
7.  What does `operator.add` do for the `errors` state field?
8.  Why does the frontend use `fetch()` for SSE?
9.  What is the difference between `/review` and `/stream`?
10. Why is `fixed_code` not automatically safe to deploy?

If you can explain those ten points and trace one submitted code sample
through the files, you have the core architecture.

------------------------------------------------------------------------

## Final mental model

``` text
FRONTEND
  Collect code and show progress
       |
       v
FASTAPI
  Validate request and coordinate work
       |
       v
STATIC ANALYSIS
  Detect known patterns and normalize findings
       |
       v
LANGGRAPH
  Run 3 specialist reviews in parallel
       |
       v
SYNTHESIZER
  Merge, prioritize, summarize and propose a fix
       |
       v
FRONTEND
  Show the final review
```

**The single most important distinction:** Static tools provide
rule-based signals; specialist agents provide AI analysis; the
Synthesizer combines their outputs. LangGraph coordinates the workflow,
FastAPI exposes it, and React makes it usable.
