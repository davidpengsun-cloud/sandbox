"""The BigQuery graph store end to end on the twin (tests/graphtwin.py): BigQuery's REST API stood in by one that answers
each query with what Ladybug answers its Cypher twin, so the store's whole path but BigQuery's own execution runs here
(issue #95 item 1.1).

  - Parity: the three presets on the golden and held-out sets, asked through the BigQuery store, give the 183 results
    the local stack gives, as make parity counts them.
  - Load, pipeline and steward: a graph loaded, tagged and decided on through the BigQuery store (its DDL from the
    compiled model, its files as typed rows, every write as DML) holds what the same steps give on Ladybug directly,
    table by table and property by property, the run's own times and decision ids aside.

Whether BigQuery accepts the GQL and SQL text, and gives the rows Ladybug gives, is the owner's live check."""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from tests.scratch import DEMO, profile_of, registry, scratch_build

SNAPSHOT = DEMO / "clients" / "meridian" / "baselines" / "parity-4d9d5c9.json"
STATED = DEMO / "clients" / "meridian" / "baselines" / "parity-stated.json"
PARITY = "passed: 131 of 183 results unchanged, 52 moved as stated"
DECIDE = '''
from kge.services.ask.engine.core import Engine
from kge.pipeline.profile import resolve
eng = Engine.candidate(resolve())
g = eng.g
steward = next(p["id"] for p in g.principals() if "certification" in p["processes"] and p["writes_terms"])
engineer = next(p for p in g.principals() if p["id"] == "knowledge_engineer.meridian@example.com")
assert engineer["processes"] == ["building", "drafting", "improving", "querying"]
assert not engineer["writes_terms"]
assert len(g.q("MATCH (p:Process) RETURN p.id")) == 7
queue = g.steward_queue(steward)
term = next(r for r in queue if r["family"] == "candidate_term")
g.steward_decide(term["tag"], steward, "accept", "Digital Engagement Score", "logins per active customer per month")
privacy = next((r for r in queue if r["family"] == "privacy" and not r.get("second_check_required_to_reject")), None)
if privacy:
    g.steward_decide(privacy["tag"], steward, "reject")
match = next((r for r in queue if r["family"] == "xref_match"), None)
if match:
    g.steward_decide(match["tag"], steward, "accept")
print("decided")
'''

BUDGET = '''
import json
from kge.adapters.graphstore import bigquery
from kge.pipeline.profile import resolve
from kge.pipeline.sqlguard import schema_allowlist
from kge.services.ask.engine.core import Engine
from kge.services.ask.engine.graphview import ACCESS
from kge.services.data import service as data
from kge.services.identity.service import whoami
eng = Engine.serving(resolve())
from tests.integration.test_principal_lookup import as_whoami, definitions, granted, held
role_rows = held(eng)
pack = definitions(eng)
people = granted(eng, role_rows)
expected = role_rows + people
posted, texts = [], []
post, execute = bigquery.Client._post, bigquery.Connection.execute
bigquery.Client._post = lambda self, url, body: (posted.append(url), post(self, url, body))[1]
bigquery.Connection.execute = lambda self, cypher, params=None: (texts.append(cypher), execute(self, cypher, params))[1]
processes = sorted({p for r in expected for p in r["processes"]})
same = [eng.g.principals() == people, eng.g.principal_ids() == sorted({r["id"] for r in expected})]
same += [whoami(eng, r["id"]) == as_whoami(r, pack) and [p for p in processes if eng.g.may(r["id"], p)] == r["processes"]
        and eng.g.readable_units(r["id"]) == set(r["reads"]) and eng.g.can_write_terms(r["id"]) is r["writes_terms"] for r in expected]
access = len(posted)
who = next(r["id"] for r in people if "querying" in r["processes"] and r["reads"])
unit = sorted(eng.g.readable_units(who), key=eng.UNIT_ORDER.index)[0]
allow = schema_allowlist(eng.g, unit, eng.RESTRICTED_COLUMNS)
table = sorted(allow.tables)[0]
column = sorted(allow.columns[table])[0]
data.preview(eng, who, unit, table, 3)
posted.clear()
texts.clear()
whoami(eng, who)
eng.g.may(who, "querying")
rows = data.preview(eng, who, unit, table, 3).row_count
whoami(eng, who)
rows += 10 * data.query(eng, who, unit, f"SELECT {column} FROM {table} LIMIT 2").row_count
preview, preview_posts = list(texts), len(posted)
from kge.eval import sets
texts.clear()
eng.g.read_domain()
domain = set(texts)
questions = [item["question"] for item in sets.items(eng.profile.estate() / "golden.json")]
job = []
for batch in (questions[:3], questions[3:12]):
    texts.clear()
    for question in batch:
        eng.answer(question, principal=eng.ASKER, arm_name="graph")
    job.append([t for t in texts if ACCESS.search(t) or t in domain])
print(json.dumps({"principals": len(expected), "same": all(same), "access_posts": access, "rows": rows, "preview_texts": preview,
                  "preview_posts": preview_posts, "questions": len(questions[3:12]), "job_reads": job[1]}))
'''


