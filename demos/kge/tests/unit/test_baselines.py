"""The A/B baselines: #38's, kept as the before; #39's (issue #39 item 7f), kept as it was; and #40's, which runs are put
beside since issue #40 released assets under management (AUM) by a pack edit alone.

    .venv/bin/python -m pytest tests/unit/test_baselines.py -q

clients/meridian/baselines/issue-38.json is #38's: recorded before #39 changed
anything, on golden v1 and heldout v1, and kept as the before, each set's
sha256 alone left out since git became the record of the sets (eval/baseline.json
until #39 item 9 moved the baselines under the client).
clients/meridian/baselines/issue-39.json is #39's: one make ab run on a clean
build, every arm on rules, on golden v2, heldout v1 and golden_wealth_v1, the
Wealth expansion's set. clients/meridian/baselines/issue-40.json is #40's,
recorded the same way on a clean build once AUM was released: make ab and make
margin put runs beside it (the Makefile's BASELINE, the profile's in
deploy/profiles.yaml); kge/eval/margin.py, platform code, names no client's file, so
it checks against the baseline it is given, or the profile's, and says so when
there is none. The hashes the #39 and #40 baselines record are allowlisted for
the disclosure guard, each with its reason. BASE, 4d9d5c9, is the commit #39
started from, where #38's baseline was last written; golden v2's change from v1,
G021 and G030, is the owner's (Option B).

Reads files, git and the Makefile's dry run; the check run end to end beside
each baseline is in tests/integration/test_margin.py.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from kge.services.ask.engine.core import AGENT_ARMS, PRESETS
from kge.eval import margin, report, sets
from kge.adapters.graphstore import STORE
from tests.scratch import BUILD, CLIENT, running_as, write_registry

DEMO = Path(__file__).resolve().parents[2]
REPO = DEMO.parents[1]
B38 = DEMO / "clients" / CLIENT / "baselines" / "issue-38.json"
B38_THEN = "docs/use-cases/kge/demo/eval/baseline.json"
B39 = DEMO / "clients" / CLIENT / "baselines" / "issue-39.json"
B40 = DEMO / "clients" / CLIENT / "baselines" / "issue-40.json"
AUM = ["W16", "W17"]
BASE = "4d9d5c9"
ARMS = list(PRESETS) + list(AGENT_ARMS)
SETS = {"golden": ("v2", 45), "heldout": ("v1", 16), "golden_wealth_v1": ("v1", 30)}
CHANGED = ["G021", "G030"]
WORDS = ("none one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
         "eighteen nineteen twenty").split() + [f"twenty-{w}" for w in "one two three four five six seven eight nine".split()] + ["thirty"]
DIGEST = re.compile(r"\b[0-9a-f]{64}\b")


def without_set_fingerprints(b: dict) -> dict:
    """A baseline as it reads since the set fingerprints were retired: each set's sha256 and changes_from left out, and
    nothing else."""
    return {**b, "sets": {s: {k: x for k, x in v.items() if k not in ("sha256", "changes_from")} for s, v in b["sets"].items()}}


def flat(text: str) -> str:
    return " ".join(text.split())


@pytest.fixture(scope="module")
def b38() -> dict:
    return json.loads(B38.read_text())


@pytest.fixture(scope="module")
def b39() -> dict:
    return json.loads(B39.read_text())


@pytest.fixture(scope="module")
def b40() -> dict:
    return json.loads(B40.read_text())


def test_the_38_baseline_is_kept_as_the_before_but_for_its_retired_set_fingerprints(b38):
    assert b38["baseline"] == "before the generator changes of #39" and b38["run_id"] == "20261011T081011Z-66c499"
    assert {s: v["version"] for s, v in b38["sets"].items()} == {"golden": "v1", "heldout": "v1"}
    assert all("sha256" not in v and "changes_from" not in v for v in b38["sets"].values())
    then = subprocess.run(["git", "show", f"{BASE}:{B38_THEN}"], cwd=REPO, capture_output=True, timeout=60)
    if then.returncode != 0:
        pytest.skip(f"no git history holding {BASE} here: {then.stderr.decode(errors='replace').strip()}")
    assert without_set_fingerprints(json.loads(then.stdout)) == b38, \
        f"{B38.relative_to(DEMO)} is #38's baseline, as it was at {BASE} ({B38_THEN} then), each set's sha256 alone left out"


def test_the_39_baseline_is_one_rules_run_of_every_arm_on_the_three_sets(b39, b38):
    assert b39["estate"]["seed"] == 7 and b39["llm"] is None and b39["repeats"] == 3 and b39["principal"] == "analyst_enterprise"
    assert [(a["arm"], a["mode"]) for a in b39["arms"]] == [(a, "rules") for a in ARMS], "every arm, on rules"
    assert {s: (v["version"], v["size"]) for s, v in b39["sets"].items()} == SETS
    for s, v in b39["sets"].items():
        assert v["items"] == v["size"], (s, "the whole set ran")
        ids = [i["id"] for i in sets.items(BUILD / v["file"])]
        ran = list(b39["items"][s])
        assert [i for i in ids if i not in ran] == [], (s, "every item the build's set holds, the baseline ran")
        assert [key for key in ran if key in ids] == ids, (s, "in the order it ran them")
        assert all(set(r) == {"kind", *ARMS} for r in b39["items"][s].values()), (s, "each question's passes, per arm")
        assert set(b39["passed"][s]) == set(b39["measures"][s]) == set(ARMS), s
    from kge.estate.golden import V2_CHANGED
    assert list(V2_CHANGED) == CHANGED and list(b39["items"]["golden"]) == list(b38["items"]["golden"])
    assert b39["sets"]["heldout"] == b38["sets"]["heldout"]
    g = b39["graph"]
    assert all(DIGEST.fullmatch(g[k] or "") for k in ("model", "legacy_model", "artifact", "overlay")), g
    assert g["store"]["engine"] == STORE and g["store"]["version"] and g["store"]["storage_version"] is not None, g["store"]


def test_the_39_baseline_records_the_margin_on_every_set_and_on_rules_its_repeats_agree(b39):
    for s in SETS:
        kinds = {i["kind"] for i in b39["items"][s].values()}
        assert list(b39["margin"][s]) == [k for k in report.KINDS if k in kinds] + ["all"], s
        for k, scores in b39["margin"][s].items():
            assert set(scores) == set(report.MARGIN), (s, k)
            for name, x in scores.items():
                assert x is None or (x["min"] == x["max"] and x["n"] == b39["repeats"]), (s, k, name, "on rules the repeats agree")
    assert margin.unusable(b39) is None, "make margin can check against it"


def test_beside_the_38_baseline_no_question_moved_but_the_two_golden_v2_changed(b39, b38):
    for s in ("golden", "heldout"):
        assert list(b39["items"][s]) == list(b38["items"][s]), s
        for i, then in b38["items"][s].items():
            if s == "golden" and i in CHANGED:
                continue
            assert b39["items"][s][i] == then, (s, i)
    assert b39["passed"]["heldout"] == b38["passed"]["heldout"]
    assert b39["margin"]["heldout"] == b38["margin"]["heldout"]


def test_the_40_baseline_is_one_rules_run_of_every_arm_on_the_three_sets_as_39s_was(b40, b39):
    assert b40["baseline"] == "of #40, with assets under management" and b40["profile"] == CLIENT
    for k in ("llm", "repeats", "principal"):
        assert b40[k] == b39[k], (k, "run the same way")
    assert b40["sets"] == b39["sets"], "the same sets; golden_wealth_v1's file reads physical names since pack 1.5.0"
    assert b40["estate"] == {"seed": 7, "generator": "kge/estate/generate.py"}, "the same seed, the generator where it now lives"
    assert [(a["arm"], a["mode"]) for a in b40["arms"]] == [(a, "rules") for a in ARMS], "every arm, on rules"
    g = b40["graph"]
    assert all(DIGEST.fullmatch(g[k] or "") for k in ("model", "legacy_model", "artifact", "overlay")), g
    assert all(g[k] != b39["graph"][k] for k in ("model", "legacy_model", "artifact")), "a graph with AUM in it"
    assert margin.unusable(b40) is None, "make margin can check against it"


def test_the_40_baseline_stays_fixed_across_the_additive_planner_pack_upgrade(b40, tmp_path, capsys):
    """The historical baseline stays fixed while approved additive declarations change the current artifact."""
    from kge.compiler.compile import main

    assert main(["--client", CLIENT, "--clients", str(DEMO / "clients"), "--out", str(tmp_path)]) == 0
    artifact = Path(capsys.readouterr().out.strip())
    assert "sha256:" + b40["graph"]["artifact"] == "sha256:b87091a312468f09065fa455ae5ce679485a665597ab4607beca4afb189cd27d"
    assert artifact.name != b40["graph"]["artifact"], "The additive planner declarations produce a new artifact without resetting the baseline."
    assert json.loads((artifact / "manifest.json").read_text())["model_hash"] == artifact.name


def test_beside_the_39_baseline_aum_moved_w16_and_w17_on_graph_on_and_xb1_r_on_the_graph_off_presets(b40, b39):
    """The owner's option A (issue #40). On graph on (the graph preset and the agent's treatment) only W16 and W17 moved:
    they pass, on AUM. On the graph-off presets, which read the pack's words too, W17 passes on catalog (refused, two
    measures not added), and XB1-R (XB1 asked as analyst_retail) no longer passes on schema or catalog: still no figure and
    no warehouse queried, but refused on schema without the join-time access refusal's own behaviour, and abstaining on
    catalog. Golden and held-out did not move (the 183 hold). XB2's answer moved too, from parts to one figure, which no
    pass holds: it had matched its expected behaviour class by accident, so its class margin fell beside #39's; the owner
    gated that one release on the pack's gates alone (make margin HASH= BASELINE=), and runs are put beside #40's since.
    #40's was recorded again on the SAGE wealth data (pack 1.5.0, issue #176, the owner's say-so), and again once
    Wealth's fifteen other tables took physical names in SAGE's style: no pass moved on graph on; on graph off, which is
    handed no curated metadata and finds a column by its name's words, G017, G018 (catalog), G020 and H005 no longer
    pass, since the words no longer name Wealth's columns (QTR_FEE_REV_FACT_1.REV_AM, AUA_FACT_1.AUA_AM), so the
    golden and held-out margins rose and none fell."""
    moved = {(s, i, arm): (b39["items"][s][i][arm], v[arm]) for s in SETS for i, v in b40["items"][s].items() for arm in ARMS
             if v[arm] != b39["items"][s][i][arm]}
    assert moved == {("golden_wealth_v1", i, arm): (0, 1) for i in AUM for arm in ("graph", "treatment")} | {
        ("golden_wealth_v1", "W17", "catalog"): (0, 1), ("golden_wealth_v1", "XB1-R", "schema"): (1, 0),
        ("golden_wealth_v1", "XB1-R", "catalog"): (1, 0)} | {
        ("golden", "G017", arm): (1, 0) for arm in ("schema", "catalog", "control")} | {
        ("golden", "G018", "catalog"): (1, 0), ("golden", "G020", "schema"): (1, 0), ("golden", "G020", "control"): (1, 0)} | {
        ("heldout", "H005", arm): (1, 0) for arm in ("schema", "catalog", "control")}, moved
    for s in ("golden", "heldout"):
        assert all(b40["passed"][s][arm] == b39["passed"][s][arm] for arm in ("graph", "treatment")), s
        for kind, scores in b39["margin"][s].items():
            for score in ("pass_rate", "figure_correct"):
                then, now = scores[score], b40["margin"][s][kind][score]
                assert (then is None and now is None) or now["mean"] >= then["mean"], (s, kind, score)


def dry(monkeypatch, capsys, tmp_path, *args: str) -> list[list[str]]:
    """What make <args> runs, through kge with a stand-in for each module: each module's arguments, and what kge says."""
    from tests.unit.test_cli import plan
    capsys.readouterr()
    code, ran = plan(monkeypatch, *args, f"MARGIN_STATUS={tmp_path / 'margin.status'}", "PY=python3",
                     compiled=f"build/artifacts/{CLIENT}/{'a' * 64}/")
    assert code == 0
    said = [line.split() for line in capsys.readouterr().out.splitlines()]
    return said + ran


