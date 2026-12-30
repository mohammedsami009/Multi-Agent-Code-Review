"""
Phase 3 & 5 Evaluation Runner for the 32-sample audit dataset (including 10 clean samples).

Modes:
  --static-only   Runs static analysis tools alone (Bandit, Ruff, ESLint, Semgrep)
                  with ZERO Gemini API calls.
  --smoke         Runs 4 representative samples (case_01.py, case_02.py, case_19.js, case_20.js)
                  through the full LangGraph + Gemini pipeline.
  --full          Runs all 32 samples 3 times through the full LangGraph + Gemini pipeline
                  and reports per-run metrics + variation.
"""
import argparse
import json
import os
import statistics
import sys
import time

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SERVER_DIR = os.path.join(REPO_ROOT, "server")
if SERVER_DIR not in sys.path:
    sys.path.insert(0, SERVER_DIR)

from dotenv import load_dotenv
load_dotenv(os.path.join(REPO_ROOT, ".env"))

from tool_runner import run_tools
from output_normalizer import normalize
from agents.graph import review_graph

LABELS_PATH = os.path.join(os.path.dirname(__file__), "eval_labels.json")
RESULTS_DIR = os.path.dirname(__file__)
LINE_TOLERANCE = 3


def _norm(s: str) -> str:
    return " ".join(s.lower().replace("-", " ").replace("_", " ").split())


def _static_matches_expected(finding: dict, category: str, expected: dict) -> bool:
    if category != expected["category"]:
        return False
    if abs(int(finding.get("line", 1)) - int(expected["line"])) > LINE_TOLERANCE:
        return False
    text = _norm(f"{finding.get('rule_id', '')} {finding.get('message', '')}")
    exp = _norm(expected["issue_type"])
    keyword_map = {
        "sql injection": ["b608", "sql"],
        "os command injection": ["b605", "b602", "shell", "command"],
        "code injection": ["b307", "eval", "no eval", "no new func"],
        "code injection via eval": ["b307", "eval", "no eval"],
        "unsafe deserialization": ["b301", "b506", "pickle", "yaml"],
        "hardcoded credentials": ["b105", "b106", "hardcoded", "secret"],
        "weak cryptography": ["b324", "md5"],
        "unused import": ["f401", "unused"],
        "bare except clause": ["e722", "bare"],
        "await in loop": ["no await in loop", "await"],
        "use of var and loose equality": ["no var", "eqeqeq", "var", "==="],
        "unused variable": ["no unused vars", "unused"],
    }
    keys = keyword_map.get(exp, [w for w in exp.split() if len(w) > 3])
    return any(k in text for k in keys)


def _llm_matches_expected(issue, expected: dict) -> bool:
    if issue.category != expected["category"]:
        return False
    if abs(int(issue.line) - int(expected["line"])) > LINE_TOLERANCE:
        return False
    pred = _norm(issue.issue_type)
    exp = _norm(expected["issue_type"])
    synonym_groups = [
        {"sql injection", "sqli"},
        {"os command injection", "command injection", "shell injection"},
        {"code injection", "code injection via eval", "remote code execution", "rce", "arbitrary code execution", "unsafe eval"},
        {"unsafe deserialization", "insecure deserialization", "pickle deserialization", "yaml deserialization"},
        {"hardcoded credentials", "hardcoded secret", "hardcoded password", "hardcoded token", "hardcoded api"},
        {"weak cryptography", "weak hash", "insecure hash", "md5"},
        {"path traversal", "directory traversal"},
        {"cross site scripting", "xss", "dom xss", "reflected xss"},
        {"await in loop", "no await in loop", "sequential await", "sequential async"},
        {"o(n^2) nested loop", "nested loop", "quadratic", "o(n2)", "o(n²)"},
        {"unused import"},
        {"bare except clause", "bare except"},
        {"use of var and loose equality", "no var", "loose equality", "var", "eqeqeq"},
        {"unused variable", "no unused vars"},
        {"string concatenation in loop", "string concatenation"},
    ]
    if pred == exp or pred in exp or exp in pred:
        return True
    for grp in synonym_groups:
        if any(g in pred for g in grp) and any(g in exp for g in grp):
            return True
    pred_words = {w for w in pred.split() if len(w) > 2}
    exp_words = {w for w in exp.split() if len(w) > 2}
    return len(pred_words & exp_words) >= 2


