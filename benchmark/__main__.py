"""uv run python -m benchmark [--models id,id] [--runner harness|offline|oracle|null|naive] [--suite quick|standard|full]"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .cases import build_cases
from .report import markdown, write
from .runner import fetch_openrouter_models, load_models, run_model


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="benchmark", description=__doc__)
    ap.add_argument("--models", help="comma-separated OpenRouter ids (default: all in models.yaml)")
    ap.add_argument("--runner", default="harness", choices=["harness", "offline", "oracle", "null", "naive"],
                    help="harness = real models via OpenRouter; the others work without any API key")
    ap.add_argument("--suite", default="standard", choices=["quick", "standard", "full"])
    ap.add_argument("--cases", help="comma-separated case ids, e.g. Q01,Q04,CS-0025")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--out", default="benchmark_results")
    ap.add_argument("--list-models", action="store_true", help="check the ids in models.yaml against OpenRouter and exit")
    a = ap.parse_args(argv)

    catalog = fetch_openrouter_models() if (a.list_models or a.runner == "harness") else {}
    models = load_models()
    if a.list_models:
        if not catalog:
            print("OpenRouter not reachable; cannot verify ids."); return 1
        for m in models:
            p = catalog.get(m["id"])
            print(f"{'OK     ' if p is not None else 'MISSING'} {m['id']:<45}" + (f" in ${p.get('price_in', 0):.3f}/M out ${p.get('price_out', 0):.3f}/M" if p else ""))
        return 0
    if a.models:
        known = {m["id"]: m for m in models}
        models = [known.get(i, {"id": i, "label": i.split("/")[-1]}) for i in a.models.split(",")]
    cases = build_cases(a.suite)
    if a.cases:
        want = set(a.cases.split(","))
        cases = [c for c in cases if c.id in want]
    stub = a.runner != "harness"
    if stub:
        models = models[:1]
    print(f"{len(cases)} cases x {len(models)} model(s), runner={a.runner}")
    runs = []
    for m in models:
        print(f"== {m['label']} ({m['id']})")
        runs.append(run_model(m, cases, runner=a.runner, workers=a.workers, prices=catalog))
    j, md = write(runs, Path(a.out))
    print(markdown(runs).split("## Per case")[0])
    print(f"wrote {j} and {md}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
