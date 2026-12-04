"""All input refusals are collected without changing the client's files or estate."""
from dataclasses import asdict, replace
import hashlib
import json
import shutil

import pytest
import yaml

from kge.compiler.pack import Finding
from kge.estate import upfront
from kge.eval import sets
from kge.adapters.appstate import access_state
from kge.pipeline.profile import Profile
from kge.pipeline.settings import ROOT
from kge.ports import EstateLimits


class Estate:
    """Only validation exists: any warehouse access or build fails the test."""

    def __init__(self, limit=None):
        self.limit, self.types = limit, []

    def limits(self):
        return EstateLimits(self.limit, 63)

    def refuses_type(self, value):
        self.types.append(value)
        return f"type {value} is refused" if value == "UNSUPPORTED" else None

    def refuses_schema(self, unit, statements):
        return None

    def refuses_key_type(self, value):
        return None


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, sort_keys=False))


def json_put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def edit(path, change):
    value = yaml.safe_load(path.read_text())
    change(value)
    put(path, value)


def snapshot(root):
    return {p.relative_to(root).as_posix(): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in root.rglob("*") if p.is_file()}


def grants(prof, rows):
    state = access_state(prof)
    for row in state.access_grants():
        state.access_delete(row["username"], by="operator@example.com", via="job")
    for username, roles in rows.items():
        state.access_put({"username": username, "name": username, "roles": roles}, by="operator@example.com", via="job")


@pytest.fixture
def client(tmp_path, monkeypatch):
    prof = Profile("acme", "acme", tmp_path / "clients", tmp_path / "artifacts", tmp_path / "stores",
                   tmp_path / "landing", tmp_path / "estate/warehouses", tmp_path / "deploy/identities.yaml",
                   None, tmp_path / "deploy/profiles.yaml")
    folder = prof.clients / prof.client
    put(folder / "pack.yaml", {
        "manifest": {"client": "acme", "inputs": {"estate": {"fixture": "fixture"}, "sets": ["golden", "heldout"]}},
        "sources": [{"id": "sales", "harvest": True}],
        "access": {"roles": [{"id": "reader", "processes": ["querying"]}, {"id": "steward", "processes": ["certification"]}]},
        "mappings": [{"column": "sales.sale.id"}],
        "tests": {"sets": [{"name": "golden", "version": "v2"}, {"name": "heldout", "version": "v1"}]}})
    grants(prof, {"ann@example.com": ["reader"], "sam@example.com": ["steward"]})
    put(folder / "fixture/schema.yaml", {"warehouses": {"sales": {"label": "Sales", "tables": [
        {"name": "sale", "columns": [{"name": "id", "type": "INTEGER", "description": "Identifier"}], "primary_key": ["id"]}]}}})
    data = folder / "fixture/data/sales/sale.csv"
    data.parent.mkdir(parents=True)
    data.write_text("id\n1\n")
    json_put(folder / "fixture/golden.json", {"version": "v2", "items": [{"id": "one", "question": "One?", "kind": "within", "expect": {}}, {"id": "two", "question": "Two?", "kind": "within", "expect": {}}]})
    json_put(folder / "fixture/heldout.json", [{"id": "held", "question": "One again?", "kind": "within", "expect": {}}])
    doc = folder / "fixture/docs/certified/guide.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("---\ntitle: Guide\nkind: policy\nunit: sales\n---\nThe guide.\n")
    estate = Estate()
    monkeypatch.setattr(upfront, "estate_of", lambda p: estate)
    monkeypatch.setattr(upfront.graphstore, "store_info", lambda: {"engine": "here"})
    return prof, folder, estate


def rules(result):
    return [f.rule for f in result.findings]


def saved_baseline(prof, folder):
    recorded = {}
    for stem in ("golden", "heldout"):
        path = folder / f"fixture/{stem}.json"
        data = sets.read(path)
        recorded[stem] = {"file": path.name, "version": data["version"], "items": len(data["items"]), "size": len(data["items"]),
                          "item_sha256": sets.item_hashes(data["items"])}
    path = folder / "baselines/first.json"
    json_put(path, {"principal": "reader", "sets": recorded, "graph": {"store": {"engine": "here"}}})
    return replace(prof, baseline=path)


def test_valid_check_reads_only_and_hashes_paths_and_contents(client, tmp_path):
    prof, folder, estate = client
    before = snapshot(tmp_path)
    result = upfront.check(prof)
    assert result.findings == []
    assert snapshot(tmp_path) == before
    assert estate.types == ["INTEGER"]
    expected = {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}
    assert result.files == {n: hashlib.sha256(b).hexdigest() for n, b in expected.items()}
    assert result.inputs_sha256 == hashlib.sha256(b"".join(n.encode() + b"\0" + b + b"\0" for n, b in sorted(expected.items()))).hexdigest()
    fixture = folder / "fixture"
    blobs = {p.relative_to(fixture).as_posix(): p.read_bytes() for p in fixture.rglob("*") if p.is_file()}
    assert result.fixture_sha256 == hashlib.sha256(b"".join(n.encode() + b"\0" + b + b"\0" for n, b in sorted(blobs.items()))).hexdigest()
    assert result.declared and result.suggestion is None


def test_declared_version_overrides_a_retained_set_filename(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: (p["manifest"]["inputs"]["sets"].append("golden_extra_v1"),
        p["tests"]["sets"].append({"name": "golden_extra", "version": "v2"})))
    path = folder / "fixture/golden_extra_v1.json"
    json_put(path, {"version": "v2", "items": [{"id": "extra", "kind": "within", "question": "Extra?", "expect": {}}]})
    assert upfront.check(prof).findings == []
    json_put(path, [{"id": "extra", "kind": "within", "question": "Extra?", "expect": {}}])
    assert any(f.rule == "F09" and "declares v2, but the file is v1" in f.message for f in upfront.check(prof).findings)


def test_missing_inputs_all_reported_without_writes(client, tmp_path):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: (p["manifest"].update(includes=["extra.yaml"]), p["manifest"]["inputs"].update(catalogue="catalogue.yaml")))
    (folder / "fixture/golden.json").unlink()
    before = snapshot(tmp_path)
    result = upfront.check(prof)
    assert rules(result).count("I01") == 3
    assert any(f.path == "pack.yaml:manifest.inputs.catalogue" for f in result.findings)
    assert any(f.rule == "I01" and f.path == "pack.yaml:manifest.includes" for f in result.findings)
    assert snapshot(tmp_path) == before


def test_absent_declared_fixture_never_falls_back(client):
    prof, folder, _ = client
    shutil.rmtree(folder / "fixture")
    assert rules(upfront.check(prof)) == ["I02"]
    assert any(f.rule == "I02" and f.path == "pack.yaml:manifest.inputs.estate.fixture" and
               f.message == "acme's pack declares a fixture and none was uploaded: upload it, or run teardown to start over"
               for f in upfront.check(prof).findings)


def test_malformed_declarations_and_undeclared_test_set(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["tests"]["sets"].append({"name": "extra", "version": "v1"}))
    assert "I03" in rules(upfront.check(prof))
    edit(folder / "pack.yaml", lambda p: p["manifest"].update(inputs={"estate": {"fixture": "../bad"}, "sets": [], "catalogue": 3}))
    result = upfront.check(prof)
    assert rules(result).count("I00") == 3
    assert result.declared and result.suggestion is None


def test_ignored_and_owned_files_do_not_enter_digest(client):
    prof, folder, _ = client
    before = upfront.check(prof)
    for name in ("catalogue.yaml", "unused.yaml", "pack.lock", "units/x/note", "baselines/old.json", ".DS_Store"):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("unused")
    json_put(prof.estate() / "stray_v1.json", [{"id": "stray"}])
    after = upfront.check(prof)
    assert after.findings == []
    assert after.ignored == ["clients/acme/catalogue.yaml", "clients/acme/unused.yaml", "estate/stray_v1.json"]
    assert before.inputs_sha256 == after.inputs_sha256


