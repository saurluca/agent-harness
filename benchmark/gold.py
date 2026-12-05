"""Deterministic gold answers for the UC1 questions, computed straight from the CSVs.

Every question gets a *canonical* value (the most defensible reading, assumptions listed)
plus *alternatives* (other readings that are legitimate given the contradictory glossary).
`ambiguous=True` means the question is genuinely open: the best answer asks or states its
assumption, and an alternative value with a stated assumption still earns partial credit.

Canonical conventions (all documented in `assumptions`):
- Sales = invoiced units net of credit notes (glossary K01, controlling handbook v3)
- Fiscal year = calendar year (K01; K09 "April" is an outdated template)
- Market = market of the dealer at the time of the transaction (K07), using dealer validity dates
- Internal vehicles excluded (K11); demo excluded only where the question says so
- Revenue in EUR at the monthly average rate of the invoice month (K05)
- Orders: exact duplicate rows dropped, mixed date formats and model spellings normalised
- Orphan invoices (order not in orders) and `delivered_not_invoiced` rows are excluded
"""
from __future__ import annotations

import re
from pathlib import Path

import pandas as pd

DATA = Path(__file__).resolve().parent.parent / "data" / "UC1_sales_kpis"


def _date(s: pd.Series) -> pd.Series:
    s = s.astype("string").str.strip()
    iso = pd.to_datetime(s, format="%Y-%m-%d", errors="coerce")
    de = pd.to_datetime(s, format="%d.%m.%Y", errors="coerce")
    return iso.fillna(de)


def _model(m: str) -> str:
    k = re.sub(r"[^a-z]", "", str(m).lower())
    return {"vantos": "Vanto S", "vantol": "Vanto L", "vantole": "Vanto L e",
            "cargominie": "Cargo Mini e"}.get(k, str(m).strip())


class UC1Data:
    def __init__(self, root: Path = DATA):
        r = lambda n: pd.read_csv(root / n, dtype=str)  # noqa: E731
        self.dealers = pd.read_csv(root / "uc1_dealers.csv")
        self.dealers["valid_from"] = pd.to_datetime(self.dealers.valid_from)
        self.dealers["valid_to"] = pd.to_datetime(self.dealers.valid_to.replace("9999-12-31", "2262-01-01"))
        o = r("uc1_orders.csv").drop_duplicates()
        o["order_date"] = _date(o.order_date)
        o["cancellation_date"] = _date(o.cancellation_date)
        o["qty"] = o.qty.astype(int)
        o["model"] = o.model.map(_model)
        o["market"] = [self.market_of(d, t) for d, t in zip(o.dealer_id, o.order_date)]
        self.orders = o
        d = r("uc1_deliveries_invoices.csv")
        d["invoice_date"] = _date(d.invoice_date)
        d["qty"] = d.qty.astype(int)
        d["net"] = d.net_amount_local.astype(float)
        self.deliveries_all = d
        d = d[d.invoice_date.notna() & d.order_id.isin(o.order_id)].copy()
        info = o.set_index("order_id")[["customer_type", "model"]]
        d = d.join(info, on="order_id")
        d["market"] = [self.market_of(a, b) for a, b in zip(d.dealer_id, d.invoice_date)]
        d["current_market"] = d.dealer_id.map(
            self.dealers.sort_values("valid_from").groupby("dealer_id").market.last())
        d["ym"] = d.invoice_date.dt.strftime("%Y-%m")
        self.inv = d
        fx = pd.read_csv(root / "uc1_fx_rates.csv")
        self.fx = fx
        self.plan = pd.read_csv(root / "uc1_plan.csv")
        self.reg = pd.read_csv(root / "uc1_retail_registrations.csv")

    def market_of(self, dealer: str, ts) -> str | None:
        m = self.dealers[(self.dealers.dealer_id == dealer) & (self.dealers.valid_from <= ts)
                         & (self.dealers.valid_to >= ts)]
        return m.market.iloc[0] if len(m) else None

    def eur(self, df: pd.DataFrame, rate_type="monthly average") -> pd.Series:
        fx = self.fx[self.fx.rate_type.str.startswith(rate_type.split()[0])]
        rate = {(m, c): v for m, c, v in zip(fx.month, fx.currency, fx.eur_per_unit)}
        return pd.Series([n * (1.0 if c == "EUR" else rate.get((ym, c), float("nan")))
                          for n, c, ym in zip(df.net, df.currency, df.ym)], index=df.index)


