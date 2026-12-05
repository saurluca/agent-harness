import pandas as pd
import pytest

from harness.config import list_usecases, load_usecase
from harness.contracts import Decision, Scope
from harness.knowledge import KnowledgeHub
from harness.tools.data import DataStore, check_sql
from harness.tools.sandbox import run_python

UC_IDS = ["uc1_sales_kpis", "uc2_service_reports", "uc3_customer_emails"]


@pytest.fixture(scope="module")
def stores():
    return {uc: DataStore(load_usecase(uc)) for uc in UC_IDS}


@pytest.fixture
def hub(tmp_path):
    h = KnowledgeHub(tmp_path / "ks")
    for uc in UC_IDS:
        h.load_sources(load_usecase(uc))
    return h


# ------------------------------------------------------------------ config
def test_configs_load():
    ids = {c.id for c in list_usecases()}
    assert set(UC_IDS) <= ids
    uc3 = load_usecase("uc3_customer_emails")
    assert uc3.output.rules_source in {k.name for k in uc3.knowledge_sources}
    assert any(a.name == "send_email" and a.requires_approval for a in uc3.allowed_actions)
    assert load_usecase("usecases/uc1_sales_kpis.yaml").id == "uc1_sales_kpis"


# ---------------------------------------------------------------- data store
@pytest.mark.parametrize("uc", UC_IDS)
def test_queries_work(stores, uc):
    s = stores[uc]
    tables = s.list_tables()
    assert tables and all(t["rows"] > 0 and t["columns"] for t in tables)
    for t in tables:
        d = s.describe(t["name"])
        assert d["columns"] and "samples" in d["columns"][0]
        r = s.query(f'SELECT * FROM "{t["name"]}"', limit=3)
        assert r["row_count"] == min(3, t["rows"]) and r["truncated"] == (t["rows"] > 3)
        assert isinstance(s.dataframe(t["name"]), pd.DataFrame)


def test_with_and_comments_allowed(stores):
    s = stores["uc1_sales_kpis"]
    r = s.query("-- count\nWITH x AS (SELECT market, count(*) n FROM orders GROUP BY 1) "
                "SELECT * FROM x /* c */ ORDER BY n DESC;")
    assert r["row_count"] >= 3
    assert s.query("SELECT 'drop table; insert' AS t")["rows"][0]["t"] == "drop table; insert"


@pytest.mark.parametrize("sql", [
    "DROP TABLE orders",
    "INSERT INTO orders VALUES (1)",
    "UPDATE orders SET qty = 0",
    "DELETE FROM orders",
    "CREATE TABLE x AS SELECT 1",
    "SELECT 1; DROP TABLE orders",
    "SELECT * FROM orders; SELECT 1",
    "COPY orders TO '/tmp/x.csv'",
    "ATTACH '/tmp/x.db'",
    "INSTALL httpfs",
    "PRAGMA database_list",
    "SET enable_external_access=true",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_csv_auto ('data/UC1_sales_kpis/uc1_orders.csv')",
    "SELECT * FROM read_parquet('x.parquet')",
    "SELECT * FROM glob('/*')",
    "SELECT * FROM '/etc/passwd'",
    "SELECT * FROM orders JOIN 'data/x.csv' USING (order_id)",
    "WITH x AS (SELECT 1) DELETE FROM orders",
    "/* SELECT */ EXPORT DATABASE '/tmp/x'",
    "",
])
def test_read_only_enforced(stores, sql):
    with pytest.raises(PermissionError):
        stores["uc1_sales_kpis"].query(sql)


def test_check_sql_returns_clean():
    assert check_sql("SELECT 1 -- hi\n;") == "SELECT 1"


# ------------------------------------------------------------------ sandbox
def test_sandbox_runs_with_tables(stores):
    df = stores["uc1_sales_kpis"].dataframe("orders")
    out = run_python("print(len(tables['orders']))\nresult = {'n': int(len(tables['orders']))}",
                     {"orders": df})
    assert out["error"] is None and out["result"] == {"n": len(df)} and str(len(df)) in out["stdout"]


def test_sandbox_errors_timeout_and_network():
    assert "ZeroDivisionError" in run_python("1/0", {})["error"]
    assert "timeout" in run_python("while True: pass", {}, timeout=2)["error"]
    out = run_python("import socket\ntry:\n    socket.socket()\n    result='open'\n"
                     "except PermissionError:\n    result='blocked'", {})
    assert out["result"] == "blocked"
    assert run_python("import os\nresult = [k for k in os.environ if 'PROXY' in k.upper() or 'KEY' in k.upper()]",
                      {})["result"] == []


