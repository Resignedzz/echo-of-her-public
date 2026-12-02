"""固定评测集与离线检索回归（不联网、不调 LLM）。"""
import importlib.util
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
DATASET = REPO_ROOT / "evaluation" / "retrieval_questions.jsonl"


def _load_eval_module():
    spec = importlib.util.spec_from_file_location(
        "eval_retrieval", REPO_ROOT / "scripts" / "eval_retrieval.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def eval_mod():
    return _load_eval_module()


@pytest.fixture(scope="module")
def dataset(eval_mod):
    return eval_mod.load_dataset(DATASET)


def test_dataset_size_and_unique_ids(dataset):
    assert 50 <= len(dataset) <= 100
    ids = [c["id"] for c in dataset]
    assert len(ids) == len(set(ids))


def test_dataset_covers_core_categories(dataset):
    categories = {c["category"] for c in dataset}
    for expected in ("knowledge", "official", "comparison", "fresh", "numeric", "multi_entity"):
        assert expected in categories


def test_dataset_key_points_are_filled(dataset):
    for case in dataset:
        assert len(case["key_points"]) >= 2
        assert all(isinstance(k, str) and k.strip() for k in case["key_points"])


def test_offline_eval_all_pass(eval_mod, dataset):
    report = eval_mod.run_offline(dataset)
    failures = [c for c in report["cases"] if not c["ok"]]
    assert report["pass_rate"] == 1.0, failures
    assert report["passed"] == len(dataset)