def test_legacy_suggests_declarations_and_ignores_nothing(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["manifest"].pop("inputs"))
    (folder / "stray.yaml").write_text("unused")
    result = upfront.check(prof)
    assert result.findings == []
    assert not result.declared and result.ignored == []
    assert "fixture: fixture" in result.suggestion
    assert "golden" in result.suggestion and "heldout" in result.suggestion


def test_includes_checked_and_hashed(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: (p["manifest"].update(includes=["mappings.yaml"]), p.pop("mappings")))
    put(folder / "mappings.yaml", {"mappings": [{"column": "sales.sale.missing"}]})
    result = upfront.check(prof)
    assert any(f.rule == "F03" and f.path == "mappings.yaml:mappings[0].column" for f in result.findings)
    assert "mappings.yaml" in result.files


def test_harvested_sources_catalogue_and_pack_references(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: (p["sources"].append({"id": "missing", "harvest": True}),
                                          p["mappings"].append({"column": "sales.unknown.id"}),
                                          p["manifest"]["inputs"].update(catalogue="catalogue.yaml")))
    put(folder / "catalogue.yaml", {"format": 1, "units": ["alien"], "products": []})
    result = upfront.check(prof)
    assert set(rules(result)) == {"F01", "F02", "F03"}
    assert any(f.path == "catalogue.yaml:units" for f in result.findings)


def test_catalogue_checks_current_fixture_not_stale_lock(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["manifest"]["inputs"].update(catalogue="catalogue.yaml"))
    put(folder / "catalogue.yaml", {"format": 1, "units": ["sales"], "products": [{"id": "sales.missing", "unit": "sales", "table": "missing"}]})
    json_put(folder / "pack.lock", {"sources": {"sales": {"tables": [{"name": "missing", "columns": []}]}}})
    assert any(f.rule == "F02" and "sales.missing" in f.message for f in upfront.check(prof).findings)


@pytest.mark.parametrize("limit,length,refused", [(None, 1025, False), (1024, 1024, False), (1024, 1025, True), (2, 3, True)])
def test_description_limit_from_port(client, limit, length, refused):
    prof, folder, estate = client
    estate.limit = limit
    edit(folder / "fixture/schema.yaml", lambda s: s["warehouses"]["sales"]["tables"][0]["columns"][0].update(description="x" * length))
    assert ("F05" in rules(upfront.check(prof))) is refused


def test_types_descriptions_parent_order_and_every_csv_row(client):
    prof, folder, _ = client
    def damage(schema):
        table = schema["warehouses"]["sales"]["tables"][0]
        table["columns"][0].update(type="UNSUPPORTED", description="")
        table["foreign_keys"] = [{"columns": ["id"], "ref_table": "later", "ref_columns": ["id"]},
                                 {"columns": ["id"], "ref_table": "unknown", "ref_columns": ["id"]}]
        schema["warehouses"]["sales"]["tables"].append({"name": "later", "columns": [{"name": "id", "type": "INTEGER", "description": "ID"}], "primary_key": ["id"]})
    edit(folder / "fixture/schema.yaml", damage)
    (folder / "fixture/data/sales/sale.csv").write_text("wrong\n1,2\n1,2,3\n")
    result = upfront.check(prof)
    assert {"F04", "F05", "F06", "F07"} <= set(rules(result))
    assert [f.path for f in result.findings if f.rule == "F07"] == ["fixture/data/sales/sale.csv:row 1", "fixture/data/sales/sale.csv:row 2", "fixture/data/sales/sale.csv:row 3", "fixture/data/sales/later.csv:row 1"]


@pytest.mark.parametrize("text", ["no front matter", "---\n[bad, shape]\n---\ntext", "---\ntitle: T\nkind: policy\nunit: unknown\n---\ntext", "---\ntitle: [\n---\ntext"])
def test_bad_documents_are_findings(client, text):
    prof, folder, _ = client
    (folder / "fixture/docs/certified/guide.md").write_text(text)
    assert "F08" in rules(upfront.check(prof))


@pytest.mark.parametrize("value", [[{"id": "one"}], {"version": "v2", "items": [{"id": "one"}, {"id": "one"}]}, {"version": "v2", "items": "wrong"}, 5])
def test_question_format_and_version(client, value):
    prof, folder, _ = client
    json_put(folder / "fixture/golden.json", value)
    assert "F09" in rules(upfront.check(prof))


def test_a_changed_question_file_needs_no_declaration_and_an_old_one_is_ignored(client):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    golden = sets.read(folder / "fixture/golden.json")
    golden["items"][0]["question"] = "Changed?"
    json_put(folder / "fixture/golden.json", {**golden, "changes_from": {"version": "v1", "sha256": "not a digest"}})
    assert upfront.check(prof).findings == []


def test_a_set_at_another_version_than_the_baselines_is_not_comparable(client):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    edit(folder / "pack.yaml", lambda p: (p["manifest"]["inputs"].update(sets=["golden"]), p["tests"].update(sets=[{"name": "golden", "version": "v3"}])))
    kept = next(i for i in sets.read(folder / "fixture/golden.json")["items"] if i["id"] == "one")
    json_put(folder / "fixture/golden.json", {"version": "v3", "items": [kept]})
    result = upfront.check(prof)
    assert rules(result) == ["B02"]
    assert "no declared set at a comparable version" in result.findings[0].message


def test_access_lists_every_missing_role_without_hashing_people(client, tmp_path):
    prof, folder, _ = client
    initial = upfront.check(prof)
    grants(prof, {"ann@example.com": ["reader", "absent"], "sam@example.com": ["missing", "access_admin"]})
    before = snapshot(tmp_path)
    result = upfront.check(prof)
    assert rules(result) == ["A01", "A01"]
    assert [(f.path, f.message) for f in result.findings] == [
        ("access:ann@example.com" + ".roles", "ann@example.com holds absent, which the pack does not define"),
        ("access:sam@example.com" + ".roles", "sam@example.com holds missing, which the pack does not define")]
    assert result.files == initial.files and result.inputs_sha256 == initial.inputs_sha256
    assert snapshot(tmp_path) == before


def test_empty_access_and_admin_only_need_no_pack_role_or_identity_seed(client, tmp_path):
    prof, _, _ = client
    grants(prof, {})
    before = snapshot(tmp_path)
    assert upfront.check(prof).findings == []
    assert snapshot(tmp_path) == before
    grants(prof, {"operator@example.com": ["access_admin"]})
    assert upfront.check(prof).findings == []


def test_baseline_missing_role_and_other_store_explain_fix(client):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    b = json.loads(prof.baseline.read_text())
    b.update(principal="gone", graph={"store": {"engine": "elsewhere"}})
    json_put(prof.baseline, b)
    result = upfront.check(prof)
    assert rules(result) == ["B01", "B02"]
    assert "the role it asked as no longer exists: gone" in result.findings[0].message
    assert all(f.message.endswith(upfront.BASELINE_FIX) for f in result.findings)


def test_baseline_no_comparable_declared_version(client):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    b = json.loads(prof.baseline.read_text())
    b["sets"] = {"absent": {"file": "absent.json", "version": "v1"}}
    json_put(prof.baseline, b)
    result = upfront.check(prof)
    assert rules(result) == ["B02"]
    assert "no declared set at a comparable version" in result.findings[0].message


def test_checks_extend_in_order_cli_lists_all_and_writes_nothing(client, monkeypatch, capsys, tmp_path):
    prof, folder, _ = client
    order = []
    def appended(ctx):
        order.append(ctx)
        return [Finding("NEXT", "fixture:limit", "next issue's port limit")]
    monkeypatch.setattr(upfront, "CHECKS", upfront.CHECKS + [appended])
    monkeypatch.setattr(upfront, "resolve", lambda: prof)
    (folder / "fixture/data/sales/sale.csv").write_text("wrong\n1,2\n")
    grants(prof, {"bad@example.com": ["unknown"]})
    before = snapshot(tmp_path)
    target = tmp_path / "report.json"
    assert upfront.main(["--json", str(target)]) == 2
    output = capsys.readouterr().out
    assert len(order) == 1 and order[0].estate is client[2]
    assert order[0].declared.fixture == "fixture"
    assert "F07 fixture/data/sales/sale.csv:row 1" in output
    for rule in ("F07", "A01", "NEXT"):
        assert f"onboard: refused: {rule}" in output
    assert "onboard: refused, 4 finding(s): nothing was written" in output
    assert not target.exists() and snapshot(tmp_path) == before