def twin(build: Path, ladybug: Path, artifact: str, *command: str, env: dict | None = None) -> subprocess.CompletedProcess:
    out = subprocess.run([sys.executable, "-m", "tests.graphtwin", str(ladybug), artifact, *command], cwd=DEMO,
                         capture_output=True, text=True, timeout=1800,
                         env={**__import__("os").environ, "PROFILES": str(registry(build)), "PROFILE": "",
                              "BIGQUERY_PROJECT": "twin-project", **(env or {})})
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-3000:]
    assert re.search(r"graphtwin: [1-9]\d* queries", out.stderr), out.stderr[-2000:]
    return out


def direct(build: Path, *command: str) -> subprocess.CompletedProcess:
    out = subprocess.run([sys.executable, *command], cwd=DEMO, capture_output=True, text=True, timeout=1800,
                         env={**__import__("os").environ, "PROFILES": str(registry(build)), "PROFILE": "", "GRAPH_STORE": ""})
    assert out.returncode == 0, out.stdout[-3000:] + out.stderr[-3000:]
    return out


def pointer(build: Path) -> tuple[Path, Path]:
    """build's served graph given a BigQuery pointer beside its Ladybug file, as a load through the store writes one:
    the Ladybug file (the twin's) and the artifact."""
    import os
    os.environ.setdefault("BIGQUERY_PROJECT", "twin-project")
    from kge.adapters.graphstore.bigquery import Graph, prefix_of
    from kge.adapters.graphstore.gql import Schema
    prof = profile_of(build)
    lb = prof.graph_path()
    artifact = prof.artifacts / prof.client / prof.model_hash()
    graph = Graph(lb.with_name("graph.bigquery"))
    graph.ns.prefix = prefix_of(prof.model_hash(), "00000000")
    graph.write(Schema.from_graph_model(yaml.safe_load((artifact / "graph-model.yaml").read_text())))
    return lb, artifact


def test_parity_through_the_bigquery_store_is_the_local_stacks(tmp_path):
    build = scratch_build(tmp_path / "build")
    lb, _ = pointer(build)
    out = twin(build, lb, "-", "kge.eval.parity", "--snapshot", str(SNAPSHOT), "--stated", str(STATED),
               env={"GRAPHTWIN_RECORD": str(tmp_path / "texts.json")})
    assert out.stdout.strip().splitlines()[-1] == PARITY
    assert "on bigquery GoogleSQL" in out.stdout
    assert len(json.loads((tmp_path / "texts.json").read_text())) > 20


def test_access_checks_and_a_preview_through_the_bigquery_store_send_it_no_rights_query(tmp_path):
    """On the BigQuery store, as on Ladybug (tests/integration/test_principal_lookup.py): once the engine is open, every
    principal's whoami and access checks give the grants the graph holds with no query sent to BigQuery, a portal's
    whoami, preview and query send it none (the run trace's fingerprint, once per graph, taken first), and a
    golden pass, as a job makes one on its one engine, reads neither the access mirror nor the domain per question."""
    import shutil
    build = scratch_build(tmp_path / "build")
    lb, _ = pointer(build)
    shutil.copytree(profile_of(None).graph_path().parent / "landed-tables", lb.parent / "landed-tables")
    script = tmp_path / "budget.py"
    script.write_text(BUDGET)
    out = json.loads(twin(build, lb, "-", str(script)).stdout.strip().splitlines()[-1])
    assert out["principals"] > 1 and out["same"] is True
    assert out["access_posts"] == 0
    assert out["rows"] == 23
    assert out["preview_texts"] == [] and out["preview_posts"] == 0
    assert out["questions"] == 9 and out["job_reads"] == []

