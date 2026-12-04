"""Shape scoring uses approved fixture inputs, shared truth and the existing maturity arithmetic."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from kge.eval import harness, shapescore
from kge.eval.run_golden import TruthCache
from kge.services.ask.engine import rulesport
from kge.services.ask.engine.shapestage import ShapeEvidence


def shape(**changes):
    return replace(shapescore.ShapeTests('s', 'Shape', 'specify', 'g', None, True, 'pack',
                                        (('synthetic', 'v1', 'A'),), ()), **changes)


def write_set(root, version='v1', approved=True):
    item = {'id': 'A', 'kind': 'within', 'question': 'Metric for period one', 'expect': {'behaviour': 'figure', 'figure': 12},
            'reference_sql': 'SELECT 12', 'also_asked_as': ['Metric for period two', 'Metric for period three', 'Metric for period four']}
    if approved:
        item.update(reference_sql_approved_by='A steward', reference_sql_approved_on='2026-01-01')
    (root / 'synthetic_v1.json').write_text(json.dumps({'version': version, 'items': [item]}))


class Warehouse:
    def __init__(self):
        self.calls = []

    def resolve_reference_sql(self, sql, **kwargs):
        self.calls.append((sql, kwargs))
        return {'runtime_id': 'reference', 'figure': 12, 'columns': ['v'], 'rows': [[12]]}


class Engine:
    UNIT_ORDER = ['u']

    def __init__(self):
        self.calls = []
        self.w = Warehouse()
        self.g = SimpleNamespace(readable_units=lambda _: {'u'})

    def answer(self, question, **kwargs):
        forced = rulesport.forced_side()
        self.calls.append((question, forced))
        comparison = {'comparison': 'agree', 'graph_outcome': 'propose', 'coded_outcome': 'propose',
                      'graph_shapes': ['s'], 'shapes': ['s'], 'new_phrase': False, 'via_terms': False,
                      'takeover': False, 'fallback': False}
        rulesport.planner_entered()
        rulesport.record_forced(comparison, None, 'turn')
        return {'behaviour': 'figure', 'figure': 12, 'runtime': {'id': 'reference'}}


@pytest.fixture
def engine(monkeypatch):
    monkeypatch.setattr(shapescore.runtrace, 'run', lambda path, call, **kwargs: {**call(), 'run_trace': {}})
    return Engine()


def test_every_approved_phrasing_runs_both_sides_and_shares_truth(tmp_path, engine):
    write_set(tmp_path)
    row, = shapescore.score(engine, [shape()], tmp_path, 'reader', workers=1)
    assert len(engine.calls) == 8
    assert {f for _, f in engine.calls} == {rulesport.Forced('coded', True), rulesport.Forced('graph', True)}
    assert row['tests']['graph'] == row['tests']['coded'] == {'passed': 4, 'of': 4, 'wrong': 0}
    assert row['agreement'] == {'agreed': 4, 'of': 4, 'new_phrase': 0, 'unscored': 0}
    assert row['matched'] == {'graph_matched': 4, 'of': 4}
    assert len(engine.w.calls) == 1
    ShapeEvidence('event', event_number=1, **shapescore.evidence_fields(row))


def test_shape_scoring_shares_margin_truth_for_the_same_principal(tmp_path, engine):
    write_set(tmp_path)
    items, _ = shapescore.phrasings(tmp_path, shape())
    item = items[0]
    answer = {'behaviour': 'figure', 'figure': 12, 'runtime': {'id': 'reference'}}
    cache = TruthCache()
    verdict = harness.verdict(SimpleNamespace(e=engine), item, answer, 'reader', set(), cache)
    assert verdict['ok'] and len(engine.w.calls) == 1

    row, = shapescore.score(engine, [shape()], tmp_path, 'reader', cache=cache, workers=1)
    assert row['tests']['graph']['passed'] == 4 and len(engine.w.calls) == 1

    row, = shapescore.score(engine, [shape()], tmp_path, 'another-reader', cache=cache, workers=1)
    assert row['tests']['graph']['passed'] == 4 and len(engine.w.calls) == 2


@pytest.mark.parametrize('reason', ['unapproved', 'version', 'heldout', 'variant'])
def test_ineligible_inputs_cause_no_adapter_or_warehouse_calls(tmp_path, engine, monkeypatch, reason):
    write_set(tmp_path, version='v9' if reason == 'version' else 'v1', approved=reason != 'unapproved')
    declaration = shape()
    if reason == 'heldout':
        declaration = shape(tests=(('heldout_secret', 'v1', 'A'),))
        monkeypatch.setattr(shapescore.sets, 'read', lambda _: pytest.fail('held-out file read'))
    elif reason == 'variant':
        declaration = shape(tests=(('synthetic', 'v1', 'A_alt1'),))
    row, = shapescore.score(engine, [declaration], tmp_path, 'reader', workers=1)
    assert row['tests']['apart'] and row['tests']['graph']['of'] == 0
    assert engine.calls == engine.w.calls == []


def test_noncanonical_filename_is_selected_by_declared_version(tmp_path):
    write_set(tmp_path, version='v4')
    assert shapescore.set_file(tmp_path, 'synthetic', 'v4') == tmp_path / 'synthetic_v1.json'


def test_declared_shape_test_stem_overrides_an_undeclared_copy(tmp_path):
    write_set(tmp_path)
    (tmp_path / 'synthetic_v1.json').rename(tmp_path / 'synthetic_v2.json')
    write_set(tmp_path, approved=False)
    items, apart = shapescore.phrasings(tmp_path, shape(), ['synthetic_v2'], isolated=True)
    assert len(items) == 4 and apart == []


def test_missing_forced_seam_is_an_error_instead_of_silently_scoring_coded(tmp_path, engine):
    write_set(tmp_path)
    engine.answer = lambda *args, **kwargs: {'behaviour': 'figure', 'figure': 12}
    with pytest.raises(shapescore.CannotScore, match='forced'):
        shapescore.score(engine, [shape()], tmp_path, 'reader', workers=1)


def test_live_counts_reuse_disjoint_maturity_buckets():
    rows = [{'shapes': ['s'], 'comparison': 'agree', 'graph_outcome': 'propose', 'coded_outcome': 'propose'},
            {'shapes': ['s'], 'comparison': 'plans_differ', 'graph_outcome': 'propose', 'coded_outcome': 'propose', 'new_phrase': True},
            {'shapes': ['s'], 'comparison': 'agree', 'graph_outcome': 'propose', 'coded_outcome': 'propose', 'via_terms': True}]
    assert shapescore.live_counts(rows, 's', mirror=True) == {'compared': 1, 'agreed': 1, 'new_phrase': 2}
    assert shapescore.live_counts(rows, 's', mirror=False) == {'compared': 3, 'agreed': 2, 'new_phrase': 0}


def test_gate_rows_remove_question_and_reason_text(tmp_path, engine):
    write_set(tmp_path)
    row, = shapescore.score(engine, [shape()], tmp_path, 'reader', workers=1)
    row['examples']['failed'] = [{'id': 'e', 'why': 'private words'}]
    raw = json.dumps(shapescore.gate_rows([row]))
    assert 'question' not in raw and 'private words' not in raw and 'Metric for' not in raw and 'why' not in raw


def test_empty_catalogue_does_not_touch_suites_adapters_warehouses_or_logs(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail('an empty catalogue did work')
    monkeypatch.setattr(shapescore, 'phrasings', forbidden)
    monkeypatch.setattr(shapescore, 'shadow_log', forbidden)
    eng = SimpleNamespace(g=SimpleNamespace(q=lambda _: []), answer=forbidden)
    assert shapescore.declared(eng) == []
    assert shapescore.score(eng, [], tmp_path, 'reader') == []
    assert shapescore.live(SimpleNamespace(serve=forbidden), []) == {}


def test_wrong_figures_and_mirror_agreement_are_distinct_counts(tmp_path, engine):
    write_set(tmp_path)
    original = engine.answer
    def answer(question, **kwargs):
        value = original(question, **kwargs)
        if rulesport.forced_side().side == 'graph':
            value['figure'] = 10
        return value
    engine.answer = answer
    row, = shapescore.score(engine, [shape(replaces='coded', born=False)], tmp_path, 'reader', workers=1)
    assert row['tests']['graph'] == {'passed': 0, 'of': 4, 'wrong': 4}
    assert row['tests']['coded']['passed'] == 4
    counts = shapescore.maturity_tests(row)
    assert counts.total == counts.compared == 4 and counts.wrong == 4 and counts.agreed == 4


def test_declines_are_failures_without_being_wrong_figures(tmp_path, engine):
    write_set(tmp_path)
    original = engine.answer
    def answer(question, **kwargs):
        original(question, **kwargs)
        return {'behaviour': 'abstain', 'reason': 'no result'}
    engine.answer = answer
    row, = shapescore.score(engine, [shape()], tmp_path, 'reader', workers=1)
    assert row['tests']['graph'] == {'passed': 0, 'of': 4, 'wrong': 0}


@pytest.mark.parametrize('matched,valid,expected', [(True, True, 1), (False, True, 0), (True, False, 0)])
def test_examples_need_own_shape_and_words_checked_in_asker_vocabulary(tmp_path, monkeypatch, matched, valid, expected):
    from tests.plan_fixtures import grounded, metric_vocabulary, model
    vocab = metric_vocabulary()
    plan = grounded(model(), 'Metric', vocab)
    stored = plan.model_dump(mode='json', by_alias=True)
    if not valid:
        stored['measures'][0]['context']['id'] = 'unknown'
    eng = Engine()
    def answer(question, **kwargs):
        obs = {'graph_shapes': ['s'] if matched else [], 'comparison': 'agree',
               'graph_outcome': 'propose', 'coded_outcome': 'propose'}
        rulesport.planner_entered()
        rulesport.record_forced(obs, vocab, 'turn', checked_plan=plan)
        return {}
    eng.answer = answer
    monkeypatch.setattr(shapescore.runtrace, 'run', lambda path, call, **kwargs: {**call(), 'run_trace': {}})
    item = {'id': 'e', 'question': 'Metric', 'plan': stored, 'draft': False}
    row, = shapescore.score(eng, [shape(tests=(), examples=(item,))], tmp_path, 'reader')
    assert row['examples']['replayed'] == expected
    assert row['examples']['of'] == 1


@pytest.mark.parametrize('query', [shapescore.SHAPES, shapescore.SHAPE_TESTS, shapescore.SHAPE_EXAMPLES])
def test_shape_reads_translate_for_the_offline_bigquery_store(query):
    from kge.adapters.graphstore.gql import Schema, Translate
    from kge.graph.schema import meta_model
    from tests.unit.test_graphstore_bigquery import NS
    result = Translate(Schema.from_meta(meta_model(), 128), NS)(query)
    assert result


def test_live_evidence_uses_the_served_release_not_the_candidate(monkeypatch):
    seen = []
    profile = SimpleNamespace(client='sample', serve=lambda: SimpleNamespace(identity=lambda: {'release': 'served'}),
                              identity=lambda: {'release': 'candidate'}, run_dir=lambda: '/unused')
    monkeypatch.setattr(shapescore, 'shadow_log', lambda *args: SimpleNamespace(read=lambda release: seen.append(release) or []))
    assert shapescore.live(profile, [{'id': 's', 'born': True}])['s']['release'] == 'served'
    assert seen == ['served']


def test_declarations_come_from_the_loaded_graph_and_use_the_stage_contract():
    rows = [{'id': 's', 'label': 'A shape', 'stage': 'specify', 'replaces': None, 'coupled_group': 'g', 'defined_in': 'pack'}]
    queries = []
    def query(text):
        queries.append(text)
        if text == shapescore.SHAPES:
            return rows
        if text == shapescore.SHAPE_TESTS:
            return [{'shape': 's', 'set_name': 'synthetic', 'version': 'v1', 'item': 'A'}]
        return [{'shape': 's', 'id': 'e', 'question': 'Metric', 'plan': '{}', 'draft': True}]
    declarations = shapescore.declared(SimpleNamespace(g=SimpleNamespace(q=query)))
    assert declarations[0].group == 'g' and declarations[0].born
    assert declarations[0].tests == (('synthetic', 'v1', 'A'),)
    assert declarations[0].examples[0]['plan'] == {}
    assert queries == [shapescore.SHAPES, shapescore.SHAPE_TESTS, shapescore.SHAPE_EXAMPLES]


def test_margin_shape_report_is_additive_and_keeps_candidate_and_served_inputs_separate(monkeypatch, tmp_path):
    from contextlib import nullcontext
    from kge.eval import margin
    candidate = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext))
    profile = object()
    row = {'id': 's', 'tests': {'graph': {'wrong': 5}}, 'passed': False}
    monkeypatch.setattr(shapescore, 'declared', lambda eng: [shape()] if eng is candidate else pytest.fail('not candidate'))
    def score(eng, definitions, root, principal, *, declared_sets, isolated):
        assert eng is candidate and root == tmp_path and principal == 'reader'
        assert declared_sets is None and isolated is False
        return [row]
    monkeypatch.setattr(shapescore, 'score', score)
    monkeypatch.setattr(shapescore, 'live', lambda prof, rows: {'s': {'release': 'served'}} if prof is profile else pytest.fail('wrong profile'))
    result = margin.shape_report(candidate, profile, tmp_path, 'reader')
    assert result == [{**row, 'live': {'release': 'served'}}]
    assert row == {'id': 's', 'tests': {'graph': {'wrong': 5}}, 'passed': False}


@pytest.mark.parametrize('entered', [False, True])
def test_declared_shape_test_requires_evidence_even_for_pre_planner_declines(tmp_path, engine, entered):
    write_set(tmp_path)
    def answer(*args, **kwargs):
        if entered:
            rulesport.planner_entered()
        return {'behaviour': 'abstain'}
    engine.answer = answer
    with pytest.raises(shapescore.CannotScore, match='forced'):
        shapescore.score(engine, [shape()], tmp_path, 'reader', workers=1)