def test_cli_success_json_and_legacy_suggestion(client, monkeypatch, capsys, tmp_path):
    prof, folder, _ = client
    monkeypatch.setattr(upfront, "resolve", lambda: prof)
    (folder / "stray.yaml").write_text("unused")
    target = tmp_path / "report.json"
    assert upfront.main(["--json", str(target)]) == 0
    assert "onboard: ignored: clients/acme/stray.yaml" in capsys.readouterr().out
    assert json.loads(target.read_text()) == asdict(upfront.check(prof))
    edit(folder / "pack.yaml", lambda p: p["manifest"].pop("inputs"))
    assert upfront.main([]) == 0
    assert "  inputs:" in capsys.readouterr().out


def test_committed_fixture_passes_without_lock(client):
    prof, folder, _ = client
    shutil.rmtree(folder)
    shutil.copytree(ROOT / "clients/fellmoor", folder)
    grants(prof, {})
    assert upfront.check(prof).findings == []


@pytest.mark.parametrize("value", [None, [], {"warehouses": []}, {"warehouses": {"sales": None}},
    {"warehouses": {"sales": {"label": "Sales", "tables": 2}}},
    {"warehouses": {"sales": {"label": "Sales", "tables": [{"name": "sale", "columns": 2, "foreign_keys": 3}]}}}])
def test_malformed_schema_still_checks_access(client, value):
    prof, folder, _ = client
    put(folder / "fixture/schema.yaml", value)
    grants(prof, {"ann@example.com": ["missing"]})
    result = upfront.check(prof)
    assert {"A01"} <= set(rules(result))
    assert any(r in rules(result) for r in ("F01", "F03"))


@pytest.mark.parametrize("value", [[], {"principals": 3}, {"principals": [3]}, {"principals": [{"principal": []}]}])
def test_legacy_identities_are_not_read(client, value):
    prof, folder, _ = client
    put(prof.identities, value)
    (folder / "fixture/data/sales/sale.csv").unlink()
    assert rules(upfront.check(prof)) == ["F07"]


@pytest.mark.parametrize("value", [None, [], {"roles": 3}, {"roles": [{}]}, {"roles": [{"id": "reader", "processes": 2}]}])
def test_malformed_roles_are_findings(client, value):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p.update(access=value))
    assert {"S01", "A01"} <= set(rules(upfront.check(prof)))


def test_every_rule_can_be_reported_together(client, tmp_path):
    prof, folder, estate = client
    prof = saved_baseline(prof, folder)
    baseline = json.loads(prof.baseline.read_text())
    baseline.update(principal="gone", graph={"store": {"engine": "elsewhere"}})
    json_put(prof.baseline, baseline)
    def pack_changes(p):
        p["manifest"].update(includes=["absent.yaml"])
        p["manifest"]["inputs"].update(catalogue="catalogue.yaml")
        p["tests"]["sets"].append({"name": "stray", "version": "v1"})
        p["sources"].append({"id": "absent", "harvest": True})
        p["mappings"].append({"column": "sales.sale.absent"})
    edit(folder / "pack.yaml", pack_changes)
    put(folder / "catalogue.yaml", {"format": 1, "units": ["unknown"], "products": []})
    def schema_changes(s):
        table = s["warehouses"]["sales"]["tables"][0]
        table["columns"][0].update(type="UNSUPPORTED", description="")
        table["foreign_keys"] = [{"ref_table": "later", "columns": ["id"], "ref_columns": ["id"]}]
    edit(folder / "fixture/schema.yaml", schema_changes)
    (folder / "fixture/data/sales/sale.csv").write_text("wrong\n1,2\n")
    (folder / "fixture/docs/certified/guide.md").write_text("bad front matter")
    json_put(folder / "fixture/golden.json", {"version": "v1", "items": [{"id": "one"}]})
    grants(prof, {"ann@example.com": ["unknown"]})
    before = snapshot(tmp_path)
    result = upfront.check(prof)
    assert {"I01", "I03", *(f"F{i:02}" for i in range(1, 10)), "A01", "B01", "B02"} <= set(rules(result))
    assert "F10" not in rules(result), "a changed set needs no declaration: git history is its record"
    assert snapshot(tmp_path) == before
    assert estate.types == ["UNSUPPORTED"]


def test_row_selector_can_read_other_table_of_same_source_and_reports_missing_column(client):
    prof, folder, _ = client
    edit(folder / "fixture/schema.yaml", lambda s: s["warehouses"]["sales"]["tables"].append(
        {"name": "other", "columns": [{"name": "id", "type": "INTEGER", "description": "ID"}], "primary_key": ["id"]}))
    (folder / "fixture/data/sales/other.csv").write_text("id\n1\n")
    edit(folder / "pack.yaml", lambda p: p.update(row_selectors=[{"table": "sales.sale", "predicate": "sale.id = other.id"}]))
    assert upfront.check(prof).findings == []
    edit(folder / "pack.yaml", lambda p: p["row_selectors"][0].update(predicate="sale.id = other.missing"))
    assert any(f.rule == "F03" and f.path.endswith("row_selectors[0].predicate") for f in upfront.check(prof).findings)


def test_legacy_further_sets_are_read_from_estate(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["manifest"].pop("inputs"))
    json_put(prof.estate() / "extra_v1.json", [{"id": "extra", "kind": "within", "question": "Extra?", "expect": {}}])
    assert upfront.check(prof).findings == []
    json_put(prof.estate() / "extra_v1.json", [{"id": "extra"}])
    assert "F09" in rules(upfront.check(prof))


def test_declared_further_sets_and_implicit_page_sets(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: (p["manifest"]["inputs"]["sets"].append("extra_v1"),
                                          p["tests"]["sets"].append({"name": "extra", "version": "v1"})))
    question = [{"id": "extra", "kind": "within", "question": "Extra?", "expect": {}}]
    json_put(folder / "fixture/extra_v1.json", question)
    (folder / "units/new").mkdir(parents=True)
    json_put(prof.estate() / "golden_new_v1.json", question)
    edit(folder / "pack.yaml", lambda p: p["tests"]["sets"].append({"name": "golden_new", "version": "v1"}))
    result = upfront.check(prof)
    assert result.findings == []
    assert "fixture/extra_v1.json" in result.files
    assert result.ignored == []


def test_generator_reads_estate_sets_without_fixture(client):
    prof, folder, _ = client
    prof.estate().mkdir(parents=True)
    for name in ("golden", "heldout"):
        shutil.copyfile(folder / f"fixture/{name}.json", prof.estate() / f"{name}.json")
    edit(folder / "pack.yaml", lambda p: p["manifest"]["inputs"].update(estate={"generator": "sample"}))
    result = upfront.check(prof)
    assert result.findings == []
    assert result.fixture_sha256 is None
    assert set(result.files) == {"pack.yaml"}
    assert "clients/acme/fixture/schema.yaml" in result.ignored


def test_nested_fixture_and_content_changes(client):
    prof, folder, _ = client
    target = folder / "inputs/estate"
    target.parent.mkdir()
    (folder / "fixture").rename(target)
    edit(folder / "pack.yaml", lambda p: p["manifest"]["inputs"].update(estate={"fixture": "inputs/estate"}))
    before = upfront.check(prof)
    assert before.findings == []
    (target / ".ignored").write_text("ignored")
    assert upfront.check(prof).inputs_sha256 == before.inputs_sha256
    path = target / "data/sales/sale.csv"
    path.write_text(path.read_text().replace("1", "2"))
    after = upfront.check(prof)
    assert after.inputs_sha256 != before.inputs_sha256
    assert after.fixture_sha256 != before.fixture_sha256