def test_certified_explanations_through_the_bigquery_store_preserve_pack_text_and_scope(tmp_path):
    """Exercise batched definition and glossary fallback reads through the graph-store translator."""
    build = scratch_build(tmp_path / "build")
    lb, _ = pointer(build)
    script = tmp_path / "explanations.py"
    script.write_text('''import json
import yaml
from kge.pipeline.profile import resolve
from kge.pipeline.settings import ROOT
from kge.services.ask.engine.combined import Combined
from kge.services.ask.engine.core import Engine
from kge.services.ask.engine.wording import worded
engine = Engine.serving(resolve())
try:
    pack = yaml.safe_load((ROOT / "clients/meridian/pack.yaml").read_text())
    definitions = {term["name"]: term["definition"] for term in pack["glossary"]}
    combined = Combined(engine, llm=None)
    from kge.ports import AUTHORED
    from kge.semantics.query import Asked
    nna_sql = """SELECT round(sum(t.TRAN_AM),2)
                 FROM TRAN_FACT_1 t JOIN MONTH_DIM_1 m ON t.MNTH_END_DT=m.CLDR_EOM_DT
                 WHERE t.MNTH_END_DT=DATE '2025-03-31' AND t.NNA_IN='Y' AND t.RCV_IN=1
                 AND m.DW_BRKRG_MNTH_FRM_TODAY_CT<>0
                 AND t.DW_EFF_DT<=m.FIN_MTRC_RLSE_DT AND (t.DW_EXPR_DT IS NULL OR t.DW_EXPR_DT>=m.FIN_MTRC_RLSE_DT)"""
    context_plan = engine.semantics.plan(engine.semantics.contexts['nna'], Asked(time_mode='as_reported'))
    guard = engine.w.gate('wealth', nna_sql, engine.semantics.allowlist(context_plan), dialect=AUTHORED)
    assert guard['passed'], guard
    expected_nna = float(engine.w.row('wealth', nna_sql, dialect=AUTHORED)[0])
    certified_sql = """SELECT round(sum(f.NNA_AM),2)
                       FROM F_NNA_FIN f JOIN MONTH_DIM_1 m ON f.DW_TRAN_MNTH_END_DT=m.CLDR_EOM_DT
                       WHERE f.DW_TRAN_MNTH_END_DT=DATE '2025-03-31' AND m.DW_BRKRG_MNTH_FRM_TODAY_CT<>0"""
    certified_plan = engine.semantics.plan(engine.semantics.contexts['nna_certified'], Asked(time_mode='as_reported'))
    guard = engine.w.gate('wealth', certified_sql, engine.semantics.allowlist(certified_plan), dialect=AUTHORED)
    assert guard['passed'], guard
    expected_certified = float(engine.w.row('wealth', certified_sql, dialect=AUTHORED)[0])
    cases = [
        ("What is the total revenue in June 2025?", "Revenue", 13287.67, ["retail.monthly_revenue"], None),
        ("What is the definition of revenue?", "Revenue", None, ["retail.monthly_revenue"], None),
        ("what is NNA", "Net New Assets", None, None, None),
        ("current NNA for March 2025 as reported", "Current NNA", expected_nna, None, ["Current NNA"]),
        ("NNA for March 2025 as reported", "Certified NNA", expected_certified, None, ["Certified NNA"]),
        ("net new assets for March 2025 as reported", "Certified NNA", expected_certified, None, ["Certified NNA"]),
    ]
    results = []
    for question, term, figure, products, explained in cases:
        answer = worded(combined.ask(question, "analyst_enterprise", products=products), engine)
        if explained is not None:
            assert sorted(d["term"] for d in answer["certified_definitions"]) == explained, answer
        explanation = next(d for d in answer["certified_definitions"] if d["term"] == term)
        assert explanation["definition"] == definitions[term], answer
        assert definitions[term] in answer["answer_text"], answer
        if figure is not None:
            assert answer["behaviour"] == "figure" and abs(answer["figure"] - figure) < 0.001, answer
        else:
            assert answer["behaviour"] in {"cite_certified", "glossary_definition"}, answer
            assert answer["answer_text"].startswith(term + ": " + definitions[term]), answer
        if products:
            ids = set(answer.get("cite") or []) | {c["doc"] for c in answer.get("citations") or []}
            ids.update(explanation["documents"])
            assert all(d["unit"] in {"", "retail"} for d in engine.g.certification(sorted(ids)).values()), answer
            assert "DD-CORPORATE" not in ids, answer
        results.append({"term": term, "figure": answer.get("figure")})
    queried = engine.g.q
    def without_glossary_optional_row(cypher, params=None):
        rows = queried(cypher, params)
        if "OPTIONAL MATCH (d:Document)-[:DEFINES]->(t)" in cypher:
            return [row for row in rows if row["term"] != "Current NNA"]
        return rows
    engine.g.q = without_glossary_optional_row
    recovered = worded(combined.ask("current NNA for March 2025 as reported", "analyst_enterprise"), engine)
    assert recovered["figure"] == expected_nna
    recovered_nna = next(d for d in recovered["certified_definitions"] if d["term"] == "Current NNA")
    assert recovered_nna["definition"] == definitions["Current NNA"]
    assert definitions["Current NNA"] in recovered["answer_text"]
    print(json.dumps(dict(results=results, expected_nna=expected_nna, expected_certified=expected_certified)))
finally:
    engine.close()
''')
    record = tmp_path / "explanation-queries.json"
    output = twin(build, lb, "-", str(script), env={"GRAPHTWIN_RECORD": str(record)})
    observed = json.loads(output.stdout.strip().splitlines()[-1])
    assert observed['expected_nna'] > 0 and observed['expected_certified'] > 0
    assert observed['expected_certified'] != observed['expected_nna']
    assert observed['results'] == [
        {"term": "Revenue", "figure": 13287.67}, {"term": "Revenue", "figure": None},
        {"term": "Net New Assets", "figure": None}, {"term": "Current NNA", "figure": observed["expected_nna"]},
        {"term": "Certified NNA", "figure": observed["expected_certified"]},
        {"term": "Certified NNA", "figure": observed["expected_certified"]}]
    texts = json.loads(record.read_text())
    assert any("MATCH (t:Term) OPTIONAL MATCH (d:Document)-[:DEFINES]->(t)" in text for text in texts)
    assert any(text == "MATCH (t:Term) RETURN t.name AS term, t.definition AS definition" for text in texts)
    ready = [text for text in texts if "$purpose IN c.purposes" in text and "RETURN DISTINCT d.id AS doc" in text]
    assert len(ready) == 1 and "c.readiness <> 'embed-prohibited'" in ready[0]
    assert "RETURN DISTINCT d.id AS doc" in ready[0]


