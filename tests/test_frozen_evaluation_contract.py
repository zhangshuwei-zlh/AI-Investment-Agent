"""Contract checks for the 100-query frozen evaluation set."""

from __future__ import annotations

import json
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DATASET = ROOT / "benchmarks/intent_benchmark_100.jsonl"


def test_frozen_dataset_has_expected_size_and_category_quotas():
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert len(rows) == 100
    assert Counter(row["category"] for row in rows) == {
        "stock_research": 20,
        "single_stock_subintent": 20,
        "multi_turn": 15,
        "investment_knowledge": 10,
        "portfolio_management": 10,
        "mixed_intent": 10,
        "unsupported_boundary": 10,
        "ambiguity_clarification": 5,
    }
    assert Counter(row["split"] for row in rows) == {"dev": 70, "test": 30}


def test_mixed_intent_cases_use_task_contract_and_single_cases_use_route_contract():
    rows = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]
    mixed = [row for row in rows if row["case_type"] == "multi_task"]
    single = [row for row in rows if row["case_type"] == "single_task"]
    assert len(mixed) == 10
    assert all(row.get("expected_tasks") for row in mixed)
    assert all("expected" in row and "expected_tasks" not in row for row in single)