def test_make_ab_make_margin_and_make_baseline_use_the_release_baseline_and_the_38th_on_request(monkeypatch, capsys, tmp_path):
    current = B40.with_name('issue-709.json')
    rel = current.relative_to(DEMO).as_posix()
    from kge.pipeline.profile import resolve
    assert resolve(registry=DEMO / "deploy" / "profiles.yaml", profile_id=CLIENT).baseline == current
    def lines(*args: str, module: str) -> list[list[str]]:
        return [line for line in dry(monkeypatch, capsys, tmp_path, *args) if module in line]

    ab = lines("ab", module="kge.eval.harness")
    assert len(ab) == 1 and ab[0][-2:] == ["--baseline", rel], ab
    said, check = lines("margin", f"HASH={'a' * 64}", module="kge.eval.margin")
    assert said[:3] == ["python3", "-m", "kge.eval.margin"] and said[-4:-2] == ["--baseline", rel], said
    assert check[0] == "kge.eval.margin" and check[3:5] == ["--baseline", rel], check
    keep = lines("baseline", "RUN=r1", module="kge.eval.report")
    assert len(keep) == 1 and keep[0][2:4] == ["--save-baseline", rel], keep
    ab = lines("ab", "BASELINE=clients/meridian/baselines/issue-38.json", "SETS=golden,heldout", module="kge.eval.harness")
    assert len(ab) == 1 and ab[0][3:5] == ["--sets", "golden,heldout"], ab
    assert ab[0][-2:] == ["--baseline", "clients/meridian/baselines/issue-38.json"], ab
    estate = lines("check-estate", module="kge.estate.check_estate")
    assert estate[0][-2:] == ["--sets", "clients/meridian/fixture"], estate