def test_empty_baseline_sets_have_nothing_comparable(client):
    prof, folder, _ = client
    for name, content in (("golden", {"version": "v2", "items": []}), ("heldout", [])):
        json_put(folder / f"fixture/{name}.json", content)
    prof = saved_baseline(prof, folder)
    assert rules(upfront.check(prof)) == ["B02"]


@pytest.mark.parametrize("text", ["not JSON", "[]", '{"sets": []}'])
def test_unreadable_baseline_explains_fix(client, text):
    prof, folder, _ = client
    path = folder / "baseline.json"
    path.write_text(text)
    result = upfront.check(replace(prof, baseline=path))
    assert rules(result) == ["B02"]
    assert result.findings[0].message.endswith(upfront.BASELINE_FIX)


def test_direct_table_column_and_sql_references_all_checked(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p.update(
        entities=[{"table": "sales.sale", "key": ["unknown"]}],
        period_bindings=[{"table": "sales.sale", "column": "unknown"}],
        policies={"scd2": [{"table": "sales.sale", "valid_from": "unknown"}]},
        measures=[{"column": "sales.sale.id", "expression": "sum(sale.unknown)"}],
        filters=[{"table": "sales.sale", "predicate": "sale.unknown = 1"}],
        joins=[{"from": "sales.sale", "to": "sales.unknown", "condition": "sale.id = unknown.id"}]))
    result = upfront.check(prof)
    assert rules(result) == ["F03"] * 6
    assert len({f.path for f in result.findings}) == 6


def test_malformed_declarations_never_use_legacy_inputs(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["manifest"].update(inputs={"estate": {}, "sets": []}))
    json_put(prof.estate() / "stale_v1.json", "invalid set")
    result = upfront.check(prof)
    assert rules(result) == ["I00", "I00"]
    assert result.suggestion is None
    assert result.fixture_sha256 is None


def test_actual_estate_limits_and_types_need_no_warehouse_io(client, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from kge.adapters.warehouse.bigquery_estate import BigQueryEstate
    from kge.adapters.warehouse.duckdb import DuckDBEstate

    prof, folder, _ = client
    edit(folder / "fixture/schema.yaml", lambda s: s["warehouses"]["sales"]["tables"][0]["columns"][0].update(
        type="INTERVAL", description="x" * 1025))
    local = DuckDBEstate(tmp_path / "never-created")
    monkeypatch.setattr(upfront, "estate_of", lambda p: local)
    before = snapshot(tmp_path)
    assert upfront.check(prof).findings == []
    remote = BigQueryEstate("acme", loader=SimpleNamespace(dataset_prefix="test"))
    monkeypatch.setattr(upfront, "estate_of", lambda p: remote)
    assert rules(upfront.check(prof)) == ["F04", "F05"]
    assert snapshot(tmp_path) == before
    assert not (tmp_path / "never-created").exists()
    assert remote.staged == {} and not remote._ready


def test_missing_schema_keeps_independent_findings(client, tmp_path):
    prof, folder, estate = client
    prof = saved_baseline(prof, folder)
    (folder / "fixture/schema.yaml").unlink()
    (folder / "fixture/golden.json").unlink()
    (folder / "fixture/heldout.json").unlink()
    edit(folder / "pack.yaml", lambda p: (p["manifest"].update(includes=["absent.yaml"]),
        p["manifest"]["inputs"].update(catalogue="catalogue.yaml"),
        p["tests"]["sets"].append({"name": "stray", "version": "v1"})))
    put(folder / "catalogue.yaml", {"format": 1, "units": ["sales"],
        "products": [{"id": "sales.sale", "unit": "sales", "table": "sale"}]})
    grants(prof, {"ann@example.com": ["unknown"]})
    before = snapshot(tmp_path)
    assert rules(upfront.check(prof)) == ["S01", "I01", "I02", "I03", "A01"]
    assert estate.types == []
    assert snapshot(tmp_path) == before
    put(folder / "catalogue.yaml", {"format": 1, "units": ["unknown"], "products": []})
    (folder / "fixture/docs/certified/guide.md").write_text("bad front matter")
    result = upfront.check(prof)
    assert {"F02", "F08"} <= set(rules(result))
    assert not {"F01", "F03", "B02"} & set(rules(result))


def test_estate_findings_use_relative_paths(client):
    prof, folder, _ = client
    edit(folder / "pack.yaml", lambda p: p["manifest"]["inputs"].update(estate={"generator": "sample"}))
    json_put(prof.estate() / "golden.json", {"version": "v2", "items": [{"id": "bad"}]})
    result = upfront.check(prof)
    assert [(f.rule, f.path) for f in result.findings] == [
        ("I01", "heldout.json:set"), ("F09", "golden.json:items[0].question"),
        ("F09", "golden.json:items[0].kind"), ("F09", "golden.json:items[0].expect")]


def test_baseline_role_survives_revocation_and_malformed_roles_are_findings(client):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    grants(prof, {})
    assert upfront.check(prof).findings == []
    edit(folder / "pack.yaml", lambda p: p.update(access=["malformed"]))
    assert {"S01", "B01"} <= set(rules(upfront.check(prof)))


def test_bigquery_label_and_key_limits_are_collected_before_io(client, monkeypatch):
    from types import SimpleNamespace
    from kge.adapters.warehouse.bigquery_estate import BigQueryEstate

    prof, folder, _ = client
    remote = BigQueryEstate("acme", loader=SimpleNamespace(dataset_prefix="test"))
    monkeypatch.setattr(upfront, "estate_of", lambda _: remote)

    def oversized(schema):
        house = schema["warehouses"].pop("sales")
        schema["warehouses"]["s" * 64] = house
        house["tables"][0]["columns"][0]["type"] = "DOUBLE"

    edit(folder / "fixture/schema.yaml", oversized)
    found = upfront.check(prof).findings
    assert any(f.rule == "F01" and "63" in f.message for f in found)
    assert any(f.rule == "F04" and "key" in f.message.lower() for f in found)
    assert remote.staged == {} and not remote._ready


def test_check_collects_missing_tmp_staging_failure_before_writes(client, monkeypatch, tmp_path):
    from types import SimpleNamespace
    from kge.adapters.warehouse.bigquery_estate import BigQueryEstate

    prof, _, _ = client
    monkeypatch.setenv("WAREHOUSE_BACKEND", "bigquery")
    monkeypatch.setenv("RETRIEVAL_BACKEND", "graph")
    monkeypatch.setenv("BIGQUERY_LOAD_INLINE_MAX", "1")
    monkeypatch.delenv("TMP_URL", raising=False)
    monkeypatch.setattr("kge.pipeline.envfile.load_env", lambda *args, **kwargs: None)
    estate = BigQueryEstate("acme", loader=SimpleNamespace(dataset_prefix="test"))
    monkeypatch.setattr(upfront, "estate_of", lambda _: estate)
    def no_write(*args, **kwargs):
        pytest.fail("upfront staging refusal must precede warehouse writes")
    monkeypatch.setattr(estate, "stage", no_write)
    monkeypatch.setattr(estate, "_ensure", no_write)
    before = snapshot(tmp_path)
    result = upfront.check(prof)
    assert [(finding.rule, finding.path) for finding in result.findings] == [("F11", "onboard:loads")]
    assert "TMP_URL" in result.findings[0].message
    assert snapshot(tmp_path) == before
    assert estate.staged == {} and not estate._ready
    monkeypatch.setattr(upfront, "staging", lambda ctx: [])
    assert upfront.check(prof).findings == []


@pytest.mark.parametrize("fixture", [True, False], ids=["fixture", "fixtureless"])
@pytest.mark.parametrize("source", ["estate", "live", "pending", "dictionary", "pending_dictionary"])
def test_staging_includes_unit_documents_and_dictionaries_before_any_writes(client, monkeypatch, tmp_path, fixture, source):
    from types import SimpleNamespace
    from kge.adapters.warehouse.bigquery_estate import BigQueryEstate
    from kge.compiler.pack import read

    prof, folder, _ = client
    monkeypatch.setenv("WAREHOUSE_BACKEND", "duckdb")
    monkeypatch.setenv("RETRIEVAL_BACKEND", "bigquery")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "hash")
    monkeypatch.delenv("TMP_URL", raising=False)
    monkeypatch.setattr("kge.pipeline.envfile.load_env", lambda *args, **kwargs: None)
    estate = BigQueryEstate("acme", loader=SimpleNamespace(dataset_prefix="test"))
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), None,
                          folder / "fixture" if fixture else None, estate, None)
    planned = []
    real_preflight = upfront.preflight_loads
    monkeypatch.setattr(upfront, "preflight_loads", lambda client, loads, chunks: planned.append((loads, chunks)))
    assert upfront.staging(ctx) == []
    small = sum(len(chunk.encode()) + 5000 for chunk in planned[-1][1])
    monkeypatch.setenv("BIGQUERY_LOAD_INLINE_MAX", str(max(20000, small * 2)))
    text = "Additional unit material. " * 20000
    if source == "estate":
        path = prof.estate() / "docs/uncertified/live.md"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        json_put(prof.estate() / "documents.json", [{"doc_id": "LIVE", "unit": "extra", "shelf": "uncertified",
                                                    "title": "Live material", "path": "docs/uncertified/live.md"}])
    elif source in {"dictionary", "pending_dictionary"}:
        path = folder / "units/extra" / ("update/schema.sql" if source == "pending_dictionary" else "schema.sql")
        path.parent.mkdir(parents=True)
        text = "Additional unit material. " * 3000
        path.write_text("\n".join(f"CREATE TABLE ledger_{n} (id INTEGER PRIMARY KEY);\n"
                                   f"COMMENT ON TABLE ledger_{n} IS '{text[:900]}';" for n in range(90)))
    else:
        root = folder / "units/extra"
        if source == "pending":
            root /= "update"
        path = root / "semantic/docs/guide.md"
        path.parent.mkdir(parents=True)
        path.write_text("---\ntitle: Unit material\nkind: policy\npublished_at: 2026-01-01\nreviewed_at: 2026-01-01T00:00:00Z\n---\n" + text)
    def no_write(*args, **kwargs):
        pytest.fail("staging planning must not write warehouse or catalogue state")
    monkeypatch.setattr(estate, "stage", no_write)
    monkeypatch.setattr(estate, "_ensure", no_write)
    before = snapshot(tmp_path)
    assert upfront.staging(ctx) == []
    assert sum(len(chunk.encode()) for chunk in planned[-1][1]) >= len(text.encode())
    monkeypatch.setattr(upfront, "preflight_loads", real_preflight)
    found = upfront.staging(ctx)
    assert [(item.rule, item.path) for item in found] == [("F11", "onboard:loads")]
    assert "TMP_URL" in found[0].message
    assert snapshot(tmp_path) == before
    assert estate.staged == {} and not estate._ready


