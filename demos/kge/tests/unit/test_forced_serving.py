"""Evaluation executes the selected checked rules path without changing normal serving."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from kge.adapters.graphstore.members import MemberTerms
from kge.services.ask.engine import planpublic, planrules, rulesport
from kge.services.ask.engine.core import Engine, PRESETS
from kge.services.ask.engine.question import parse
from kge.services.ask.engine.wording import Hidden
from kge.services.ask.engine.shadowinputs import ShadowInputsStale
from tests.unit.test_graph_planner import templates
from tests.unit.test_planner_jobs import jobs, setup
from tests.unit.test_slot_binding import fresh, pack


@pytest.fixture
def serving(monkeypatch, tmp_path):
    engine, runtime = pack()
    fake, warehouse = setup(monkeypatch, tmp_path, False)
    held = templates()
    runtime.plan_snapshot, runtime.plan_writes, runtime.mapping_declarations = runtime, (0, ()), []
    engine.identity, engine.term_names = held.release, ['Metric', 'Certified Metric']
    engine.g = SimpleNamespace(writes=0, identity=held.release, _shadow_templates=held,
                               readable_units=lambda _: {'u'}, release_periods=lambda *args: ())
    engine.w, engine.UNIT_ORDER, engine.UNIT_LABEL = warehouse, ['u'], {'u': 'Unit'}
    engine.shadow_write_guard = nullcontext
    engine._shadow_clarification_texts = {}
    engine.needs_scope_fallback = lambda result: False
    engine.request_abstention = lambda request, reason: Engine.request_abstention(engine, request, reason)
    vocabulary = fresh(engine)
    monkeypatch.setattr(planrules, 'snapshot', lambda *args, **kwargs: runtime)
    monkeypatch.setattr(planrules, 'vocabulary', lambda *args: vocabulary)
    monkeypatch.setattr(Hidden, 'of', lambda *args: Hidden([], set(), []))
    def answer(text='Metric', *, combined=None):
        request = parse(text, engine.term_names, engine)
        return planpublic.answer(engine, request, 'reader', 'analysis', PRESETS['graph'],
                                 SimpleNamespace(products=None, units=[]), {'trace': [], 'versions': {}}, combined=combined)
    yield engine, vocabulary, fake, answer
    fake.con.close()


@pytest.mark.parametrize('side', ['coded', 'graph'])
def test_selected_rules_execute_through_real_compiler_and_sql_gate(serving, side):
    _, vocabulary, fake, answer = serving
    with planpublic.capture_shadow() as captured, rulesport.forced(side) as evidence:
        result = answer()
    assert result['result']['rows'][0]['cells'][0]['value']['value'] == '15.0'
    assert result['guard']['passed'] and result['sql_source'] == 'query-plan-v1'
    assert jobs(fake) == (1, 1)
    observation, selected, _ = evidence.require(required=True)
    assert selected.semantics is vocabulary.semantics
    assert observation['served'] == side and observation['comparison'] == 'agree'
    assert captured == []


@pytest.mark.parametrize('side', ['coded', 'graph'])
def test_governed_member_uses_only_the_selected_adapters_vocabulary(serving, side):
    engine, original, fake, answer = serving
    fake.con.execute("INSERT INTO u_events VALUES (DATE '2025-04-10', 9, 'B', 2, 'y', NULL)")
    name, column = 'Crown', 'u.events.category'
    engine.g._member_terms = MemberTerms(engine.identity, frozenset({name}), ((name, column, 'A'),),
                                         (('crown territory', name),), ((name, column),))
    with rulesport.forced(side) as evidence:
        result = answer('Metric in crown territory')
    observation, selected, _ = evidence.require(required=True)
    assert observation['via_terms'] and observation['served'] == side
    if side == 'graph':
        assert result['guard']['passed']
        assert selected.semantics is not original.semantics
        assert result['result']['rows'][0]['cells'][0]['value']['value'] == '15.0'
    else:
        assert selected.semantics is original.semantics
        assert 'result' not in result


def test_comparison_failure_propagates_without_a_warehouse_call(serving):
    engine, _, fake, answer = serving
    engine.g._shadow_templates = None
    with rulesport.forced('graph'), pytest.raises(rulesport.ForcedUnavailable, match='inputs are unavailable') as caught:
        answer()
    assert isinstance(caught.value.__cause__, ShadowInputsStale)
    assert jobs(fake) == (0, 0)


def test_forced_evaluation_skips_model_and_checkpointed_rules(serving, monkeypatch):
    _, _, _, answer = serving
    monkeypatch.setattr(planpublic, 'active', lambda: True)
    monkeypatch.setattr(planpublic, 'memo_with_sidecar', lambda *args: pytest.fail('forced reply persisted'))
    combined = SimpleNamespace(llm=SimpleNamespace(name='never'), plan_grounding=True)
    with rulesport.forced('graph') as evidence:
        result = answer(combined=combined)
    assert evidence.require(required=True) and result['model'] == 'none'


def test_forced_scope_fallback_retains_only_the_returned_attempt(monkeypatch):
    requests = [SimpleNamespace(units=[unit]) for unit in ('a', 'b')]
    monkeypatch.setattr(planpublic, 'scope_requests', lambda *args: requests)
    def selected(engine, request, *args, **kwargs):
        rulesport.planner_entered()
        rulesport.record_forced({'comparison': 'agree', 'graph_outcome': 'abstain', 'coded_outcome': 'abstain'},
                                request.units[0], request.units[0])
        return {'behaviour': 'abstain'}
    monkeypatch.setattr(planpublic, 'selected_answer', selected)
    engine = SimpleNamespace(needs_scope_fallback=lambda _: True)
    with rulesport.forced('graph') as evidence:
        planpublic.answer(engine, SimpleNamespace(units=[], all_units=False), 'reader', 'analysis', PRESETS['graph'],
                          SimpleNamespace(products=None), {'trace': []})
    assert evidence.require()[1:] == ('b', 'b')


def test_pre_planner_denial_has_no_required_reading_or_warehouse_call(serving, monkeypatch):
    _, vocabulary, fake, answer = serving
    monkeypatch.setattr(type(vocabulary), 'denial', lambda *args: True)
    with rulesport.forced('graph') as evidence:
        result = answer()
    assert result['behaviour'] == 'refuse'
    assert not evidence.entered and evidence.require() is None
    assert jobs(fake) == (0, 0)


@pytest.mark.parametrize('every_stage', [False, True])
def test_build_scoring_can_match_specify_templates_without_changing_live_stages(serving, every_stage):
    from tests.unit.test_graph_planner import PERIOD_COMPARISON
    engine, _, _, answer = serving
    engine.g._shadow_templates = templates({**PERIOD_COMPARISON, 'stage': 'specify'})
    with rulesport.forced('graph', every_stage=every_stage) as evidence:
        result = answer('Metric for April 2025 vs June 2025')
    observation, _, _ = evidence.require(required=True)
    assert observation['graph_shapes'] == ((PERIOD_COMPARISON['id'],) if every_stage else ())
    if every_stage:
        assert result['guard']['passed']


def test_forced_coded_keeps_the_normal_answer(serving):
    _, _, _, answer = serving
    baseline = answer()
    with rulesport.forced('coded') as evidence:
        forced = answer()
    assert evidence.require(required=True)
    assert forced == baseline


@pytest.mark.parametrize('change,failure', [(None, None), ('different', 'coded plan differs'), ('decline', 'coded declined')])
def test_worked_example_replay_checks_mirrors_before_warehouse_execution(serving, monkeypatch, change, failure):
    from kge.eval import shapescore
    from kge.semantics.plan import Abstain
    from kge.services.ask.engine.planner import Planner
    from tests.unit.test_graph_planner import PERIOD_COMPARISON

    engine, _, fake, answer = serving
    shape_id = PERIOD_COMPARISON['id']
    engine.g._shadow_templates = templates(PERIOD_COMPARISON)
    question = 'Metric for April 2025 vs June 2025'
    with rulesport.forced('graph'):
        approved = answer(question)['history'][-1]['plan']
    approved['measures'][0]['aggregation'] = None
    example = {'id': 'approved', 'question': question, 'plan': approved}
    shape = shapescore.ShapeTests(shape_id, 'Period comparison', 'shadow', shape_id, shape_id, False,
                                  'synthetic', (), (example, {'id': 'draft', 'draft': True}))

    def no_execution(*args, **kwargs):
        pytest.fail('worked-example replay attempted release or warehouse execution')

    engine.answer = lambda text, **kwargs: answer(text)
    monkeypatch.setattr(shapescore.runtrace, 'fingerprint', lambda _: None)
    monkeypatch.setattr(Planner, 'execute_checked', no_execution)
    monkeypatch.setattr(engine.g, 'release_periods', no_execution)
    if change == 'different':
        plan_coded = planrules.Coded.plan

        def different(self, question):
            reply = plan_coded(self, question)
            return reply.model_copy(update={'plan': reply.plan.model_copy(update={'derived': reply.plan.derived[:1]})})

        monkeypatch.setattr(planrules.Coded, 'plan', different)
    elif change == 'decline':
        monkeypatch.setattr(planrules.Coded, 'plan', lambda *args: Abstain(kind='abstain', spans=(), missing=()))

    before = jobs(fake)
    result = shapescore._examples(engine, shape, 'reader', None)
    assert result == {'replayed': int(failure is None), 'of': 1, 'drafts': 1,
                      'failed': [{'id': 'approved', 'why': failure}] if failure else []}
    assert jobs(fake) == before


@pytest.mark.parametrize('failure', [ValueError('invalid adapter'), RuntimeError('failed adapter')])
def test_expected_adapter_failure_becomes_forced_unavailable(serving, monkeypatch, failure):
    from kge.services.ask.engine import shadowing
    _, _, fake, answer = serving
    def fail(*args, **kwargs):
        raise failure
    monkeypatch.setattr(shadowing.Shadowing, 'read', fail)
    with rulesport.forced('graph'), pytest.raises(rulesport.ForcedUnavailable) as caught:
        answer()
    assert caught.value.__cause__ is failure and jobs(fake) == (0, 0)


def test_forced_adapter_keeps_cancellation_retry_and_unrelated_exceptions(serving, monkeypatch):
    from kge.adapters.deadline import ExternalCallError, RequestDeadlineExceeded
    from kge.eval.asking import again
    from kge.pipeline.trace import QueryCancelled
    from kge.services.ask.engine import shadowing
    _, _, _, answer = serving
    for failure in (QueryCancelled(), RequestDeadlineExceeded(), ZeroDivisionError('unrelated')):
        def fail(*args, **kwargs):
            raise failure
        monkeypatch.setattr(shadowing.Shadowing, 'read', fail)
        with rulesport.forced('graph'), pytest.raises(type(failure)) as caught:
            answer()
        assert caught.value is failure
    transient = ExternalCallError('retry later', transient=True)
    def fail(*args, **kwargs):
        raise transient
    monkeypatch.setattr(shadowing.Shadowing, 'read', fail)
    with rulesport.forced('graph'), pytest.raises(rulesport.ForcedUnavailable) as caught:
        answer()
    assert caught.value.__cause__ is transient and again(caught.value)


def test_parity_reports_unavailable_forced_inputs_with_exit_two(serving, monkeypatch, tmp_path, capsys):
    import json
    from kge.eval import parity
    engine, _, _, answer = serving
    engine.g._shadow_templates = None
    engine.g.as_roles = nullcontext
    engine.g.reader = nullcontext
    engine.answer = lambda text, **kwargs: answer(text)
    engine.close = lambda: None
    profile = SimpleNamespace(estate=lambda: tmp_path)
    snapshot = tmp_path / 'snapshot.json'
    snapshot.write_text(json.dumps({'principal': 'reader'}))
    monkeypatch.setattr(parity, 'resolve', lambda _: profile)
    monkeypatch.setattr(parity, 'rules_planner', lambda: 'graph')
    monkeypatch.setattr(parity, 'missing', lambda *args: None)
    monkeypatch.setattr(parity, 'stale', lambda *args: None)
    monkeypatch.setattr(parity, 'chunks', lambda _: True)
    monkeypatch.setattr(parity, 'store_info', lambda _: {})
    monkeypatch.setattr(parity, 'uncertified_ids', lambda _: set())
    monkeypatch.setattr(parity, 'SETS', ('synthetic',))
    monkeypatch.setattr(parity, 'PRESETS', {'graph': PRESETS['graph']})
    monkeypatch.setattr(parity.setfiles, 'declared', lambda _: {})
    monkeypatch.setattr(parity.setfiles, 'items', lambda _: [{'id': 'A', 'question': 'Metric'}])
    monkeypatch.setattr(parity.Engine, 'serving', lambda _: engine)
    profile.paths = lambda: {'pack': tmp_path / 'pack.yaml'}
    assert parity.main(['--snapshot', str(snapshot)]) == 2
    assert 'cannot check: forced rules inputs are unavailable' in capsys.readouterr().err


def test_member_release_offer_keeps_coded_inputs_and_checks_the_selected_projection(serving, monkeypatch):
    from dataclasses import replace
    from kge.semantics.plan import Abstain
    from kge.semantics.plancheck import CheckedPlan, check_plan
    from kge.services.ask.engine import shadowing
    from kge.services.ask.engine.planner import Planner

    engine, _, _, answer = serving
    engine.g._member_terms = MemberTerms(engine.identity, frozenset({'Crown'}), (('Crown', 'u.events.category', 'A'),),
                                         (('crown territory', 'Crown'),), (('Crown', 'u.events.category'),))
    coded_inputs, offers, comparisons = [], [], []
    coded_plan, compare = planrules.Coded.plan, shadowing.Shadowing.read
    def recorded(self, question):
        coded_inputs.append(bool(getattr(question.vocabulary.semantics.d, 'MEMBER_PHRASES', ())))
        return coded_plan(self, question)
    def release_decline(self, *args, **kwargs):
        result = compare(self, *args, **kwargs)
        comparisons.append(result)
        if len(comparisons) == 1:
            decline = Abstain(kind='abstain', spans=(), missing=('June 2025 is not released yet.',))
            return replace(result, graph=decline, checked_graph=decline)
        return result
    def offer(self, question, plan, turn, release_periods):
        assert getattr(self.vocabulary.semantics.d, 'MEMBER_PHRASES', ())
        assert isinstance(check_plan(plan, self.vocabulary, question, turn), CheckedPlan)
        offers.append(plan)
        return 'The latest released month is May 2025.'
    monkeypatch.setattr(planrules.Coded, 'plan', recorded)
    monkeypatch.setattr(shadowing.Shadowing, 'read', release_decline)
    monkeypatch.setattr(Planner, 'release_offer', offer)
    with rulesport.forced('graph') as evidence:
        result = answer('Metric in crown territory June 2025')
    assert coded_inputs == [False, False]
    assert len(offers) == 1
    assert result['reason'].endswith('The latest released month is May 2025.')
    assert evidence.require(required=True)[0]['graph_outcome'] == 'abstain'
