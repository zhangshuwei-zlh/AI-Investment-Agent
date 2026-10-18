"""Build and run the complete frozen evaluation suite in one command."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _run(command: list[str], output: Path) -> tuple[int, str]:
    completed = subprocess.run(command, cwd=ROOT, text=True, capture_output=True)
    text = completed.stdout
    if completed.stderr:
        text += "\n[stderr]\n" + completed.stderr
    if output:
        output.write_text(text, encoding="utf-8")
    return completed.returncode, text


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--intent-mode", choices=("rule", "llm"), default="rule")
    parser.add_argument("--output", type=Path, default=Path("outputs/frozen-evaluation-result.json"))
    args = parser.parse_args()

    python = sys.executable
    dataset = ROOT / "benchmarks/intent_benchmark_100.jsonl"
    build_code, build_output = _run([python, "scripts/evaluation/build_intent_benchmark.py"], ROOT / "outputs/benchmark-build.log")
    if build_code:
        print(build_output)
        return build_code

    intent_output = ROOT / "outputs/intent-100-benchmark-result.json"
    intent_code, intent_output_text = _run([
        python, "scripts/evaluation/run_benchmarks.py", "--intent-mode", args.intent_mode,
        "--intent-dataset", str(dataset), "--output", str(intent_output),
    ], ROOT / "outputs/intent-100-run.log")
    e2e_output = ROOT / "outputs/e2e-benchmark-result.json"
    e2e_code, e2e_output_text = _run([
        python, "scripts/evaluation/run_e2e_benchmark.py", "--output", str(e2e_output),
    ], ROOT / "outputs/e2e-run.log")

    result = {
        "schema_version": 1,
        "dataset": str(dataset.relative_to(ROOT)),
        "intent_mode": args.intent_mode,
        "build_exit_code": build_code,
        "intent_exit_code": intent_code,
        "e2e_exit_code": e2e_code,
        "intent": json.loads(intent_output.read_text(encoding="utf-8")) if intent_output.exists() else {"error": intent_output_text[-2000:]},
        "e2e": json.loads(e2e_output.read_text(encoding="utf-8")) if e2e_output.exists() else {"error": e2e_output_text[-2000:]},
        "passed": build_code == 0 and intent_code == 0 and e2e_code == 0,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "passed": result["passed"],
        "intent_samples": result["intent"].get("intent", {}).get("samples"),
        "intent_evaluated_samples": result["intent"].get("intent", {}).get("evaluated_samples"),
        "intent_skipped_samples": result["intent"].get("intent", {}).get("skipped_samples"),
        "intent_exact_match": result["intent"].get("intent", {}).get("exact_match"),
        "e2e_task_completion_rate": result["e2e"].get("task_completion_rate"),
        "e2e_report_structure_rate": result["e2e"].get("report_structure_rate"),
    }, ensure_ascii=False, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