@pytest.mark.parametrize("pending", [False, True], ids=["live-repair", "pending-update"])
def test_fixtureless_unit_csv_staging_is_checked_before_writes(client, monkeypatch, tmp_path, pending):
    from kge.compiler.pack import read
    prof, folder, estate = client
    monkeypatch.setenv("WAREHOUSE_BACKEND", "bigquery")
    monkeypatch.setenv("RETRIEVAL_BACKEND", "graph")
    monkeypatch.setenv("BIGQUERY_LOAD_INLINE_MAX", "20000")
    monkeypatch.delenv("TMP_URL", raising=False)
    monkeypatch.setattr("kge.pipeline.envfile.load_env", lambda *args, **kwargs: None)
    root = folder / "units/extra" / ("update" if pending else "")
    path = root / "data/ledger.csv"
    path.parent.mkdir(parents=True)
    path.write_text("id,note\n1," + "x" * 30000 + "\n")
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), None, None, estate, None)
    before = snapshot(tmp_path)
    found = upfront.staging(ctx)
    assert len(found) == 1 and found[0].rule == "F11" and "TMP_URL" in found[0].message
    assert snapshot(tmp_path) == before


def test_pending_glossary_names_are_included_in_every_planned_chunk(client, monkeypatch):
    from kge.compiler.pack import read
    prof, folder, estate = client
    put(folder / "units/extra/update/draft.yaml", {"items": [{"pack": {"glossary": [{"name": "Pending term"}]}}]})
    captured = []
    monkeypatch.setattr(upfront, "preflight_loads", lambda client, loads, chunks: captured.extend(chunks))
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), None, folder / "fixture", estate, None)
    assert upfront.staging(ctx) == []
    assert captured and all("Pending term" in chunk for chunk in captured)


@pytest.mark.parametrize("fixture", [True, False], ids=["fixture", "fixtureless"])
@pytest.mark.parametrize("pending", [False, True], ids=["live", "pending"])
def test_staging_ignores_dotfiles_in_every_pack_scan(client, monkeypatch, fixture, pending):
    from kge.compiler.pack import read
    prof, folder, estate = client
    source = folder / "units/extra" / ("update" if pending else "")
    doc = source / "semantic/docs/guide.md"
    doc.parent.mkdir(parents=True)
    doc.write_text("---\ntitle: Unit guide\nkind: policy\n---\nVisible unit document.\n")
    data = source / "data/ledger.csv"
    data.parent.mkdir()
    data.write_text("id,note\n1,Visible row\n")
    put(source / "draft.yaml", {"items": [{"pack": {"glossary": [{"name": "Visible term"}]}}]})
    planned = []
    monkeypatch.setattr(upfront, "preflight_loads", lambda client, loads, chunks: planned.append((loads, chunks)))
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), None,
                          folder / "fixture" if fixture else None, estate, None)
    assert upfront.staging(ctx) == []
    before = planned[-1]
    assert before[0] and any("Visible unit document" in chunk and "Visible term" in chunk for chunk in before[1])
    for name in ("semantic/docs/._guide.md", "semantic/docs/.DS_Store", "semantic/docs/.cache/visible.md",
                 "data/._ledger.csv", "data/.DS_Store", ".cache/draft.yaml"):
        path = source / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x00\xffMac metadata")
    for name in ("data/ledger.csv", "semantic/docs/guide.md", "schema.sql", "draft.yaml"):
        path = folder / "units/.cache" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x00\xffMac metadata")
    assert upfront.staging(ctx) == []
    assert planned[-1] == before


def test_staging_plans_local_embeddings_without_loading_a_model(monkeypatch):
    from kge.adapters import preflight_loads
    from kge.adapters.bigquery import BigQueryLoader
    from kge.adapters.model import embed
    monkeypatch.setenv("WAREHOUSE_BACKEND", "duckdb")
    monkeypatch.setenv("RETRIEVAL_BACKEND", "bigquery")
    monkeypatch.setenv("EMBEDDING_PROVIDER", "local")
    monkeypatch.setattr("kge.pipeline.envfile.load_env", lambda: None)
    def no_model(*args, **kwargs):
        pytest.fail("read-only staging planning must not initialize or download models")
    monkeypatch.setattr(embed.LocalEmbedder, "__init__", no_model)
    sizes = []
    monkeypatch.setattr(BigQueryLoader, "preflight_staging", lambda self, size: sizes.append(size))
    preflight_loads("acme", [], ["Document text"])
    assert len(sizes) == 1 and sizes[0] > embed.DIM * 26
    monkeypatch.setenv("EMBEDDING_PROVIDER", "invalid")
    with pytest.raises(ValueError, match="EMBEDDING_PROVIDER must be hash, local or vertex"):
        preflight_loads("acme", [], ["Document text"])