EXPLAIN = '''
import json
from kge.pipeline.profile import resolve
from kge.services.ask.engine.core import Engine
from kge.services.graph import service
engine = Engine.serving(resolve())
try:
    out = []
    for engineer in (False, True):
        for question in ("current NNA by household and business line", "What was certified Q2 2024 NNA by business line?"):
            out.append(service.explore(engine, "analyst_enterprise", question=question, engineer=engineer).model_dump())
        out.append(service.explore(engine, "analyst_enterprise", node="join:account_client_code_finance", engineer=engineer).model_dump())
        out.append(service.explore(engine, "analyst_enterprise", node="term:Net New Assets", engineer=engineer).model_dump())
    print(json.dumps(out, sort_keys=True))
finally:
    engine.close()
'''


def test_the_explained_path_through_the_bigquery_store_is_the_local_stacks(tmp_path):
    """explore_question's explained path, a join's facts and a term's summary (#628) read the same on the BigQuery store,
    on the twin, as on Ladybug: every graph read they make has its BigQuery form."""
    build = scratch_build(tmp_path / "build")
    lb, _ = pointer(build)
    script = tmp_path / "explain.py"
    script.write_text(EXPLAIN)
    local = json.loads(direct(build, str(script)).stdout.strip().splitlines()[-1])
    cloud = json.loads(twin(build, lb, "-", str(script)).stdout.strip().splitlines()[-1])
    assert cloud == local
    assert [h["id"] for h in local[0]["paths"][0]["hops"]][:2] == ["flow_month_end", "flow_account"]
    assert local[6]["hop"]["window"].startswith("wealth.F_NNA_FIN.DW_TRAN_MNTH_END_DT BETWEEN")

