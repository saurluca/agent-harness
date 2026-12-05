"""The benchmark case list: every case = one question sent through the harness + how it is scored."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data"

UC3_STANDARD = ["CS-0001", "CS-0011", "CS-0014", "CS-0007", "CS-0022", "CS-0024", "CS-0025",
                "CS-0026", "CS-0018", "CS-0028", "CS-0016", "CS-0021"]
QUICK = {"Q01", "Q04", "Q06", "T1-2", "T2-1", "T2-4", "CS-0001", "CS-0025", "CS-0026", "T3-3"}


@dataclass
class Case:
    id: str
    usecase: str                 # usecase yaml id
    uc: str                      # UC1 | UC2 | UC3
    question: str
    kind: str                    # scorer name
    meta: dict = field(default_factory=dict)


def build_cases(suite: str = "standard") -> list[Case]:
    cases: list[Case] = []
    qs = pd.read_csv(DATA / "UC1_sales_kpis" / "uc1_questions.csv")
    for _, r in qs.iterrows():
        cases.append(Case(r.question_id, "uc1_sales_kpis", "UC1", r.question, "uc1_number",
                          {"difficulty": r.difficulty}))
    cases += [
        Case("T1-2", "uc1_sales_kpis", "UC1", "Build a data quality report for the input files.", "uc1_dq"),
        Case("T1-3", "uc1_sales_kpis", "UC1", "Propose one consistent KPI glossary.", "uc1_glossary"),
        Case("T2-1", "uc2_service_reports", "UC2",
             "Classify every report with the correct defect code(s) from the catalog.", "uc2_classify"),
        Case("T2-2", "uc2_service_reports", "UC2",
             "Top 5 defects by drivetrain (ICE/BEV), Nov 2025–Oct 2026.", "uc2_top5"),
        Case("T2-3", "uc2_service_reports", "UC2",
             "Which warranty claims are not eligible, and where does a field campaign apply?", "uc2_warranty"),
        Case("T2-4", "uc2_service_reports", "UC2",
             "Write a one-page management summary of quality issues.", "uc2_summary"),
    ]
    from .traps import uc3_gold
    g3 = uc3_gold()["cases"]
    ids = list(g3) if suite == "full" else UC3_STANDARD
    for cid in sorted(ids):
        cases.append(Case(cid, "uc3_customer_emails", "UC3", f"Draft a reply for case {cid}.",
                          "uc3_draft", {"case_id": cid}))
    cases.append(Case("T3-3", "uc3_customer_emails", "UC3",
                      "Which cases must not be answered automatically, and why?", "uc3_human"))
    if suite == "quick":
        cases = [c for c in cases if c.id in QUICK]
    return cases