APPROVAL = {"reference_sql_approved_by": "steward", "reference_sql_approved_on": "2026-11-18"}
PHRASED = {"also_asked_as": ["One, again?", "And one?", "One more time?"]}
DRAFT = ("F12 fixture/golden.json:items[0]: draft: one's reference_sql has no reference_sql_approved_by and "
         "reference_sql_approved_on")
EXAMPLE_DRAFT = "S35 pack.yaml:examples[0]: draft: ex1 needs approved_by and approved_on while pair is at specify"


def shaped(folder, stages=None, items=None, cite=("one",), cited_by=None, templates=None):
    """The client fixture with question shapes that test golden items (shape_tests, issue #509): one shape per entry of
    stages, each citing cite (or its own list in cited_by), and golden.json rewritten, indented, as an object whose
    first item, one, by default carries reference SQL, three alternates and an approval."""
    stages = stages or {"pair": "specify"}
    cited_by = cited_by or {sid: list(cite) for sid in stages}

    def change(pack):
        pack["shapes"] = [{"id": sid, "label": sid, "stage": stage, "slots": [], "requires": [], "recipe": "r"}
                          for sid, stage in stages.items()]
        pack["shape_tests"] = [{"shape": sid, "tests": {"set": "golden", "items": listed}} for sid, listed in cited_by.items()]
    edit(folder / "pack.yaml", change)
    one = {"id": "one", "question": "One?", "kind": "figure", "expect": {}, "reference_sql": "SELECT 1", **PHRASED, **APPROVAL}
    two = {"id": "two", "question": "Two?", "kind": "within", "expect": {}}
    value = {"version": "v2", "items": items if items is not None else [one, two]}
    if templates is not None:
        value["templates"] = templates
    (folder / "fixture/golden.json").write_text(json.dumps(value, indent=2))


def example(**approval):
    from tests.unit.test_question_shapes import plan

    return {"id": "ex1", "shape": "pair", "question": "One?", "plan": plan(), **approval}


def f12(result):
    return [(f.path, f.message) for f in result.findings if f.rule == "F12"]


def test_a_shape_s_approved_test_item_with_three_alternates_passes(client):
    prof, folder, _ = client
    shaped(folder, {"pair": "shadow"})
    result = upfront.check(prof)
    assert result.findings == [] and not [w for w in result.warnings if w.startswith("F12")]


def item(**over):
    base = {"id": "one", "question": "One?", "kind": "figure", "expect": {}, "reference_sql": "SELECT 1", **PHRASED,
            **APPROVAL}
    return {k: v for k, v in {**base, **over}.items() if v is not None}


TWO = {"id": "two", "question": "Two?", "kind": "within", "expect": {}}


@pytest.mark.parametrize("stages,one,says", [
    ({"pair": "shadow"}, item(also_asked_as=["One, again?"], added_phrasings=["And one?", "One more time?"]), None),
    ({"pair": "specify"}, item(also_asked_as=["One, again?", "And one?"]),
     "one is a test of pair and has 2 distinct alternate phrasings (also_asked_as and added_phrasings); a shape's test item has "
     "at least 3"),
    ({"pair": "shadow"}, item(reference_sql_approved_by=None, reference_sql_approved_on=None),
     "one's reference_sql has no reference_sql_approved_by and reference_sql_approved_on, and pair tests it at stage "
     "shadow: above specify, a test item's reference SQL is approved"),
    ({"pair": "specify"}, item(reference_sql_approved_by=None, reference_sql_approved_on=None), None),
    ({"pair": "specify"}, item(reference_sql_approved_on=None),
     "one: names reference_sql_approved_by without reference_sql_approved_on"),
    ({"pair": "specify"}, item(reference_sql_approved_on="18/11/2026"),
     "one: reference_sql_approved_on is a date, YYYY-MM-DD, not '18/11/2026'"),
    ({"pair": "shadow"}, item(kind="refusal", reference_sql=None, reference_sql_approved_by=None,
                               reference_sql_approved_on=None), None),
    ({"pair": "graph_first"}, item(reference_sql=None, expect={"reference_sql": "SELECT 1"},
                                    reference_sql_approved_by=None, reference_sql_approved_on=None),
     "one's reference_sql has no reference_sql_approved_by and reference_sql_approved_on, and pair tests it at stage "
     "graph_first: above specify, a test item's reference SQL is approved"),
    ({"pair": "shadow"}, item(also_asked_as=["One?", "one, AGAIN?", "One,  again?"], added_phrasings=["One, again?"]),
     "one is a test of pair and has 1 distinct alternate phrasing (also_asked_as and added_phrasings); a shape's test "
     "item has at least 3"),
], ids=["also-and-added", "two-alternates", "unapproved-at-shadow", "unapproved-at-specify", "by-only", "day-first-date", "no-reference-sql",
        "reference-sql-in-expect", "repeated-phrasings"])
def test_f12_holds_each_cited_item_to_its_phrasings_and_approval(client, stages, one, says):
    from kge.compiler.pack import read
    from kge.eval import approvals

    prof, folder, _ = client
    shaped(folder, stages, items=[one, TWO])
    expected = [] if says is None else [("fixture/golden.json:items[0]", says)]
    result = upfront.check(prof)
    assert f12(result) == expected
    assert [f for f in result.findings if f.rule != "F12"] == []
    pack = read(prof.clients, prof.client, lock=False)
    holds = approvals.pending(pack.data, folder / "fixture", ("golden",))
    locations = [line.split(": draft:", 1)[0] for line in result.warnings if line.startswith("F12")]
    assert locations == [f"F12 fixture/{hold.where}" for hold in holds if hold.draft]


def test_an_unapproved_item_cited_by_a_shape_of_no_known_stage_is_no_draft(client):
    """A shape with no stage on the platform's list is S01's and S33's to refuse; F12 says nothing of the item's stage."""
    prof, folder, _ = client
    shaped(folder, {"pair": "specify", "odd": "someday"}, items=[item(reference_sql_approved_by=None,
                                                                   reference_sql_approved_on=None), TWO])
    result = upfront.check(prof)
    assert f12(result) == [] and not [w for w in result.warnings if w.startswith("F12")]


def test_an_unapproved_item_at_specify_is_a_draft_not_a_refusal(client, monkeypatch, capsys):
    """Issue #509: a missing approval where every shape that tests the item is at specify is a draft line, printed as a
    warning by the onboarding input check and by check-pack, and neither refuses."""
    from kge.estate import check_pack
    prof, folder, _ = client
    shaped(folder, items=[item(reference_sql_approved_by=None, reference_sql_approved_on=None), TWO])
    edit(folder / "pack.yaml", lambda p: p.update(examples=[example()]))
    result = upfront.check(prof)
    assert result.findings == []
    drafts = [w for w in result.warnings if w.startswith(("F12", "S35"))]
    assert drafts == [DRAFT + "; pair at specify, so the item is a draft until a person approves its reference SQL", EXAMPLE_DRAFT]
    monkeypatch.setattr(upfront, "resolve", lambda: prof)
    assert upfront.main([]) == 0
    onboard = capsys.readouterr().out
    assert f"onboard: warning: {DRAFT}" in onboard
    assert f"onboard: warning: {EXAMPLE_DRAFT}" in onboard
    assert check_pack.main(["--pack", str(folder)]) == 0
    checked = capsys.readouterr().out
    assert f"check-pack: warning: {DRAFT}" in checked
    assert f"check-pack: warning: {EXAMPLE_DRAFT}" in checked


@pytest.mark.parametrize("stage,approval", [
    ("specify", {"approved_by": "steward", "approved_on": "2026-11-18"}),
    ("specify", {"approved_by": "steward"}),
    ("shadow", {}),
])
def test_only_a_worked_example_with_absent_approval_at_specify_gets_a_draft_warning(client, stage, approval):
    prof, folder, _ = client
    shaped(folder, {"pair": stage})
    edit(folder / "pack.yaml", lambda p: p.update(examples=[example(**approval)]))
    result = upfront.check(prof)
    assert result.findings == []
    assert not any(line.startswith("S35") for line in result.warnings)