def evaluate_static_only(samples: list[dict]) -> dict:
    tp = fp = fn = 0
    clean_fp = 0
    for sample in samples:
        raw = run_tools(sample["code"], sample["language"], sample["filename"])
        norm = normalize(raw, sample["filename"])
        preds = (
            [("security", f) for f in norm["security_findings"]]
            + [("performance", f) for f in norm["performance_findings"]]
            + [("maintainability", f) for f in norm["maintainability_findings"]]
        )
        unmatched_exp = list(sample["expected_issues"])
        for cat, finding in preds:
            matched_idx = None
            for i, exp in enumerate(unmatched_exp):
                if _static_matches_expected(finding, cat, exp):
                    matched_idx = i
                    break
            if matched_idx is not None:
                tp += 1
                unmatched_exp.pop(matched_idx)
            else:
                fp += 1
                if not sample["expected_issues"]:
                    clean_fp += 1
        fn += len(unmatched_exp)

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "samples": len(samples),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "clean_sample_fps": clean_fp,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
    }


def evaluate_full_run(samples: list[dict], run_label: str, min_interval_s: float = 18.0, sample_timeout_s: float = 90.0) -> dict:
    from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeout
    tp = fp = fn = 0
    clean_fp = 0
    failed_runs = 0
    partial_failures = 0
    sample_details = []

    def _run_one(sample):
        raw = run_tools(sample["code"], sample["language"], sample["filename"])
        norm = normalize(raw, sample["filename"])
        res = review_graph.invoke({
            "code": sample["code"],
            "language": sample["language"],
            "filename": sample["filename"],
            "tool_outputs": raw,
            "security_findings": norm["security_findings"],
            "performance_findings": norm["performance_findings"],
            "maintainability_findings": norm["maintainability_findings"],
            "security_issues": [],
            "performance_issues": [],
            "maintainability_issues": [],
            "errors": [],
            "final_issues": [],
            "summary": "",
            "fixed_code": "",
        })
        return res

    for idx, sample in enumerate(samples, 1):
        t0 = time.time()
        try:
            executor = ThreadPoolExecutor(max_workers=1)
            fut = executor.submit(_run_one, sample)
            try:
                res = fut.result(timeout=sample_timeout_s)
            finally:
                executor.shutdown(wait=False, cancel_futures=True)
        except FuturesTimeout:
            elapsed = round(time.time() - t0, 2)
            failed_runs += 1
            sample_details.append({"id": sample["id"], "status": "FAILED", "error": f"Sample timed out after {sample_timeout_s}s", "elapsed_s": elapsed})
            print(f"  [{run_label} {idx}/{len(samples)}] {sample['filename']} -> FAILED (timeout {sample_timeout_s}s)")
            continue
        except Exception as e:
            failed_runs += 1
            sample_details.append({"id": sample["id"], "status": "FAILED", "error": str(e)})
            print(f"  [{run_label} {idx}/{len(samples)}] {sample['filename']} -> FAILED ({e})")
            continue

        elapsed = round(time.time() - t0, 2)
        if elapsed < min_interval_s and idx < len(samples):
            time.sleep(min_interval_s - elapsed)
        errors = res.get("errors", [])
        issues = res.get("final_issues", [])
        failed_agents = {e.get("agent") for e in errors}

        # Count failed runs separately — NEVER count a failed run as "no findings"
        if len(failed_agents) >= 4 or ("synthesizer" in failed_agents and len(issues) == 0 and len(failed_agents) > 1):
            failed_runs += 1
            sample_details.append({"id": sample["id"], "status": "FAILED", "errors": errors, "elapsed_s": elapsed})
            print(f"  [{run_label} {idx}/{len(samples)}] {sample['filename']} -> FAILED ({len(errors)} agent errors, {elapsed}s)")
            continue

        if errors:
            partial_failures += 1

        unmatched_exp = list(sample["expected_issues"])
        s_tp = s_fp = 0
        for issue in issues:
            matched_idx = None
            for i, exp in enumerate(unmatched_exp):
                if _llm_matches_expected(issue, exp):
                    matched_idx = i
                    break
            if matched_idx is not None:
                tp += 1
                s_tp += 1
                unmatched_exp.pop(matched_idx)
            else:
                fp += 1
                s_fp += 1
                if not sample["expected_issues"]:
                    clean_fp += 1

        s_fn = len(unmatched_exp)
        fn += s_fn
        status = "PARTIAL_FAILURE" if errors else ("SUCCESS_NO_FINDINGS" if not issues else "SUCCESS")
        sample_details.append({
            "id": sample["id"],
            "status": status,
            "tp": s_tp,
            "fp": s_fp,
            "fn": s_fn,
            "elapsed_s": elapsed,
            "errors": errors,
        })
        print(f"  [{run_label} {idx}/{len(samples)}] {sample['filename']} -> {status} (TP={s_tp}, FP={s_fp}, FN={s_fn}, {elapsed}s)")

    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    return {
        "run": run_label,
        "samples": len(samples),
        "completed_samples": len(samples) - failed_runs,
        "failed_runs": failed_runs,
        "partial_failures": partial_failures,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "clean_sample_fps": clean_fp,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "details": sample_details,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--static-only", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--full", action="store_true")
    args = parser.parse_args()

    with open(LABELS_PATH, "r", encoding="utf-8") as f:
        samples = json.load(f)

    if args.static_only:
        res = evaluate_static_only(samples)
        print("STATIC TOOLS ONLY EVALUATION (32 samples):")
        print(json.dumps(res, indent=2))
        return

    if args.smoke:
        smoke_ids = {"case_01", "case_02", "case_19", "case_20"}
        smoke_samples = [s for s in samples if s["id"] in smoke_ids]
        print(f"Running 4-sample Gemini smoke test...")
        res = evaluate_full_run(smoke_samples, "smoke")
        out_path = os.path.join(RESULTS_DIR, "smoke_results.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(res, f, indent=2)
        print("\nSMOKE TEST SUMMARY:")
        print(json.dumps({k: v for k, v in res.items() if k != "details"}, indent=2))
        return

    if args.full:
        runs = []
        for r in range(1, 4):
            print(f"\n=== FULL RUN {r}/3 (32 samples) ===")
            runs.append(evaluate_full_run(samples, f"run_{r}"))

        precisions = [r["precision"] for r in runs]
        recalls = [r["recall"] for r in runs]
        summary = {
            "runs": [{k: v for k, v in r.items() if k != "details"} for r in runs],
            "variation": {
                "precision_min": min(precisions),
                "precision_max": max(precisions),
                "precision_mean": round(statistics.mean(precisions), 4),
                "precision_stdev": round(statistics.stdev(precisions), 4),
                "recall_min": min(recalls),
                "recall_max": max(recalls),
                "recall_mean": round(statistics.mean(recalls), 4),
                "recall_stdev": round(statistics.stdev(recalls), 4),
            },
            "full_details": runs,
        }
        out_path = os.path.join(RESULTS_DIR, "full_eval_3x.json")
        with open(out_path, "w", encoding="utf-8") as f:
            json.dump(summary, f, indent=2)
        print("\n3x FULL EVALUATION SUMMARY:")
        print(json.dumps({"runs": summary["runs"], "variation": summary["variation"]}, indent=2))
        return

    print("Pass --static-only, --smoke, or --full.")


if __name__ == "__main__":
    main()