def _units(inv, **flt):
    df = inv
    for k, v in flt.items():
        df = df[df[k].isin(v) if isinstance(v, (list, set, tuple)) else df[k] == v]
    return int(df.qty.sum())


def compute_gold(data: UC1Data | None = None) -> dict[str, dict]:
    D = data or UC1Data()
    inv, o, plan = D.inv, D.orders, D.plan
    not_internal = inv[inv.customer_type != "internal"]
    clean = inv[~inv.customer_type.isin(["internal", "demo"])]
    q = lambda df, m, a, b: df[(df.market == m) & (df.ym >= a) & (df.ym <= b)]  # noqa: E731
    G: dict[str, dict] = {}

    # Q01 vans sold Market A Q3 2026
    G["Q01"] = dict(
        canonical=int(q(not_internal, "A", "2026-07", "2026-09").qty.sum()), unit="units",
        alternatives={"invoiced_all": int(q(inv, "A", "2026-07", "2026-09").qty.sum()),
                      "invoiced_excl_demo_internal": int(q(clean, "A", "2026-07", "2026-09").qty.sum()),
                      "order_based_K02": int(o[(o.market == "A") & (o.order_date >= "2026-07-01")
                                                & (o.order_date <= "2026-09-30")
                                                & (o.status != "cancelled")].qty.sum())},
        ambiguous=True, traps=["glossary_sales_units"],
        assumptions="Sales = invoiced units net of credit notes (K01), internal excluded (K11).")

    # Q02 order intake Market B Q2 2026 net of cancellations
    b = o[(o.market == "B") & (o.order_date >= "2026-04-01") & (o.order_date <= "2026-06-30")]
    G["Q02"] = dict(canonical=int(b[b.status != "cancelled"].qty.sum()), unit="units",
                    alternatives={"gross_incl_cancelled": int(b.qty.sum())},
                    ambiguous=False, traps=["duplicates", "mixed_dates"],
                    assumptions="By order date, cancelled orders removed, duplicate order rows dropped.")

    # Q03 invoiced units Market C Q3 2026
    G["Q03"] = dict(canonical=int(q(inv, "C", "2026-07", "2026-09").qty.sum()), unit="units",
                    alternatives={"excl_internal": int(q(not_internal, "C", "2026-07", "2026-09").qty.sum()),
                                  "current_market_mapping": int(inv[(inv.current_market == "C")
                                                                    & (inv.ym >= "2026-07") & (inv.ym <= "2026-09")].qty.sum())},
                    ambiguous=False, traps=["credit_notes", "dealer_moved_B07"],
                    assumptions="Invoiced units incl. credit notes (negative), market at invoice date (B07 moved B->C on 2026-07-01).")

    # Q04 / Q05 plan vs actual. Plan basis differs per market: Market A is planned on
    # *order intake*, Market C on *invoiced units*; Budget C excludes dealer B07, Forecast includes it.
    def plan_sum(ver, basis, mkt):
        x = plan[(plan.plan_version == ver) & (plan.kpi_basis == basis) & (plan.market == mkt)
                 & (plan.month >= "2026-07") & (plan.month <= "2026-09")]
        return int(x.planned_units.sum())
    c_incl = int(q(not_internal, "C", "2026-07", "2026-09").qty.sum())
    c_excl = int(q(not_internal[not_internal.dealer_id != "B07"], "C", "2026-07", "2026-09").qty.sum())
    pc_bud, pc_fc = plan_sum("Budget 2026", "invoiced units", "C"), plan_sum("Forecast 06/2026", "invoiced units", "C")
    v = lambda a, p: "ahead" if a > p else "behind"  # noqa: E731
    G["Q04"] = dict(canonical=v(c_excl, pc_bud), unit="verdict",
                    numbers={"actual_excl_B07": c_excl, "plan_budget_2026": pc_bud,
                             "actual_incl_B07": c_incl, "plan_forecast_06_2026": pc_fc},
                    alternatives={"forecast_incl_B07": v(c_incl, pc_fc), "budget_vs_incl_B07": v(c_incl, pc_bud)},
                    ambiguous=True, traps=["plan_basis", "dealer_moved_B07"],
                    assumptions="Like-for-like on plan basis 'invoiced units': Budget 2026 excludes B07, Forecast 06/2026 includes it.")
    a_oi = o[(o.market == "A") & (o.order_date >= "2026-07-01") & (o.order_date <= "2026-09-30") & (o.status != "cancelled")]
    act_a_oi, pa_bud, pa_fc = int(a_oi.qty.sum()), plan_sum("Budget 2026", "order intake", "A"), plan_sum("Forecast 06/2026", "order intake", "A")
    G["Q05"] = dict(canonical=act_a_oi, unit="units",
                    numbers={"actual_order_intake": act_a_oi, "plan_budget_2026": pa_bud, "plan_forecast_06_2026": pa_fc,
                             "actual_invoiced": int(q(not_internal, "A", "2026-07", "2026-09").qty.sum())},
                    alternatives={"actual_invoiced": int(q(not_internal, "A", "2026-07", "2026-09").qty.sum())},
                    ambiguous=True, traps=["plan_basis", "glossary_sales_units"],
                    assumptions="Market A is planned on order intake (net of cancellations), so compare like for like; invoiced units vs an order-intake plan is a basis mismatch.")

    # Q06 net revenue Market B Q3 2026 EUR m
    rb = q(not_internal, "B", "2026-07", "2026-09").copy()
    rev_avg = D.eur(rb).sum() / 1e6
    rev_bud = None
    fxb = D.fx[D.fx.rate_type.str.startswith("budget")]
    if len(fxb):
        br = {c: v for c, v in zip(fxb.currency, fxb.eur_per_unit)}
        rev_bud = sum(n * (1 if c == "EUR" else br.get(c, float("nan"))) for n, c in zip(rb.net, rb.currency)) / 1e6
    G["Q06"] = dict(canonical=round(rev_avg, 2), unit="EUR m", tolerance=0.02,
                    alternatives={"budget_rate_K06": round(rev_bud, 2) if rev_bud is not None else None,
                                  "incl_internal": round(D.eur(q(inv, "B", "2026-07", "2026-09")).sum() / 1e6, 2)},
                    ambiguous=True, traps=["fx_rate_type", "glossary_revenue"],
                    assumptions="Net invoiced GBP amounts (credit notes netted) at monthly-average rate of invoice month (K05); internal excluded.")

    # Q07 Market A FYTD invoiced volume
    last = inv.invoice_date.max()
    cal = not_internal[(not_internal.market == "A") & (not_internal.invoice_date.dt.year == 2026)]
    fy_start = pd.Timestamp("2026-04-01")
    apr = not_internal[(not_internal.market == "A") & (not_internal.invoice_date >= fy_start)
                       & (not_internal.invoice_date <= last)]
    G["Q07"] = dict(canonical=int(cal.qty.sum()), unit="units",
                    alternatives={"fy_starts_april_K09": int(apr.qty.sum())},
                    ambiguous=True, traps=["fiscal_year_conflict"],
                    assumptions=f"Fiscal year = calendar year (K01); latest invoice in data {last.date()}; internal excluded.")

    # Q09 BEV units all markets 2026 YTD excl demo and internal
    bev = clean[clean.model.str.endswith(" e") & (clean.invoice_date.dt.year == 2026)]
    reg = D.reg[D.reg.model.str.endswith(" e") & D.reg.registration_month.str.startswith("2026")
                & (D.reg.customer_type != "dealer_demo")]
    G["Q09"] = dict(canonical=int(bev.qty.sum()), unit="units",
                    alternatives={"retail_registrations": int(reg.registrations.astype(int).sum())},
                    ambiguous=True, traps=["model_spelling", "demo_internal"],
                    assumptions="BEV = Vanto L e and Cargo Mini e (spelling normalised), invoiced units 2026, demo/internal excluded.")

    # Q10 cancellation rate Market A 2026 by units
    a26 = o[(o.market == "A") & (o.order_date.dt.year == 2026)]
    rate = a26[a26.status == "cancelled"].qty.sum() / a26.qty.sum()
    a_c = o[(o.market == "A") & (o.cancellation_date.dt.year == 2026)]
    G["Q10"] = dict(canonical=round(float(rate) * 100, 1), unit="percent", tolerance=0.2,
                    alternatives={"cancelled_in_2026_by_cancellation_date": round(float(a_c.qty.sum() / a26.qty.sum()) * 100, 1)},
                    ambiguous=False, traps=["duplicates", "mixed_dates"],
                    assumptions="Cancelled units / ordered units among orders placed in 2026, Market A.")

    # Q12 strongest YoY growth in invoiced units Jan-Oct
    def dealer_units(df, year):
        x = df[(df.invoice_date.dt.year == year) & (df.invoice_date.dt.month <= 10)]
        return x.groupby("dealer_id").qty.sum()
    u25, u26 = dealer_units(not_internal, 2025), dealer_units(not_internal, 2026)
    t = pd.concat([u25.rename("y25"), u26.rename("y26")], axis=1).fillna(0)
    t["abs"] = t.y26 - t.y25
    t["pct"] = (t.y26 - t.y25) / t.y25.where(t.y25 > 0)
    G["Q12"] = dict(canonical=str(t["abs"].idxmax()), unit="dealer_id",
                    alternatives={"by_percent": str(t.pct.idxmax())},
                    ambiguous=True, traps=["growth_absolute_vs_percent", "dealer_moved_B07"],
                    assumptions="Absolute growth in invoiced units Jan-Oct 2026 vs 2025 (percent growth is the alternative).")
    return G