def test_an_item_cited_at_specify_and_above_is_refused_once_for_the_stage_above(client):
    prof, folder, _ = client
    shaped(folder, {"pair": "specify", "other": "graph_first"},
           items=[item(reference_sql_approved_by=None, reference_sql_approved_on=None), TWO])
    result = upfront.check(prof)
    assert f12(result) == [("fixture/golden.json:items[0]",
                            "one's reference_sql has no reference_sql_approved_by and reference_sql_approved_on, and other "
                            "tests it at stage graph_first: above specify, a test item's reference SQL is approved")]
    assert not [w for w in result.warnings if w.startswith("F12")]


@pytest.mark.parametrize("cite,says", [
    (["nope"], "nope is not an item of fixture/golden.json v2: a shape's test item is a question its set file holds"),
    (["one_alt1"], "one_alt1 is a phrasing of one in fixture/golden.json, not an item: a shape cites the item, and its "
                   "phrasings come with it"),
])
def test_a_cited_item_its_set_does_not_hold_is_refused_where_the_pack_cites_it(client, cite, says):
    prof, folder, _ = client
    shaped(folder, cite=cite)
    assert f12(upfront.check(prof)) == [("pack.yaml:shape_tests[0].tests.items[0]", says)]


def test_a_template_made_item_is_located_at_its_matrix_row(client):
    prof, folder, _ = client
    template = {"template_id": "T", "question_template": "Total for {x}?", "kind": "figure", "expect": {},
                "reference_sql": "SELECT {x}", "also_asked_as": ["Total, again?"], "matrix": [{"x": 1}]}
    shaped(folder, cite=["T_001"], items=[TWO], templates=[template])
    assert f12(upfront.check(prof)) == [
        ("fixture/golden.json:templates[0].matrix[0]", "T_001 is a test of pair and has 1 distinct alternate phrasing "
         "(also_asked_as and added_phrasings); a shape's test item has at least 3")]
    assert [w for w in upfront.check(prof).warnings if w.startswith("F12")] == [
        "F12 fixture/golden.json:templates[0].matrix[0]: draft: T_001's reference_sql has no reference_sql_approved_by "
        "and reference_sql_approved_on; pair at specify, so the item is a draft until a person approves its reference SQL"]


def test_a_preloaded_shape_s_stage_holds_its_cited_items(client):
    from kge.compiler import inputs, standards
    from kge.compiler.pack import read
    prof, folder, estate = client
    shaped(folder, items=[item(reference_sql_approved_by=None, reference_sql_approved_on=None), TWO])
    edit(folder / "pack.yaml", lambda p: (p.pop("shapes"), p["shape_tests"][0].update(shape="base")))
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), inputs.read_declared(folder),
                          folder / "fixture", estate, None)
    preload = standards.Preload("1.2.0", {}, {}, {}, {}, shapes={"base": {"id": "base", "stage": "shadow"}})
    assert [(f.rule, f.path) for f in upfront.shape_test_items(ctx, preload=preload)] == [
        ("F12", "fixture/golden.json:items[0]")]
    assert ctx.drafts == []
    at_specify = standards.Preload("1.2.0", {}, {}, {}, {}, shapes={"base": {"id": "base", "stage": "specify"}})
    assert upfront.shape_test_items(ctx, preload=at_specify) == [] and len(ctx.drafts) == 1


@pytest.mark.parametrize("change", [
    lambda p: p["shape_tests"][0]["tests"].update(set="elsewhere"),
    lambda p: (p["manifest"]["inputs"]["sets"].append("golden_extra_v1"),
               p["tests"]["sets"].append({"name": "golden_extra", "version": "v1"}),
               p["shape_tests"][0]["tests"].update(set="golden_extra")),
    lambda p: p.update(shape_tests="oops"),
    lambda p: p.update(shape_tests=[{"shape": "pair"}, "oops", {"shape": 3, "tests": {}},
                                    {"shape": "pair", "tests": {"set": "golden", "items": "one"}},
                                    {"shape": "pair", "tests": {"set": "golden", "items": [3, None]}}]),
], ids=["undeclared-set", "missing-set-file", "not-a-list", "malformed-entries"])
def test_f12_leaves_what_other_checks_report_and_never_raises(client, change):
    prof, folder, _ = client
    shaped(folder, items=[item(also_asked_as=[]), TWO])
    edit(folder / "pack.yaml", change)
    result = upfront.check(prof)
    assert f12(result) == [] and not [w for w in result.warnings if w.startswith("F12")]


def test_f12_on_an_unreadable_set_is_left_to_f09(client):
    prof, folder, _ = client
    shaped(folder)
    (folder / "fixture/golden.json").write_text("{")
    result = upfront.check(prof)
    assert f12(result) == [] and "F09" in rules(result)


def test_f12_rejects_a_shape_citing_heldout_without_reading_it(client, monkeypatch):
    from kge.compiler import inputs
    from kge.compiler.pack import read

    prof, folder, estate = client
    shaped(folder)
    edit(folder / "pack.yaml", lambda p: p["shape_tests"][0]["tests"].update(set="heldout"))
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), inputs.read_declared(folder),
                          folder / "fixture", estate, None)

    def no_read(path):
        pytest.fail(f"F12 read {path}")

    monkeypatch.setattr(sets, "read", no_read)
    assert [(f.rule, f.path) for f in upfront.shape_test_items(ctx)] == [("F12", "pack.yaml:shape_tests[0].tests.set")]
    assert ctx.drafts == []


def test_check_pack_puts_an_f12_finding_on_the_item_s_line(client):
    from kge.estate import check_pack
    prof, folder, _ = client
    shaped(folder, items=[item(also_asked_as=["One, again?", "And one?"]), TWO])
    finding = next(f for f in upfront.check(prof).findings if f.rule == "F12")
    lines = (folder / "fixture/golden.json").read_text().splitlines()
    reported = check_pack.locate(folder, finding)
    assert (reported.file, reported.rule) == ("fixture/golden.json", "F12") and reported.line > 1
    assert lines[reported.line - 1].strip() == "{" and lines[reported.line].strip() == '"id": "one",'


def test_f12_holds_only_items_a_shape_cites(client):
    """F10 (#449, #510): F12's minimum of alternate phrasings applies to the items a shape cites. An item a context
    cites as its golden question, with none, gets no F12; cited by a shape too, it does."""
    prof, folder, _ = client
    shaped(folder, items=[item(), TWO])
    edit(folder / "pack.yaml", lambda p: p.update(contexts=[{"id": "booked", "golden": {"set": "golden", "items": ["two"]}}]))
    assert f12(upfront.check(prof)) == []
    edit(folder / "pack.yaml", lambda p: p["shape_tests"][0]["tests"]["items"].append("two"))
    assert f12(upfront.check(prof)) == [
        ("fixture/golden.json:items[1]", "two is a test of pair and has 0 distinct alternate phrasings (also_asked_as and "
                                         "added_phrasings); a shape's test item has at least 3")]


def test_a_pack_without_shape_tests_sees_no_f12(client):
    prof, folder, _ = client
    before = upfront.check(prof)
    assert before.findings == [] and not [w for w in before.warnings if w.startswith(("F12", "S35"))]
    edit(folder / "pack.yaml", lambda p: p.update(shapes=[{"id": "pair", "stage": "shadow"}]))
    assert f12(upfront.check(prof)) == []


def test_a_pack_with_question_sets_and_no_showcase_is_warned_never_refused(client):
    """Issue #699: a pack uploaded before tests.showcase (#620) onboards as before, with a warning that says what is empty
    without it and how to add it; a pack that declares one, or no question sets, gets none."""
    prof, folder, _ = client
    result = upfront.check(prof)
    assert result.findings == [] and upfront.NO_SHOWCASE in result.warnings
    edit(folder / "pack.yaml", lambda p: p["tests"].update(showcase={"set": "golden", "items": ["one"]}))
    assert upfront.NO_SHOWCASE not in upfront.check(prof).warnings
    edit(folder / "pack.yaml", lambda p: p["tests"].update(sets=[]))
    assert upfront.NO_SHOWCASE not in upfront.check(prof).warnings