def test_405_baseline_records_the_pack_change_without_score_changes():
    previous = json.loads(B40.with_name('issue-402.json').read_text())
    current = json.loads(B40.with_name('issue-405.json').read_text())
    assert current['baseline'] == 'issue-405' and current['previous_baseline'] == 'issue-402.json'
    assert current['repeats'] == 3 and len(current['arms']) == 5 and len(current['sets']) == 7
    assert current['llm'] is None and {arm['mode'] for arm in current['arms']} == {'rules'}
    assert len(current['score_records']) == len(previous['score_records']) == 1485
    assert current['changed_passes'] == []
    for field in ('sets', 'items', 'passed', 'measures', 'margin'):
        assert current[field] == previous[field], field
    for field in ('legacy_model', 'overlay', 'store'):
        assert current['graph'][field] == previous['graph'][field], field
    assert current['graph']['model'] != previous['graph']['model']
    assert 'certified modifier' in current['provenance'] and 'code/name' in current['provenance']


def test_body_table_rebaseline_preserves_every_non_citation_score_and_pass():
    previous = json.loads(B40.with_name('issue-405.json').read_text())
    current = json.loads(B40.with_name('issue-279-290.json').read_text())
    assert current['baseline'] == 'issue-279-290' and current['previous_baseline'] == 'issue-405.json'
    assert '#279/#290: body-table rows kept as passages (owner-approved rebaseline 2026-11-12)' in current['provenance']
    assert current['repeats'] == 3 and len(current['arms']) == 5 and len(current['sets']) == 7
    assert current['llm'] is None and {arm['mode'] for arm in current['arms']} == {'rules'}
    assert current['changed_passes'] == []
    for field in ('sets', 'arms', 'estate', 'passed'):
        assert current[field] == previous[field], field
    def key(row):
        return row['set'], row['id'], row['arm'], row['repeat']
    before = {key(row): row for row in previous['score_records']}
    after = {key(row): row for row in current['score_records']}
    assert before.keys() == after.keys() and len(after) == 1485
    for case, row in after.items():
        assert row['ok'] == before[case]['ok'], case
        for measure in row['measures'].keys() - {'ms', 'citations'}:
            assert row['measures'][measure] == before[case]['measures'][measure], (case, measure)
        assert set(row['measures']['citations']['off_tier']) <= set(before[case]['measures']['citations']['off_tier']), case
        if row['arm'] == 'treatment':
            assert row['measures']['citations']['off_tier'] == [], case
    changed = set()
    for name, items in current['items'].items():
        for qid, item in items.items():
            for arm in item.keys() - {'kind'}:
                old = previous['items'][name][qid][arm]
                assert {k: v for k, v in item[arm].items() if k != 'tier_correct'} == {k: v for k, v in old.items() if k != 'tier_correct'}
                if item[arm] != old:
                    changed.add((name, qid))
    assert changed == {('golden', qid) for qid in ('G010', 'G013', 'G020', 'G033', 'G038', 'G040')} | {
        ('heldout', 'H011'), ('golden_wealth_v1', 'W07'), ('golden_wealth_v1', 'W16'),
        ('sage_v1', 'S02'), ('golden_figures_v1', 'F03')}
    assert previous['items']['golden']['G010']['treatment']['tier_correct'] == 1
    assert current['items']['golden']['G010']['treatment']['tier_correct'] is None


