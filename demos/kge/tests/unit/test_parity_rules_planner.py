"""The parity override is confined to the graph preset and cannot silently use a missing forced seam."""
from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from kge.eval import parity
from kge.services.ask.engine import rulesport


@pytest.mark.parametrize('side', ['served', 'coded', 'graph'])
def test_only_graph_preset_receives_the_forced_adapter(monkeypatch, tmp_path, side):
    monkeypatch.setattr(parity, 'uncertified_ids', lambda _: set())
    monkeypatch.setattr(parity.setfiles, 'items', lambda _: [{'id': 'A', 'kind': 'within', 'question': 'A'}])
    monkeypatch.setattr(parity, 'score', lambda *args: (True, ''))
    seen = []
    def answer(question, principal, config):
        forced = rulesport.forced_side()
        seen.append((config.graph, forced))
        if forced:
            rulesport.planner_entered()
            rulesport.record_forced({'comparison': 'agree', 'graph_outcome': 'propose', 'coded_outcome': 'propose'}, None, 'turn')
        return {'behaviour': 'figure', 'figure': 1}
    eng = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext), answer=answer)
    result = parity.results(eng, tmp_path, 'reader', side)
    assert len(result) == 6
    assert all(forced is None for graph, forced in seen if not graph)
    assert all(forced == (None if side == 'served' else rulesport.Forced(side)) for graph, forced in seen if graph)
    assert rulesport.forced_side() is None


def test_a_missing_forced_adapter_never_falls_back_silently(monkeypatch, tmp_path):
    monkeypatch.setattr(parity, 'uncertified_ids', lambda _: set())
    monkeypatch.setattr(parity.setfiles, 'items', lambda _: [{'id': 'A', 'kind': 'within', 'question': 'A'}])
    monkeypatch.setattr(parity, 'score', lambda *args: (True, ''))
    eng = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext), answer=lambda *args, **kwargs: {'figure': 1})
    with pytest.raises(rulesport.ForcedUnavailable):
        parity.results(eng, tmp_path, 'reader', 'graph')


@pytest.mark.parametrize('answer', [
    {'behaviour': 'cite_certified', 'cite': ['definition']}, {'behaviour': 'abstain_route_steward'},
    {'behaviour': 'refuse'}, {'behaviour': 'abstain'},
])
def test_pre_planner_answers_need_no_forced_reading(monkeypatch, tmp_path, answer):
    monkeypatch.setattr(parity, 'uncertified_ids', lambda _: set())
    monkeypatch.setattr(parity.setfiles, 'items', lambda _: [{'id': 'A', 'kind': 'shelf', 'question': 'A'}])
    monkeypatch.setattr(parity, 'score', lambda *args: (True, ''))
    eng = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext), answer=lambda *args, **kwargs: answer)
    result = parity.results(eng, tmp_path, 'reader', 'graph')
    assert all(row['behaviour'] == answer['behaviour'] for row in result.values())


@pytest.mark.parametrize('answer,entered', [
    ({'figure': 0}, False), ({'parts': {'u': 1}}, False), ({'result': {'rows': []}}, False),
    ({'behaviour': 'abstain'}, True), ({'behaviour': 'refuse'}, True),
])
def test_numeric_or_entered_paths_cannot_claim_non_applicability(monkeypatch, tmp_path, answer, entered):
    monkeypatch.setattr(parity, 'uncertified_ids', lambda _: set())
    monkeypatch.setattr(parity.setfiles, 'items', lambda _: [{'id': 'A', 'kind': 'within', 'question': 'A'}])
    monkeypatch.setattr(parity, 'score', lambda *args: (True, ''))
    def ask(*args, **kwargs):
        if entered:
            rulesport.planner_entered()
        return answer
    eng = SimpleNamespace(g=SimpleNamespace(as_roles=nullcontext), answer=ask)
    with pytest.raises(rulesport.ForcedUnavailable):
        parity.results(eng, tmp_path, 'reader', 'graph')