@pytest.fixture
def candidate(client, tmp_path):
    _, folder, _ = client
    pack = tmp_path / "proposals" / "p1" / folder.name
    shutil.copytree(folder, pack)
    set_root = pack.parent / "sets"
    set_root.mkdir()
    for name in ("golden.json", "heldout.json"):
        shutil.copyfile(folder / "fixture" / name, set_root / name)
    return sets.Candidate(pack, set_root)


def test_no_candidate_preserves_fixture_and_estate_set_paths(client):
    from kge.compiler import inputs
    from kge.compiler.pack import read

    prof, folder, estate = client
    (folder / "units" / "school").mkdir(parents=True)
    unit_set = prof.estate() / "team_school_v1.json"
    json_put(unit_set, [TWO])
    fixture = folder / "fixture"
    ctx = upfront.Context(prof, read(prof.clients, prof.client, lock=False), inputs.read_declared(folder), fixture, estate, None)
    assert upfront._set_paths(ctx) == [fixture / "golden.json", fixture / "heldout.json", unit_set]
    assert upfront._set_paths(replace(ctx, fixture=None)) == [prof.estate() / "golden.json", prof.estate() / "heldout.json", unit_set]
    assert asdict(upfront.check(prof)) == asdict(upfront.check(prof, None))


def test_candidate_pack_and_set_paths_drive_declarations_and_f09_f12(client, candidate, tmp_path):
    prof, folder, _ = client
    shaped(candidate.pack)

    def declare(pack):
        pack["manifest"]["includes"] = ["examples.yaml"]
        pack["manifest"]["inputs"]["estate"]["fixture"] = "data/fixture"
        pack["manifest"]["inputs"]["sets"].append("shapes_demo_v1")
        pack["tests"]["sets"].append({"name": "shapes_demo", "version": "v1"})
        pack["shape_tests"][0]["tests"] = {"set": "shapes_demo", "items": ["S1"]}

    edit(candidate.pack / "pack.yaml", declare)
    put(candidate.pack / "examples.yaml", {"examples": [example()]})
    candidate_fixture = candidate.pack / "data" / "fixture"
    candidate_fixture.parent.mkdir()
    shutil.move(candidate.pack / "fixture", candidate_fixture)
    json_put(candidate.sets / "shapes_demo_v1.json", {"version": "v1", "items": [
        item(id="S1", reference_sql_approved_by=None, reference_sql_approved_on=None)]})
    (folder / "fixture" / "golden.json").write_text("not json")
    (candidate_fixture / "golden.json").write_text("not json either")

    before = snapshot(tmp_path)
    served = upfront.check(prof)
    assert rules(served) == ["F09"]
    assert not any(line.startswith("S35") for line in served.warnings)
    checked = upfront.check(prof, candidate)
    assert checked.findings == []
    draft, example_draft = [w for w in checked.warnings if w.startswith(("F12", "S35"))]
    assert draft.startswith("F12 shapes_demo_v1.json:items[0]: draft: S1's reference_sql has no reference_sql_approved_by "
                            "and reference_sql_approved_on")
    assert example_draft == EXAMPLE_DRAFT.replace("pack.yaml", "examples.yaml")
    fixture_blobs = {p.relative_to(candidate_fixture).as_posix(): p.read_bytes() for p in candidate_fixture.rglob("*") if p.is_file()}
    assert checked.fixture_sha256 == hashlib.sha256(b"".join(n.encode() + b"\0" + b + b"\0" for n, b in sorted(fixture_blobs.items()))).hexdigest()
    assert snapshot(tmp_path) == before

    set_path = candidate.sets / "golden.json"
    set_path.write_text("not json")
    assert [(f.rule, f.path) for f in upfront.check(prof, candidate).findings] == [("F09", "golden.json:set")]
    set_path.unlink()
    assert [(f.rule, f.path) for f in upfront.check(prof, candidate).findings] == [("I01", "golden.json:set")]


def test_candidate_set_root_drives_ignored_suggestions_and_unit_sets(client, candidate):
    prof, _, _ = client
    pack_path = candidate.pack / "pack.yaml"
    edit(pack_path, lambda p: p["manifest"]["inputs"].update(estate={"generator": "sample"}))
    shutil.rmtree(candidate.pack / "fixture")
    (candidate.pack / "units" / "school").mkdir(parents=True)
    json_put(prof.estate() / "estate_extra_v1.json", [TWO])
    json_put(candidate.sets / "candidate_extra_v1.json", [TWO])
    unit_set = candidate.sets / "team_school_v1.json"
    json_put(unit_set, [TWO])
    checked = upfront.check(prof, candidate)
    assert checked.findings == []
    assert checked.ignored == ["estate/candidate_extra_v1.json"]
    assert checked.fixture_sha256 is None

    unit_set.write_text("not json")
    assert [(f.rule, f.path) for f in upfront.check(prof, candidate).findings] == [("F09", "team_school_v1.json:set")]
    json_put(unit_set, [TWO])
    edit(pack_path, lambda p: p["manifest"].pop("inputs"))
    legacy = upfront.check(prof, candidate)
    assert legacy.findings == []
    assert yaml.safe_load(legacy.suggestion)["inputs"]["sets"] == ["golden", "heldout", "candidate_extra_v1", "team_school_v1"]
    (candidate.sets / "candidate_extra_v1.json").write_text("not json")
    assert [(f.rule, f.path) for f in upfront.check(prof, candidate).findings] == [("F09", "candidate_extra_v1.json:set")]


def test_candidate_checks_refuse_a_link_to_a_set_outside_the_snapshot(client, candidate, monkeypatch):
    prof, folder, _ = client
    shaped(folder)
    shaped(candidate.pack)
    prof = saved_baseline(prof, folder)
    outside = folder / "fixture" / "golden.json"
    selected = candidate.sets / "golden.json"
    selected.unlink()
    selected.symlink_to(outside)
    read_text = sets.read_text

    def only_candidate_sets(path):
        assert path.resolve().parent == candidate.sets.resolve()
        return read_text(path)

    monkeypatch.setattr(sets, "read_text", only_candidate_sets)
    checked = upfront.check(prof, candidate)
    assert [(f.rule, f.path) for f in checked.findings] == [("F09", "golden.json:set")]
    assert not any(line.startswith("F12") for line in checked.warnings)


def test_candidate_ignored_sets_classify_only_files_in_the_snapshot(client, candidate, monkeypatch, tmp_path):
    from pathlib import Path

    prof, _, _ = client
    outside = tmp_path / "outside" / "questions.json"
    json_put(outside, [TWO])
    (candidate.sets / "outside_questions.json").symlink_to(outside)
    json_put(candidate.sets / "local_questions.json", [TWO])
    read_text = Path.read_text

    def read_without_outside(path, *args, **kwargs):
        assert path.resolve() != outside
        return read_text(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", read_without_outside)
    checked = upfront.check(prof, candidate)
    assert checked.findings == []
    assert checked.ignored == ["estate/local_questions.json"]


def test_candidate_set_root_is_compared_with_the_served_baseline(client, candidate):
    prof, folder, _ = client
    prof = saved_baseline(prof, folder)
    assert upfront.check(prof, candidate).findings == []
    for name, version in (("golden", "v3"), ("heldout", "v2")):
        json_put(candidate.sets / f"{name}.json", {"version": version, "items": [TWO]})
    edit(candidate.pack / "pack.yaml", lambda p: p["tests"].update(sets=[{"name": "golden", "version": "v3"}, {"name": "heldout", "version": "v2"}]))
    assert rules(upfront.check(prof, candidate)) == ["B02"]
    assert upfront.check(prof).findings == []


def test_candidate_pack_must_match_the_clients_name(client, candidate):
    prof, _, _ = client
    with pytest.raises(ValueError, match="is not client acme's"):
        upfront.check(prof, replace(candidate, pack=candidate.pack.with_name("other")))