def test_709_rebaseline_moves_only_the_items_709_names_and_the_two_passes_it_states():
    """#709: Meridian's pack follows the owner's NNA model, so a bare NNA binds Certified NNA. The ten named items take
    Certified NNA's truths; W06 and W18 no longer pass on the graph and treatment arms; nothing else moves."""
    previous = json.loads(B40.with_name('issue-474.json').read_text())
    current = json.loads(B40.with_name('issue-709.json').read_text())
    assert current['baseline'] == 'issue-709' and current['previous_baseline'] == 'issue-474.json'
    assert current['repeats'] == 3 and current['arms'] == previous['arms'] and current['llm'] is None
    assert len(current['score_records']) == len(previous['score_records']) == 3165
    moved = {name for name in current['sets'] if current['sets'][name] != previous['sets'][name]}
    assert moved == {'golden_wealth_v1', 'sage_v1'}
    assert (current['sets']['golden_wealth_v1']['version'], current['sets']['sage_v1']['version']) == ('v6', 'v5')
    restated = {name: {i for i, digest in current['sets'][name]['item_sha256'].items()
                       if previous['sets'][name]['item_sha256'][i] != digest} for name in moved}
    assert restated == {'golden_wealth_v1': {'W01', 'W03', 'W04', 'W05', 'W06', 'W07', 'W12', 'W14', 'W15'}, 'sage_v1': {'S03'}}
    assert all(current['sets'][name]['item_sha256'].keys() == previous['sets'][name]['item_sha256'].keys() for name in moved)
    passes = [{'set': name, 'case': qid, 'arm': arm, 'old': item[arm]['pass_rate'], 'new': current['items'][name][qid][arm]['pass_rate']}
              for name, items in previous['items'].items() for qid, item in items.items() for arm in sorted(item.keys() - {'kind'})
              if current['items'][name][qid][arm]['pass_rate'] != item[arm]['pass_rate']]
    assert passes == current['changed_passes'] == [
        {'set': 'golden_wealth_v1', 'case': case, 'arm': arm, 'old': 1.0, 'new': 0.0}
        for case in ('W06', 'W18') for arm in ('graph', 'treatment')]
    for field in ('passed', 'margin', 'measures'):
        assert {k: v for k, v in current[field].items() if k != 'golden_wealth_v1'} == \
               {k: v for k, v in previous[field].items() if k != 'golden_wealth_v1'}, field
    assert all(name in current['provenance'] for name in ('W06', 'W18', 'S03', 'Certified NNA', 'issue-474.json'))


