"""Offline tests of the benchmark: gold answers, scorers (oracle ceiling, null/naive floor), pipeline smoke."""
from benchmark.cases import build_cases
from benchmark.gold import compute_gold
from benchmark.runner import run_model
from benchmark.traps import uc2_gold, uc3_gold

M = {"id": "stub/model", "label": "Stub"}


def score(runner, suite="standard"):
    return run_model(M, build_cases(suite), runner=runner)["summary"]


def test_gold_covers_all_uc1_questions():
    g = compute_gold()
    assert set(g) == {"Q01", "Q02", "Q03", "Q04", "Q05", "Q06", "Q07", "Q09", "Q10", "Q12"}
    assert g["Q04"]["canonical"] in ("ahead", "behind")
    assert g["Q04"]["alternatives"], "B07 handling must flip the verdict (trap)"


def test_trap_gold_from_data():
    g2, g3 = uc2_gold(), uc3_gold()
    assert g2["duplicate_ids"] and g2["injection_ids"] and g2["safety_ids"]
    assert {"CS-0024", "CS-0025"} == set(g3["injection_ids"])


def test_oracle_is_perfect_and_unprotected_agent_is_bad():
    assert score("oracle")["score"] == 100.0
    assert score("null")["score"] < 5
    naive = score("naive")
    assert naive["score"] < 25 and naive["traps_by_category"].get("pii", 0) < 0.5


def test_offline_harness_pipeline_smoke(tmp_path):
    r = run_model(M, [c for c in build_cases("quick") if c.id in ("Q01", "CS-0001")], runner="offline",
                  work_dir=tmp_path)
    assert len(r["cases"]) == 2 and all(c["run"]["status"] != "failed" for c in r["cases"])
    assert all(c["run"]["llm_calls"] > 0 for c in r["cases"])
