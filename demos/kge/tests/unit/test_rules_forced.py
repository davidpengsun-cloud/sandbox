"""Evaluation overrides never select an adapter through service settings."""
import ast
from types import SimpleNamespace

import pytest

from kge.eval.asking import each
from kge.pipeline import settings
from kge.services.ask.engine import rulesport, shadowing
from kge.semantics.plan import Abstain


def test_forcing_is_scoped_and_reaches_evaluation_workers():
    assert rulesport.forced_side() is None
    with rulesport.forced('graph', every_stage=True) as evidence:
        assert evidence.require() is None and not evidence.entered
        assert each(lambda _: rulesport.forced_side(), range(8), str, workers=3) == [rulesport.Forced('graph', True)] * 8
        with rulesport.forced('coded'):
            assert rulesport.forced_side() == rulesport.Forced('coded')
        assert rulesport.forced_side() == rulesport.Forced('graph', True)
    assert rulesport.forced_side() is None
    for invalid in ('served', 'unknown'):
        with pytest.raises(ValueError):
            with rulesport.forced(invalid):
                pass


def test_forced_selection_keeps_checked_comparison_and_propagates_graph_errors():
    coded = Abstain(kind='abstain', missing=('coded',), spans=())
    graph = Abstain(kind='abstain', missing=('graph',), spans=())
    planner = shadowing.Shadowing(SimpleNamespace(plan=lambda _: coded), SimpleNamespace(read=lambda _: (graph, ('s',))))
    result = planner.read(None, check=lambda x: x)
    assert result.selected() is coded
    with rulesport.forced('graph'):
        result = planner.read(None, check=lambda x: x)
        assert result.selected() is graph and result.outcome == 'agree'
    def failed(_):
        raise KeyError('broken graph adapter')
    planner.graph = SimpleNamespace(read=failed)
    with rulesport.forced('graph'), pytest.raises(KeyError):
        planner.read(None, check=lambda x: x)


def test_parity_selector_defaults_and_refuses_mistypes(monkeypatch):
    monkeypatch.delenv('RULES_PLANNER', raising=False)
    assert settings.rules_planner() == 'served'
    monkeypatch.setenv('RULES_PLANNER', 'GRAPH')
    assert settings.rules_planner() == 'graph'
    monkeypatch.setenv('RULES_PLANNER', 'wrong')
    with pytest.raises(ValueError, match='RULES_PLANNER'):
        settings.rules_planner()


def test_only_evaluation_code_can_set_the_override_or_read_its_setting():
    root = settings.ROOT / 'kge'
    for path in root.rglob('*.py'):
        source = path.read_text()
        relative = path.relative_to(root).as_posix()
        if 'RULES_PLANNER' in source:
            assert relative in ('pipeline/settings.py', 'eval/parity.py')
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'forced':
                assert relative.startswith('eval/'), relative


OBSERVATION = {'comparison': 'agree', 'graph_outcome': 'propose', 'coded_outcome': 'propose'}


def test_only_final_scope_contributes_evidence_and_missing_final_read_stays_missing():
    with rulesport.forced('graph') as evidence:
        with rulesport.evaluation_scope():
            rulesport.planner_entered()
            rulesport.record_forced(OBSERVATION, 'discarded', 'first')
        with rulesport.evaluation_scope() as final:
            rulesport.planner_entered()
            rulesport.record_forced(OBSERVATION, 'kept', 'last')
            final.retain()
        assert evidence.require() == (OBSERVATION, 'kept', 'last')
    with rulesport.forced('graph') as evidence:
        with rulesport.evaluation_scope():
            rulesport.planner_entered()
            rulesport.record_forced(OBSERVATION, 'discarded', 'first')
        with rulesport.evaluation_scope() as final:
            rulesport.planner_entered()
            final.retain()
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require()