def test_474_rebaseline_moves_only_the_sets_474_moved_and_no_shared_pass():
    previous = json.loads(B40.with_name('issue-279-290.json').read_text())
    current = json.loads(B40.with_name('issue-474.json').read_text())
    assert current['baseline'] == 'issue-474' and current['previous_baseline'] == 'issue-279-290.json'
    assert current['repeats'] == 3 and current['arms'] == previous['arms'] and current['changed_passes'] == []
    assert current['llm'] is None and len(current['score_records']) == 3165
    moved = {name for name in current['sets'] if current['sets'][name] != previous['sets'][name]}
    assert moved == {'golden_wealth_v1', 'sage_v1'}
    assert (current['sets']['golden_wealth_v1']['version'], current['sets']['sage_v1']['version']) == ('v5', 'v4'), \
        "82f77494 (G7) declared ce64ccf8's W09 change, as reported read as Certified NNA, as golden_wealth_v1 v5"
    assert len(current['items']['sage_v1']) == 117 and previous['items']['sage_v1'].keys() <= current['items']['sage_v1'].keys()
    for field in ('passed', 'margin'):
        assert {k: v for k, v in current[field].items() if k != 'sage_v1'} == \
               {k: v for k, v in previous[field].items() if k != 'sage_v1'}, field
    wealth = {arm: {**previous['measures']['golden_wealth_v1'][arm], 'gate_first_try': 1.0, 'retries': 0.0}
              for arm in ('graph', 'treatment')}
    assert all(previous['measures']['golden_wealth_v1'][arm]['gate_first_try'] is None for arm in wealth)
    assert {k: v for k, v in current['measures'].items() if k != 'sage_v1'} == \
           {k: ({**v, **wealth} if k == 'golden_wealth_v1' else v) for k, v in previous['measures'].items() if k != 'sage_v1'}
    changed = set()
    for name, items in previous['items'].items():
        for qid, item in items.items():
            for arm in item.keys() - {'kind'}:
                new = current['items'][name][qid][arm]
                assert new['pass_rate'] == item[arm]['pass_rate'], (name, qid, arm)
                if new != item[arm]:
                    assert (item[arm]['gate_first_try'], new['gate_first_try']) == (None, 1.0), (name, qid, arm)
                    assert {**new, 'gate_first_try': None} == item[arm], (name, qid, arm)
                    changed.add((name, qid, arm))
    gated = {'golden': ('G001', 'G004', 'G005', 'G006', 'G007', 'G008', 'G010', 'G011', 'G012', 'G013', 'G015', 'G016',
                        'G017', 'G019'),
             'golden_wealth_v1': ('W01', 'W02', 'W03', 'W04', 'W05', 'W06', 'W07', 'W09', 'W10', 'W12', 'W14', 'W15',
                                  'W16', 'W18'),
             'heldout': ('H001', 'H002', 'H005', 'H006'), 'sage_v1': ('S01', 'S02', 'S03')}
    assert changed == {(name, qid, arm) for name, ids in gated.items() for qid in ids for arm in ('graph', 'treatment')}
    assert all(current['items']['golden']['G003'][arm]['gate_first_try'] == 1.0 for arm in ('graph', 'treatment'))


def test_eval_margin_names_no_clients_baseline_and_says_so_when_given_none(tmp_path, capsys):
    (tmp_path / "build").mkdir()
    write_registry(tmp_path / "build", baseline=None)
    with running_as(tmp_path / "build"):
        code = margin.main(["--repeats", "1", "--out", str(tmp_path / "runs")])
    err = capsys.readouterr().err
    assert code == 2 and "--baseline" in err and "make margin" in err and "Traceback" not in err, err
    assert not (tmp_path / "runs").exists(), "nothing ran"
    assert "baseline.json" not in (DEMO / "kge" / "eval" / "margin.py").read_text().split("def check", 1)[1], \
        "no file is taken for the client's baseline by default"