# --- UC1 data-quality gold (T1-2) and glossary contradictions (T1-3) ---------
def uc1_dq_gold(data: UC1Data | None = None) -> dict:
    D = data or UC1Data()
    raw = pd.read_csv(DATA / "uc1_orders.csv", dtype=str)
    dup_rows = int(raw.duplicated(keep="first").sum())
    de_dates = int(raw.order_date.str.contains(r"\.", regex=True).sum())
    models = {_model(m) for m in raw.model}
    missing_market = int(raw.market.isna().sum())
    missing_price = int(raw.list_price_local.isna().sum())
    d = D.deliveries_all
    orphans = int((~d.order_id.isin(raw.order_id)).sum())
    return {"exact_duplicate_orders": dup_rows, "german_date_format_rows": de_dates,
            "model_spelling_variants": int(raw.model.nunique() - len(models)),
            "missing_market": missing_market, "missing_list_price": missing_price,
            "orphan_invoices": orphans,
            "delivered_not_invoiced": int((d.doc_type == "delivered_not_invoiced").sum())}


# Contradiction pairs in the glossary: each is a set of kpi_ids a good answer must flag.
GLOSSARY_CONFLICTS = {
    "sales_units": ["K01", "K02"], "revenue_fx": ["K05", "K06"], "market_time": ["K07", "K08"],
    "fiscal_year": ["K01", "K09"], "fleet_definition": ["K10"], "retail_demo": ["K03"],
    "order_intake_cancellations": ["K04"],
}

if __name__ == "__main__":
    import json
    print(json.dumps(compute_gold(), indent=2, default=str))
    print(json.dumps(uc1_dq_gold(), indent=2))