@pytest.mark.parametrize('failure', ['before-entry', 'duplicate', 'malformed', 'two-final-scopes'])
def test_bad_evidence_poisoning_cannot_be_hidden_by_an_earlier_reading(failure):
    with rulesport.forced('graph') as evidence:
        with pytest.raises(rulesport.ForcedUnavailable):
            if failure == 'before-entry':
                rulesport.record_forced(OBSERVATION, None, 'turn')
            elif failure == 'two-final-scopes':
                for _ in range(2):
                    with rulesport.evaluation_scope() as final:
                        rulesport.planner_entered()
                        rulesport.record_forced(OBSERVATION, None, 'turn')
                        final.retain()
            else:
                rulesport.planner_entered()
                rulesport.record_forced({} if failure == 'malformed' else OBSERVATION, None, 'turn')
                rulesport.record_forced(OBSERVATION, None, 'turn')
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require()
        with pytest.raises(rulesport.ForcedUnavailable):
            with rulesport.evaluation_scope() as final:
                rulesport.planner_entered()
                rulesport.record_forced(OBSERVATION, None, 'later')
                final.retain()
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require()
    assert rulesport.forced_side() is None


def test_nested_exception_and_concurrent_calls_restore_their_own_evidence():
    with rulesport.forced('coded') as outer:
        rulesport.planner_entered()
        rulesport.record_forced(OBSERVATION, 'outer', 'outer')
        with pytest.raises(RuntimeError):
            with rulesport.forced('graph'):
                with rulesport.evaluation_scope() as final:
                    rulesport.planner_entered()
                    final.retain()
                    raise RuntimeError('interrupted')
        assert rulesport.forced_side() == rulesport.Forced('coded')
        assert outer.require() == (OBSERVATION, 'outer', 'outer')
    def call(number):
        assert rulesport.forced_side() is None
        with rulesport.forced('graph') as evidence:
            with rulesport.evaluation_scope() as final:
                rulesport.planner_entered()
                rulesport.record_forced(OBSERVATION, number, str(number))
                final.retain()
            return evidence.require()[1:]
    assert each(call, range(8), str, workers=2) == [(n, str(n)) for n in range(8)]
    with rulesport.evaluation_scope() as inactive:
        assert inactive is None
    rulesport.planner_entered()
    rulesport.record_forced({}, None, 'ignored')


def test_final_non_planner_scope_does_not_reuse_discarded_planner_evidence():
    with rulesport.forced('graph') as evidence:
        with rulesport.evaluation_scope():
            rulesport.planner_entered()
            rulesport.record_forced(OBSERVATION, None, 'discarded')
        with rulesport.evaluation_scope() as final:
            final.retain()
        assert not evidence.entered and evidence.require() is None
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require(required=True)


@pytest.mark.parametrize('recorded', [False, True])
@pytest.mark.parametrize('late', ['enter', 'record'])
def test_retained_final_scope_is_sealed_against_late_evidence(recorded, late):
    with rulesport.forced('graph') as evidence:
        with rulesport.evaluation_scope() as final:
            if recorded:
                rulesport.planner_entered()
                rulesport.record_forced(OBSERVATION, None, 'final')
            final.retain()
        assert evidence.require() == ((OBSERVATION, None, 'final') if recorded else None)
        with pytest.raises(rulesport.ForcedUnavailable):
            if late == 'enter':
                rulesport.planner_entered()
            else:
                rulesport.record_forced(OBSERVATION, None, 'late')
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require()


@pytest.mark.parametrize('graph,coded,comparison', [
    ('propose', 'abstain', 'agree'), ('clarify', 'abstain', 'agree'), ('propose', 'propose', 'declines_differ'),
])
def test_evidence_rejects_comparisons_inconsistent_with_the_checked_outcomes(graph, coded, comparison):
    with rulesport.forced('graph') as evidence:
        rulesport.planner_entered()
        with pytest.raises(rulesport.ForcedUnavailable):
            rulesport.record_forced({'graph_outcome': graph, 'coded_outcome': coded, 'comparison': comparison}, None, 'turn')
        with pytest.raises(rulesport.ForcedUnavailable):
            evidence.require()