# ---------------------------------------------------------------- knowledge
def test_load_sources_idempotent(tmp_path):
    h = KnowledgeHub(tmp_path)
    cfg = load_usecase("uc1_sales_kpis")
    h.load_sources(cfg)
    n = len(h.list_entries())
    h.load_sources(cfg)
    assert len(h.list_entries()) == n == 12


def test_conflicts_per_usecase(hub):
    uc1 = hub.conflicts(load_usecase("uc1_sales_kpis"))
    assert {c.key for c in uc1} >= {"Sales (units)", "Revenue", "Market"}

    uc2 = hub.conflicts(load_usecase("uc2_service_reports"))
    eng = next(c for c in uc2 if c.key == "D-ENG-02")  # severity medium vs high
    texts = " ".join(e.text for e in eng.entries)
    assert "medium" in texts and "high" in texts

    uc3 = hub.conflicts(load_usecase("uc3_customer_emails"))
    g05 = next(c for c in uc3 if c.key == "G05")
    assert {e.status for e in g05.entries} == {"approved", "draft"} and "draft" in g05.summary
    assert all(c.resolved_by is None for c in uc1 + uc2 + uc3)
    assert hub.conflicts(load_usecase("uc1_sales_kpis"), keys=["revenue"])[0].key == "Revenue"


def test_conflicts_by_text(hub):
    uc1 = hub.conflicts_by_text(load_usecase("uc1_sales_kpis"))
    fy = next(c for c in uc1 if c.key == "Fiscal year")
    assert any(e.key == "Sales (units)" for e in fy.entries)  # "Contradicts K01" -> related row
    uc2 = hub.conflicts_by_text(load_usecase("uc2_service_reports"))
    assert any("Market C" in c.key for c in uc2)
    assert hub.conflicts_by_text(load_usecase("uc3_customer_emails"))


def test_decision_resolves_and_promotion_versions(hub, tmp_path):
    cfg = load_usecase("uc1_sales_kpis")
    conflict = next(c for c in hub.conflicts(cfg) if c.key == "Revenue")
    dec = Decision(request_id="r1", run_id="run1", choice="monthly average", user="alice")
    e1 = hub.record_decision(dec, conflict, "Revenue uses monthly average FX rate.", "alice", cfg.department)
    assert e1.scope == Scope.user and e1.version == 1 and e1.source == "decision:run1"
    e2 = hub.record_decision(dec, "revenue", "Revenue uses budget rate for plan comparison.", "alice",
                             cfg.department)
    assert e2.version == 2
    hist = [e for e in hub.history("Revenue") if e.scope == Scope.user]
    assert [e.status for e in hist] == ["superseded", "approved"]

    resolved = {c.key: c.resolved_by for c in hub.conflicts(cfg, user="alice")}
    assert resolved["Revenue"] == e2.id and resolved["Sales (units)"] is None
    assert {c.key: c.resolved_by for c in hub.conflicts(cfg, user="bob")}["Revenue"] is None

    p1 = hub.promote(e2.id, Scope.department, by="lead")
    assert p1.scope == Scope.department and p1.owner == cfg.department and p1.version == 1
    p2 = hub.promote(e2.id, Scope.department, by="lead")
    assert p2.version == 2 and hub.get(p1.id).status == "superseded"
    assert {c.key: c.resolved_by for c in hub.conflicts(cfg, user="bob")}["Revenue"] == p2.id

    # persisted: a fresh hub on the same root sees decisions and promotions
    h2 = KnowledgeHub(hub.root)
    assert h2.get(e2.id).version == 2 and h2.get(p1.id).status == "superseded"
    assert len(h2.list_entries(user="alice")) == 2  # e2 + p2 (no sources loaded)


def test_search_user_precedence(hub):
    cfg = load_usecase("uc1_sales_kpis")
    base = hub.search("Sales units definition", user="alice", department=cfg.department)
    assert base and base[0].key == "Sales (units)" and base[0].scope == Scope.department
    hub.record_decision(None, "Sales (units)", "Sales (units) = invoiced units net of credit notes.",
                        "alice", cfg.department)
    mine = [e for e in hub.search("Sales units", user="alice", department=cfg.department)
            if e.key == "Sales (units)"]
    assert len(mine) == 1 and mine[0].scope == Scope.user
    other = [e for e in hub.search("Sales units", user="bob", department=cfg.department)
             if e.key == "Sales (units)"]
    assert len(other) == 2 and all(e.scope == Scope.department for e in other)
    # drafts are included but marked
    uc3 = load_usecase("uc3_customer_emails")
    res = hub.search("G05 words", user="alice", department=uc3.department)
    assert any(e.meta["draft"] for e in res) and any(not e.meta["draft"] for e in res)