def dump(path: Path, schema) -> dict:
    """Every node and edge of the Ladybug graph at path, by table, each property, sorted: a run's times and the random
    part of a decision's id written the same way whatever their value."""
    from kge.adapters.graphstore.ladybug import LadybugStore
    db = LadybugStore().open(path)
    conn = LadybugStore().connect(db)
    stamp = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\+00:00|Z)?")
    decision = re.compile(r"/h[0-9a-f]{12}")

    def norm(v):
        if isinstance(v, str):
            return decision.sub("/h*", stamp.sub("<at>", v))
        if isinstance(v, float):
            return round(v, 9)
        if isinstance(v, list):
            return [norm(x) for x in v]
        return v
    out = {}
    try:
        for n in schema.nodes.values():
            props = list(n.props)
            got = conn.execute(f"MATCH (x:{n.label}) RETURN " + ", ".join(f"x.{p}" for p in props)).get_all()
            out[n.label] = sorted((json.dumps([norm(v) for v in r], default=str) for r in got))
        for name, tables in schema.edges.items():
            for e in tables:
                props = list(e.props)
                ret = ", ".join([f"a.{schema.nodes[e.src].key}", f"b.{schema.nodes[e.dst].key}"] + [f"r.{p}" for p in props])
                got = conn.execute(f"MATCH (a:{e.src})-[r:{name}]->(b:{e.dst}) RETURN {ret}").get_all()
                out[e.table] = sorted((json.dumps([norm(v) for v in r], default=str) for r in got))
    finally:
        conn.close()
        db.close()
    return out


def test_load_pipeline_and_steward_through_the_bigquery_store_give_the_ladybug_graph(tmp_path):
    """Two copies of the build: one loaded, run through the pipeline and decided on as the local stack does, the other
    the same through the BigQuery store on the twin, whose own Ladybug graph it then is. The two graphs hold the same."""
    from kge.adapters.graphstore.gql import Schema
    local = scratch_build(tmp_path / "local", graph=False)
    cloud = scratch_build(tmp_path / "cloud", graph=False)
    prof = profile_of(local)
    artifact = prof.artifacts / prof.client / prof.model_hash()
    script = tmp_path / "decide.py"
    script.write_text(DECIDE)

    direct(local, "-m", "kge.graph.load", "--artifact", str(artifact))
    direct(local, "-m", "kge.pipeline.run")
    direct(local, str(script))
    direct(local, "-m", "kge.pipeline.run")

    lb = tmp_path / "twin" / "graph.ladybug"
    lb.parent.mkdir()
    twin(cloud, lb, str(artifact), "kge.graph.load", "--artifact", str(artifact))
    store = profile_of(cloud).graph_path().with_name("graph.bigquery")
    held = json.loads(store.read_text())
    assert held["store"] == "bigquery" and held["dataset"] == "kge_meridian_graph"
    assert re.fullmatch(f"g{prof.model_hash()[:16]}_[0-9a-f]{{8}}_", held["prefix"])
    twin(cloud, lb, str(artifact), "kge.pipeline.run")
    assert "decided" in twin(cloud, lb, str(artifact), str(script)).stdout
    twin(cloud, lb, str(artifact), "kge.pipeline.run")
    marked = twin(cloud, lb, str(artifact), "kge.graph.release", "--hash", prof.model_hash(), "--mark-loaded")
    assert "LOADED on bigquery" in marked.stdout
    assert "bigquery" in json.loads((store.parent / "LOADED").read_text())
    made = sorted(p.name for p in store.parent.iterdir())
    assert "graph.bigquery" in made and not [n for n in made if n.startswith(("graph.ladybug", "graph.kuzu"))], made

    schema = Schema.from_graph_model(yaml.safe_load((artifact / "graph-model.yaml").read_text()))
    want, got = dump(profile_of(local).graph_path(), schema), dump(lb, schema)
    assert want.keys() == got.keys()
    differ = {t: (len(want[t]), len(got[t])) for t in want if want[t] != got[t]}
    assert differ == {}, differ
    assert sum(len(v) for v in want.values()) > 1000


def test_the_twin_answers_no_query_it_has_no_cypher_twin_for(tmp_path):
    """So every command above ran on the store's translations alone: a query sent any other way would fail the run."""
    from tests.graphtwin import Twin
    t = Twin(tmp_path / "graph.ladybug", None)
    with pytest.raises(AssertionError, match="no Cypher twin"):
        t.post("https://bigquery.googleapis.com/bigquery/v2/projects/p/queries", {"query": "SELECT 1", "queryParameters": []})