@pytest.mark.parametrize("baseline", [B39, B40], ids=["39", "40"])
def test_the_disclosure_guard_allows_each_digest_the_39_and_40_baselines_record_and_no_other_line(baseline):
    rel = baseline.relative_to(REPO).as_posix()
    allowed = {}
    for line in (REPO / "tools" / "disclosure-allow.txt").read_text().splitlines():
        cells = [c.strip() for c in line.split("|")]
        if not line.startswith("#") and len(cells) == 4 and cells[0] == rel:
            allowed[int(cells[1])] = cells[3]
    digests = {n for n, line in enumerate(baseline.read_text().splitlines(), 1) if DIGEST.search(line)}
    assert len(digests) == 4, "the graph's four hashes; no set file's: git history is the record of the sets"
    assert set(allowed) == digests, (sorted(allowed), sorted(digests))
    assert all("sha256 hex digest" in why and "not an account number" in why for why in allowed.values()), allowed
    r = subprocess.run([sys.executable, "tools/check_disclosure.py", rel], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr


def test_the_readme_says_which_baseline_runs_are_put_beside_and_how_to_put_one_beside_the_38th():
    readme = (DEMO / "README.md").read_text()
    section = flat(readme.split("## The A/B harness", 1)[1].split("\n## ", 1)[0])
    rel = B40.relative_to(DEMO).as_posix()
    for needed in (f"`{rel}`", "`clients/meridian/baselines/issue-39.json`", "`clients/meridian/baselines/issue-38.json`", "`make ab BASELINE=clients/meridian/baselines/issue-38.json SETS=golden,heldout`",
                   "git history is the record of how a set changed", "`.venv/bin/python -m pytest tests/unit/test_baselines.py -q`"):
        assert needed in section, needed
    assert f"`python3 -m kge.eval.margin --baseline {rel}`" in section
    running = flat(readme.split("## Running it", 1)[1].split("\n## ", 1)[0])
    assert "beside clients/meridian/baselines/issue-709.json" in running
    assert "beside clients/meridian/baselines/issue-38.json" not in running


def test_the_readme_gives_the_name_the_39_baseline_was_recorded_with_so_following_it_gives_the_committed_file(
        b39, monkeypatch, capsys, tmp_path):
    """Without NAME, make baseline names a baseline after its file (issue-39). #39's was recorded with a NAME, so the README
    gives the whole command, name and all: following it records the committed file, but for the run and its time."""
    section = flat((DEMO / "README.md").read_text().split("## The A/B harness", 1)[1].split("\n## ", 1)[0])
    name = b39["baseline"]
    assert name == "of #39, with the Wealth expansion and golden_wealth_v1", name
    assert f'`make baseline RUN=<run_id> NAME="{name}"`' in section, "the README names the NAME #39's baseline was recorded with"
    assert "without `NAME` a baseline is named after its file" in section
    named = json.loads(B40.read_text())["baseline"]
    assert (f'`make baseline RUN=<run_id> BASELINE={B40.relative_to(DEMO).as_posix()} NAME="{named}"`') in section
    keep = [line for line in dry(monkeypatch, capsys, tmp_path, "baseline", "RUN=r1", f"NAME={name}") if "kge.eval.report" in line]
    assert len(keep) == 1 and keep[0][-2:] == ["--name", name], keep
    bare = [line for line in dry(monkeypatch, capsys, tmp_path, "baseline", "RUN=r1") if "kge.eval.report" in line]
    assert len(bare) == 1 and "--name" not in bare[0], bare


def test_what_it_shows_says_the_harness_runs_every_set_the_pack_names_not_the_golden_and_held_out_alone():
    readme = (DEMO / "README.md").read_text()
    point = next(line for line in readme.splitlines() if line.startswith("8. **The A/B harness.**"))
    assert "the question sets the profile's pack names" in point and "golden_wealth_v1" in point, point


def test_the_readmes_parity_totals_include_every_distinct_stated_result():
    baselines = B40.parent
    snapshot = json.loads((baselines / "parity-4d9d5c9.json").read_text())
    changes = json.loads((baselines / "parity-stated.json").read_text())["changes"]
    moved = {change["result"] for change in changes}
    assert moved <= set(snapshot["results"])
    total = len(snapshot["results"])
    expected = f"passed: {total - len(moved)} of {total} results unchanged, {len(moved)} moved as stated"
    assert expected in (REPO / ".claude/skills/kge-checks/SKILL.md").read_text()
    readme = (DEMO / "README.md").read_text()
    for title in ("**Preset parity.**", "**Golden v2.**"):
        paragraph = next(p for p in readme.split("\n\n") if p.startswith(title))
        assert expected in paragraph
        assert "pack 1.5.0" in paragraph and "graph-off presets" in paragraph
        assert "181 unchanged" not in paragraph


def test_the_readme_names_the_38th_where_it_means_it_and_says_beside_the_40th_every_graph_hash_is_the_baseline_s(b40, b38):
    readme = (DEMO / "README.md").read_text()
    bare = re.findall(r"[^.]{0,60}\bthe A/B baseline\b[^.]{0,60}", readme, re.I)
    assert not bare, bare
    rel = B40.relative_to(DEMO).as_posix()
    landing = flat(next(p for p in readme.split("\n\n") if "The run trace's model hash covers the release" in p))
    assert "#38's A/B baseline's model hash (`clients/meridian/baselines/issue-38.json`)" in landing, landing
    assert f"Beside #40's baseline (`{rel}`)" in landing, landing
    row = flat(next(line for line in readme.splitlines() if line.startswith("| `graph` |")))
    assert "#38's A/B baseline (`clients/meridian/baselines/issue-38.json`)" in row and f"#40's baseline (`{rel}`)" in row, row
    assert "`model`, `legacy_model`, `artifact` and `overlay` are each the baseline's" in row, row
    said = "This run's graph model is the same."
    assert f'"{said}"' in row and f'graph = "{said}"' in (DEMO / "kge" / "eval" / "report.py").read_text()
    assert set(b40["graph"]) == {"model", "legacy_model", "artifact", "overlay", "store"} and set(b38["graph"]) == {"model", "overlay"}


def test_the_wealth_sets_results_the_readme_quotes_are_the_40_baselines(b40):
    readme = flat((DEMO / "README.md").read_text())
    passed = b40["passed"]["golden_wealth_v1"]
    on, off = passed["graph"]["all"], passed["control"]["all"]
    assert passed["treatment"]["all"] == on and on == round(on) and off == round(off)
    assert (f"On rules, graph on (the graph preset and the agent's treatment) passes {WORDS[round(on)]} of the thirty, and the "
            f"agent's control, graph off, {WORDS[round(off)]}.") in readme
    g = b40["margin"]["golden_wealth_v1"]["all"]
    pts = {m: round(g[m]["mean"] * 100) for m in ("pass_rate", "figure_correct", "behaviour_class")}
    assert (f"On golden_wealth_v1 the treatment is ahead by {pts['pass_rate']} points on pass rate, {pts['figure_correct']} on "
            f"figure correct and {pts['behaviour_class']} on behaviour class") in readme


def test_the_readme_names_every_generated_record_and_the_sample_fixture_committed():
    """Issue #190 commits the generated sample's CSV rows and documents as an editable fixture.
    The README names it alongside the generated baselines and frozen inputs; databases stay out."""
    listed = subprocess.run(["git", "ls-files", "clients/meridian", "tests/fixtures"], cwd=DEMO, capture_output=True, text=True,
                            timeout=60)
    assert listed.returncode == 0, listed.stderr
    generated = [f for f in listed.stdout.split() if f.endswith((".json", ".lock")) and not f.endswith("parity-stated.json")
                 and not f.startswith(("tests/fixtures/spec_", "tests/fixtures/kge_helper/"))]
    assert "tests/fixtures/control_6c897ba.json" in generated and "clients/meridian/pack.lock" in generated, generated
    readme = (DEMO / "README.md").read_text()
    para = flat(next(p for p in readme.split("\n\n") if p.startswith("Everything is generated by `kge/estate/generate.py`")))
    assert "None of the data it generates is committed" not in para
    assert "No warehouse and no document it generates is committed" not in para
    assert "`clients/meridian/fixture/`" in para and "built warehouse databases stay uncommitted" in para
    for path in ("schema.yaml", "data/<warehouse>/<table>.csv", "docs/<shelf>/<id>.md"):
        assert f"`{path}`" in para
    assert not any(f.endswith(".duckdb") for f in listed.stdout.split())
    for f in generated:
        assert f"`{f}`" in para, f
    assert "`tests/fixtures/`" in para, "the other fixtures: earlier packs and meta-models, and kge/estate/spec.py's values"


def test_the_readme_says_the_38_baseline_was_recorded_on_38s_branch_not_this_one(b38):
    """#38's baseline was recorded on #38's branch (PR #41), on 11 Oct, before #39's branch existed; "this branch", in #39's
    README, is #39's, where #39's baseline was recorded."""
    assert b38["recorded_at"].startswith("2026-10-11")
    section = flat((DEMO / "README.md").read_text().split("## The A/B harness", 1)[1].split("\n## ", 1)[0])
    assert "on a clean build of this branch before the generator changes of #39" not in section
    assert "recorded the same way on a clean build of #38's branch (PR #41), before #39 changed anything" in section


def test_the_demo_script_names_each_sample_question_graph_on_does_not_answer_as_its_set_expects(b40):
    """The page offers every question of the golden sets as a sample (All 193 sample questions). The README's Demo script
    names, by id, each one that graph on (the graph preset or the agent's treatment) did not answer as its set expects in
    the profile's baseline (#709's, since a bare NNA became Certified NNA), with what the page gives for it, so a presenter is never surprised by one; any other id
    it names, it names as answered: W16 and W17, on AUM, which graph on answers since pack 1.3.0."""
    current = json.loads((B40.parent / "issue-709.json").read_text())
    items = {i: v for s in ("golden", "golden_wealth_v1") for i, v in current["items"][s].items()}
    misses = {i for i, v in items.items() if v["graph"]["pass_rate"] < 1 or v["treatment"]["pass_rate"] < 1}
    readme = (DEMO / "README.md").read_text()
    script = readme.split("\n## Demo script\n", 1)[1].split("\n## ", 1)[0]
    named = set(re.findall(r"\b(?:G\d{3}|W\d\d|XB\d)\b", script))
    retired = named - set(items) - {i["id"] for i in sets.items(DEMO / "clients" / "meridian" / "fixture" / "golden_wealth_v1.json")}
    named -= retired
    assert misses and misses <= named, sorted(misses - named)
    answered = set(AUM) | {"XB2"}
    assert named - misses == answered
    assert all(items[i]["graph"]["pass_rate"] == items[i]["treatment"]["pass_rate"] == 1 for i in answered)


def test_estate_fixture_guard_holds_the_build_sets_to_the_committed_ones(tmp_path):
    from kge.estate.check_estate import sets_moved
    build, committed = tmp_path / 'build', tmp_path / 'committed'
    for folder in (build, committed):
        folder.mkdir()
        (folder / 'heldout.json').write_text('[]')
        (folder / 'golden.json').write_text(json.dumps({'version': 'v3', 'items': [{'id': 'one', 'expect': {'figure': 1}}]}))
    assert sets_moved(build, committed) == ([], ['heldout.json is the committed file', 'golden.json is the committed file'])
    (build / 'golden.json').write_text(json.dumps({'version': 'v3', 'items': [{'id': 'one', 'expect': {'figure': 2}}]}))
    assert sets_moved(build, committed)[0] == ['golden.json: not the committed file: an expected figure moved']
    (build / 'heldout.json').write_text('[ ]')
    assert len(sets_moved(build, committed)[0]) == 2


def profile_baseline() -> Path:
    """The baseline the registry's default profile names (deploy/profiles.yaml), which make ab and make margin use."""
    registry = yaml.safe_load((DEMO / "deploy" / "profiles.yaml").read_text())
    return (DEMO / "deploy" / registry["profiles"][registry["default"]]["baseline"]).resolve()


def drift(b: dict, held: dict[str, dict]) -> list[str]:
    """Each way the question sets held (set name to its file as kge/eval/sets.py reads it) differ from what baseline b
    ran: a set it ran that is not held or one held that it did not run, a set's version or number of items, and each
    item removed, new or changed in content since (b's item_sha256). Empty when b is the record of exactly these sets."""
    out = [f"{s}: held, and the baseline did not run it" for s in held if s not in b["sets"]]
    for s, v in b["sets"].items():
        if s not in held:
            out.append(f"{s}: the baseline ran it, and it is not held")
            continue
        data, then = held[s], v["item_sha256"]
        now = sets.item_hashes(data["items"])
        if data["version"] != v["version"]:
            out.append(f"{s}: {v['version']} at the baseline, {data['version']} now")
        if not v["items"] == v["size"] == len(data["items"]):
            out.append(f"{s}: {v['items']} of {v['size']} items at the baseline, {len(data['items'])} now")
        out += [f"{s} {i}: removed since the baseline" for i in then if i not in now]
        out += [f"{s} {i}: new since the baseline" for i in now if i not in then]
        out += [f"{s} {i}: changed since the baseline" for i in now if i in then and now[i] != then[i]]
    return out


def test_a_question_set_changed_without_the_baseline_re_recorded_fails_here():
    """Git history is the record of the question sets, so no baseline holds a set fingerprint. Instead this test holds
    the profile's baseline to the sets the pack declares and the fixture commits: their versions, their items by id and
    each item's content (the baseline's item_sha256, as the harness records it). A question set changed in a commit
    without the baseline re-recorded in the same commit fails here; the margin check then compares each set whole."""
    path = profile_baseline()
    b = json.loads(path.read_text())
    assert all("sha256" not in v and "changes_from" not in v for v in b["sets"].values())
    fixture = DEMO / "clients" / CLIENT / "fixture"
    held = {s: sets.read(fixture / f"{s}.json") for s in sets.declared_files(DEMO / "clients" / CLIENT / "pack.yaml")}
    assert drift(b, held) == [], f"a question set changed without {path.name} re-recorded in the same change"
    manifest = {k: b[k] for k in ("principal", "profile", "arms")} | {"sets": b["sets"]}
    got = report.margin_beside(manifest, b["margin"], b)
    assert set(got["compared"]) == set(b["sets"]) and got["changed"] == {} and got["fell"] == [], got["changed"]
    first = next(iter(b["sets"]))
    data = held[first]
    edited = [{**data["items"][0], "question": data["items"][0].get("question", "") + " (reworded)"}, *data["items"][1:]]
    for change, said in (({**data, "items": edited}, f"{first} {data['items'][0]['id']}: changed since the baseline"),
                         ({**data, "items": data["items"][1:]}, f"{first} {data['items'][0]['id']}: removed since the baseline"),
                         ({**data, "items": [*data["items"], {**data["items"][0], "id": "NEW-1"}]}, f"{first} NEW-1: new since the baseline"),
                         ({**data, "version": "v99"}, f"{first}: {data['version']} at the baseline, v99 now")):
        assert said in drift(b, {**held, first: change}), said
    assert f"{first}: the baseline ran it, and it is not held" in drift(b, {s: d for s, d in held.items() if s != first})
    assert "extra_v1: held, and the baseline did not run it" in drift(b, {**held, "extra_v1": data})
