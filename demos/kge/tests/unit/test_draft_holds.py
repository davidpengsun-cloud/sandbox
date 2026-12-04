"""Approval and stage holds retain the candidate's completed comparison and keep drafts out of scores."""
import hashlib
import json
from types import SimpleNamespace

import pytest
import yaml

from kge import packstore
from kge.compiler import pack as packs
from kge.eval import approvals, harness, margin, report, shapescore
from kge.improve import abtest
from tests.unit.test_set_changes import manifest, margin_setup, records
from tests.unit.test_shape_score import shape, write_set


BUSINESS = {'processes': ['accepting']}
STEWARD = {'processes': ['certification']}


def proposal(accepted=None, certified=None, *, model_hash='abc'):
    return {'id': 'p1', 'candidate_hash': model_hash, 'items': [
        {'id': 'shape:s', 'section': 'shapes', 'shape': {'id': 's', 'stage': 'specify'}, 'set': {'stem': 'synthetic_v1'},
         'accepted_as': accepted, 'certified_as': certified},
        {'id': 'set:synthetic_v1', 'kind': 'set', 'shape': 's', 'accepted_as': accepted, 'certified_as': certified},
    ]}


@pytest.fixture
def candidate_profile(tmp_path, monkeypatch):
    baseline, prof, engine = margin_setup(tmp_path, monkeypatch)
    prof.clients = tmp_path / 'clients'
    prof.artifacts = tmp_path / 'artifacts'
    prof.client = 'acme'
    prof.pin = lambda: prof
    engine.profile = SimpleNamespace(graph_path=lambda: tmp_path / 'graph', model_hash=lambda: prof.model_hash())
    monkeypatch.setattr(margin, 'candidate_roles', lambda *_: {'reader': {}, 'business': BUSINESS, 'steward': STEWARD})
    monkeypatch.setattr(margin, 'missing', lambda *a, **kw: None)
    monkeypatch.setattr(harness, 'choose_sets', lambda *a, **kw: ['golden'])
    store = packstore.Store(prof.clients / prof.client)
    monkeypatch.setattr(packstore, 'for_profile', lambda _: store)
    return baseline, prof, store


@pytest.mark.parametrize('accepted,certified,status', [
    (None, None, 'drafted'), ('business', None, 'accepted'), ('steward', 'steward', 'drafted'),
    ('business', 'business', 'accepted'), ('business', 'steward', 'certified'),
])
def test_candidate_proposal_reviews_use_existing_roles_and_exact_hash(candidate_profile, accepted, certified, status):
    _, prof, store = candidate_profile
    store.write('proposals/p1/proposal.yaml', yaml.safe_dump(proposal(accepted, certified)).encode())
    store.write('proposals/other/proposal.yaml', yaml.safe_dump(proposal(model_hash='different')).encode())
    check, = margin.v05_proposal(prof)
    assert check.ok is (status == 'certified')
    if check.ok:
        assert check.line == 'V05 proposal p1: 2 item(s) accepted and certified: passed'
    else:
        assert check.line == f'V05 proposal p1: shape:s ({status}), set:synthetic_v1 ({status}) not certified: failed'


@pytest.mark.parametrize('declaration,words,ok', [
    ({'id': 's', 'stage': 'specify'}, 'held at specify', None),
    ({'id': 's', 'stage': 'shadow'}, 'declares shadow', False),
    ({'id': 's', 'stage': 'specify', 'replaces': 'coded.metric'}, 'replaces coded.metric', False),
    ({'id': 'other', 'stage': 'specify'}, 'is not a shape the candidate declares', False),
])
def test_held_stage_checks_only_the_proposal_shape_item(declaration, words, ok):
    reviews = [('p1', proposal(), ['shape:s (drafted)'])]
    check, = margin.v07_held({'shapes': [declaration]}, False, reviews)
    assert check.ok is ok and words in check.line
    assert check.line.startswith('V07 proposal p1: s ') and check.set is None


def write_artifact(prof, pack):
    payload = yaml.safe_dump({'pack': {'hash': packs.read(pack.parent, pack.name, lock=False).hash}}).encode()
    name = 'graph-model.yaml'
    digest = hashlib.sha256(payload).hexdigest()
    model_hash = hashlib.sha256(f'{digest}  {name}\n'.encode()).hexdigest()
    artifact = prof.artifacts / prof.client / model_hash
    artifact.mkdir(parents=True)
    (artifact / name).write_bytes(payload)
    (artifact / 'manifest.json').write_text(json.dumps({'model_hash': model_hash, 'files': {name: digest}}))
    return model_hash


@pytest.mark.parametrize('sql_ok,example_ok,accepted,certified,has_baseline,held,drafts,problem', [
    (False, False, None, None, True, True, (1, 1), None),
    (False, False, None, None, False, True, (1, 1), None),
    (False, True, 'business', 'steward', True, True, (1, 0), None),
    (True, False, 'business', 'steward', True, True, (0, 1), None),
    (True, True, None, None, True, True, (0, 0), None),
    (True, True, 'business', None, True, True, (0, 0), None),
    (True, True, 'business', 'steward', True, False, (0, 0), None),
    (True, True, 'business', 'steward', True, True, (0, 0), 'the pack differs from the loaded artifact'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'differs from its recorded snapshot'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'has no review tied to the loaded artifact'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'has unrecorded candidate sets'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'declared candidate sets differ'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'declared candidate fixture differs'),
    (True, True, 'business', 'steward', True, True, (0, 0), 'has no recorded input declarations'),
])
def test_margin_checks_candidate_drafts_after_completing_ab(tmp_path, monkeypatch, capsys, candidate_profile,
                                                          sql_ok, example_ok, accepted, certified, has_baseline, held, drafts, problem):
    baseline, prof, store = candidate_profile
    if not has_baseline:
        prof.baseline = None
        monkeypatch.setattr(margin, 'thresholds', lambda _: None)
    pack = prof.clients / prof.client / 'proposals' / 'p1' / prof.client
    set_root = pack.parent / 'sets'
    pack.mkdir(parents=True)
    set_root.mkdir()
    stale_set = problem == 'differs from its recorded snapshot'
    write_set(set_root, approved=sql_ok and not stale_set)
    set_data = (set_root / 'synthetic_v1.json').read_bytes()
    digests = {'synthetic_v1': hashlib.sha256(set_data).hexdigest(), 'heldout': 'never opened'}
    if stale_set:
        write_set(set_root, approved=sql_ok)
    if problem == 'has unrecorded candidate sets':
        (set_root / 'synthetic_v2.json').write_bytes(set_data)
    declared_sets = ['synthetic_v1']
    if problem == 'declared candidate sets differ':
        (pack / 'units/trial').mkdir(parents=True)
        (set_root / 'team_trial_v1.json').write_bytes(set_data)
        digests['team_trial_v1'] = hashlib.sha256(set_data).hexdigest()
        declared_sets.append('team_trial_v1')
    fixture = 'fixture/first' if problem == 'declared candidate fixture differs' else None
    estate_source = {'fixture': fixture} if fixture else {'generator': 'sample'}
    write_set(prof.estate(), approved=not sql_ok)
    example = {'id': 'trial-example', 'shape': 's'}
    if example_ok:
        example.update(approved_by='A reviewer', approved_on='2026-01-01')
    data = {'manifest': {'inputs': {'estate': estate_source, 'sets': declared_sets.copy()}},
            'shapes': [{'id': 's', 'stage': 'specify'}],
            'tests': {'sets': [{'name': 'synthetic', 'version': 'v1'}]},
            'shape_tests': [{'shape': 's', 'tests': {'set': 'synthetic', 'items': ['A']}}], 'examples': [example]}
    stale_pack = problem == 'the pack differs from the loaded artifact'
    pack_file = pack / 'pack.yaml'
    pack_file.write_text(yaml.safe_dump({**data, 'examples': [{'id': 'trial-example', 'shape': 's'}]} if stale_pack else data))
    model_hash = write_artifact(prof, pack)
    prof.model_hash = lambda: model_hash
    if problem == 'declared candidate sets differ':
        data['manifest']['inputs']['sets'].remove('team_trial_v1')
    if problem == 'declared candidate fixture differs':
        data['manifest']['inputs']['estate'] = {'fixture': 'fixture/second'}
    pack_file.write_text(yaml.safe_dump(data))
    record_hash = 'prior-model' if problem == 'has no review tied to the loaded artifact' else model_hash
    record = proposal(accepted, certified, model_hash=record_hash)
    record['inputs'] = {'pack': f'proposals/p1/{prof.client}', 'set_root': 'proposals/p1/sets',
                        'fixture': fixture, 'sets': digests}
    if problem != 'has no recorded input declarations':
        record['inputs']['declared_sets'] = declared_sets
    store.write('proposals/p1/proposal.yaml', yaml.safe_dump(record).encode())
    monkeypatch.setattr(margin, 'chunks', lambda _: True)
    monkeypatch.setattr(margin, 'EvidenceArms', lambda *a, **kw: None)
    selected = []
    marker = []
    pre = []

    def run(*args, candidate, **kwargs):
        selected.append(candidate)
        (tmp_path / 'report.md').write_text('A/B completed')
        records_text = ''.join(json.dumps(row) + '\n' for row in records())
        (tmp_path / 'records.jsonl').write_text(records_text)
        return tmp_path

    monkeypatch.setattr(harness, 'run', run)
    monkeypatch.setattr(report, 'load', lambda _: ({**manifest(), 'graph': {'artifact': model_hash}}, records(), baseline))
    replayed = example_ok and not stale_pack
    row = {'id': 's', 'stage': 'specify', 'group': 's', 'born': True, 'replaces': None,
           'defined_in': 'pack', 'tests': {'apart': []}, 'examples': {'of': int(replayed), 'replayed': int(replayed),
                                                                   'drafts': int(not replayed), 'failed': []}}
    monkeypatch.setattr(margin, 'shape_report', lambda *a, **kw: [row])
    monkeypatch.setattr(shapescore, 'lines', lambda _: [])
    monkeypatch.setattr(margin, 'mark_gate', lambda _, result: marker.append(result))
    monkeypatch.setattr('kge.eval.stages.keep_pre', lambda *a, **kw: pre.append((a[2], kw['candidate'])))

    assert margin.check(['--hash', model_hash, '--pack', str(pack), '--sets-root', str(set_root)]) == int(held)

    assert selected == [margin.setfiles.Candidate(pack, set_root)]
    decision, = marker
    assert decision['passed'] is not held and decision['run_id'] == 'r'
    assert pre == [(not held, selected[0])]
    assert (tmp_path / 'report.md').read_text() == 'A/B completed'
    assert (tmp_path / 'records.jsonl').stat().st_size > 0
    scored, = json.loads((tmp_path / 'shapes.json').read_text())['shapes']
    output = capsys.readouterr().out
    if problem is not None:
        assert problem in output and 'V05 drafts: every reference SQL' not in output
        assert 'drafts' not in scored
        return
    assert scored['drafts'] == dict(zip(('items', 'examples'), drafts, strict=True))
    assert ('V07 proposal p1: s held at specify' in output) is held
    assert 'V07 group s: stage held or lowered' in output
    assert ('V05 drafts: 1 not approved' in output) is (sum(drafts) == 1)
    assert ('V05 drafts: 2 not approved' in output) is (sum(drafts) == 2)
    assert ('V05 drafts: every reference SQL' in output) is (sum(drafts) == 0)


def test_unapproved_test_and_example_both_give_zero_credit(tmp_path, monkeypatch):
    write_set(tmp_path, approved=False)
    declared = shape(examples=({'id': 'example', 'draft': True},))
    monkeypatch.setattr(shapescore, '_ask', lambda *a, **kw: pytest.fail('draft ran through a rules adapter'))
    row, = shapescore.score(None, [declared], tmp_path, 'reader')
    assert row['tests']['graph'] == {'passed': 0, 'of': 0, 'wrong': 0}
    assert row['tests']['coded'] == row['tests']['graph']
    assert row['examples'] == {'replayed': 0, 'of': 0, 'drafts': 1, 'failed': []}
    assert shapescore.maturity_tests(row).examples_replayed is False
    check, = margin.v06([row])
    assert check.ok is None and 'draft worked example(s) not replayed' in check.line


def test_invalid_approval_is_a_distinct_failure():
    pending = [approvals.PendingApproval('F12', 'synthetic_v1.json:items[0]', 'a', ('s',), False)]
    check, = margin.v05_drafts(pending)
    assert check.ok is False and check.line.startswith('V05 approval evidence: invalid or unavailable: F12')


def test_alias_only_declarationless_snapshot_keeps_its_existing_check(candidate_profile):
    _, prof, _ = candidate_profile
    client_dir = prof.clients / prof.client
    pack = client_dir / 'proposals/p1' / prof.client
    set_root = pack.parent / 'sets'
    set_root.mkdir(parents=True)
    write_set(set_root)
    digests = {'synthetic_v1': hashlib.sha256((set_root / 'synthetic_v1.json').read_bytes()).hexdigest()}
    before = {'items': [{'id': 'alias:metric', 'section': 'terminology.aliases'}],
              'inputs': {'pack': f'proposals/p1/{prof.client}', 'set_root': 'proposals/p1/sets', 'sets': digests}}
    candidate = margin.setfiles.Candidate(pack, set_root)
    assert margin._snapshot_problem(prof, candidate, [('p1', before, [])]) is None
    write_set(set_root, approved=False)
    assert 'differs from its recorded snapshot' in margin._snapshot_problem(prof, candidate, [('p1', before, [])])


@pytest.mark.parametrize('snapshot,accepted,certified,status', [
    ('absent', 'business', 'steward', 'certified'),
    ('digests', 'business', 'steward', 'certified'),
    ('declared', 'business', 'steward', 'certified'),
    ('declared', None, None, 'drafted'),
    ('declared', 'business', None, 'accepted'),
    ('declared', 'business', 'business', 'accepted'),
])
def test_installed_alias_uses_canonical_margin_and_retains_review_gates(
        tmp_path, monkeypatch, capsys, candidate_profile, snapshot, accepted, certified, status):
    baseline, prof, store = candidate_profile
    pack = prof.clients / prof.client
    prof.paths = lambda: {'pack': pack / 'pack.yaml'}
    data = {'manifest': {'inputs': {'estate': {'generator': 'sample'}, 'sets': ['synthetic_v1']}},
            'terminology': {'aliases': [{'term': 'measure', 'phrase': 'metric'}]},
            'shapes': [{'id': 's', 'stage': 'specify'}],
            'tests': {'sets': [{'name': 'synthetic', 'version': 'v1'}]},
            'shape_tests': [{'shape': 's', 'tests': {'set': 'synthetic', 'items': ['A']}}],
            'examples': [{'id': 'example', 'shape': 's', 'approved_by': 'A reviewer', 'approved_on': '2026-01-01'}]}
    store.write('pack.yaml', yaml.safe_dump(data).encode())
    model_hash = write_artifact(prof, pack)
    prof.model_hash = lambda: model_hash
    write_set(prof.estate())
    item = {'id': 'alias:metric', 'kind': 'alias', 'section': 'terminology.aliases', 'state': status,
            'accepted_as': accepted, 'certified_as': certified}
    saved = {'id': 'p1', 'candidate_hash': model_hash, 'items': [item]}
    if snapshot != 'absent':
        payload = (prof.estate() / 'synthetic_v1.json').read_bytes()
        saved['inputs'] = {'pack': f'proposals/p1/{prof.client}', 'set_root': 'proposals/p1/sets', 'fixture': None,
                           'sets': {'synthetic_v1': hashlib.sha256(payload).hexdigest()}}
        if snapshot == 'declared':
            saved['inputs']['declared_sets'] = ['synthetic_v1']
    store.write('proposals/p1/proposal.yaml', yaml.safe_dump(saved).encode())
    monkeypatch.setattr(margin, 'chunks', lambda _: True)
    monkeypatch.setattr(margin, 'EvidenceArms', lambda *args, **kwargs: None)
    monkeypatch.setattr(harness, 'run', lambda *args, **kwargs: tmp_path)
    monkeypatch.setattr(report, 'load', lambda _: ({**manifest(), 'graph': {'artifact': model_hash}}, records(), baseline))
    row = {'id': 's', 'stage': 'specify', 'group': 's', 'born': True, 'replaces': None, 'defined_in': 'pack',
           'tests': {'apart': []}, 'examples': {'of': 1, 'replayed': 1, 'drafts': 0, 'failed': []}}
    monkeypatch.setattr(margin, 'shape_report', lambda *args, **kwargs: [row])
    monkeypatch.setattr(shapescore, 'lines', lambda _: [])
    monkeypatch.setattr('kge.eval.stages.keep_pre', lambda *args, **kwargs: None)
    markers = []
    monkeypatch.setattr(margin, 'mark_gate', lambda _, marker: markers.append(marker))

    ready = status == 'certified'
    assert margin.main(['--hash', model_hash]) == int(not ready)
    assert markers[0]['passed'] is ready
    output = capsys.readouterr().out
    assert 'requires its recorded candidate pack and set root' not in output
    assert 'V05 drafts: every reference SQL and worked example' in output
    if ready:
        assert 'V05 proposal p1: 1 item(s) accepted and certified: passed' in output
    else:
        assert f'V05 proposal p1: alias:metric ({status}) not certified: failed' in output


def test_margin_refuses_outside_candidate_set_before_selection(tmp_path, monkeypatch, capsys, candidate_profile):
    _, prof, store = candidate_profile
    store.write('pack.yaml', b'manifest: {}\n')
    candidate = prof.clients / prof.client
    set_root = tmp_path / 'snapshot'
    set_root.mkdir()
    write_set(tmp_path)
    (set_root / 'synthetic_v1.json').symlink_to(tmp_path / 'synthetic_v1.json')
    monkeypatch.setattr(harness, 'choose_sets', lambda *a, **kw: pytest.fail('outside set reached evaluator'))
    result = margin.check(['--hash', 'abc', '--pack', str(candidate), '--sets-root', str(set_root)])
    assert result == 2
    assert 'synthetic_v1.json does not resolve within its snapshot root' in capsys.readouterr().err


@pytest.mark.parametrize('origin,attached,explicit,expected', [
    (None, False, False, 0), (None, False, True, 0), ('platform', False, False, 0),
    ('platform', True, False, 1), ('pack', False, False, 1),
])
def test_ordinary_margin_does_not_upgrade_reviews_or_hide_missing_shape_evidence(
        tmp_path, monkeypatch, capsys, candidate_profile, origin, attached, explicit, expected):
    baseline, prof, store = candidate_profile
    pack_file = prof.clients / prof.client / 'pack.yaml'
    prof.paths = lambda: {'pack': pack_file}
    store.write('pack.yaml', b'manifest: {}\n')
    name = 'units/old/draft.yaml'
    draft = b'format: 1\nunit: old\nitems: [{id: q, kind: question, accepted_by: Legacy Operator}]\n'
    store.write(name, draft)
    monkeypatch.setattr(margin, 'chunks', lambda _: True)
    monkeypatch.setattr(margin, 'EvidenceArms', lambda *a, **kw: None)
    monkeypatch.setattr(harness, 'run', lambda *a, **kw: tmp_path)
    monkeypatch.setattr(report, 'load', lambda _: (manifest(), records(), baseline))
    monkeypatch.setattr('kge.eval.stages.keep_pre', lambda *a, **kw: None)
    monkeypatch.setattr(margin, 'mark_gate', lambda *a: None)
    row = {'id': 's', 'stage': 'specify', 'group': 's', 'born': True, 'replaces': None, 'defined_in': origin,
           'tests': {'apart': []}, 'examples': {'of': 0, 'replayed': 0, 'drafts': int(attached), 'failed': []}}
    monkeypatch.setattr(margin, 'shape_report', lambda *a, **kw: [row] if origin else [])
    monkeypatch.setattr(shapescore, 'lines', lambda _: [])

    args = ['--hash', 'abc', '--pack', str(pack_file.parent), '--sets-root', str(tmp_path)] if explicit else []
    assert margin.check(args) == expected

    assert store.read(name) == draft
    assert not store.exists('review-upgrade.json')
    out = capsys.readouterr().out
    assert ('V05 approval evidence:' in out) is bool(expected)
    assert 'V05 drafts:' not in out and 'V07 proposal' not in out


@pytest.fixture
def shape_run(tmp_path):
    folder = tmp_path / 'run'
    folder.mkdir()
    (folder / 'manifest.json').write_text(json.dumps({'run_id': 'run', 'graph': {'artifact': 'hash'}}))
    row = {'id': 's', 'stage': 'specify', 'born': True, 'replaces': None, 'tests': {'graph': {'passed': 0, 'of': 0}}}
    (folder / 'shapes.json').write_text(json.dumps({'format': 1, 'run_id': 'run', 'model_hash': 'hash', 'shapes': [row]}))
    return abtest.shapes_of(folder, 'run', 'hash')


@pytest.mark.parametrize('scenario,kept', [
    ('held', True), ('alias', False), ('incomplete', False), ('promoted', False), ('existing', False), ('legacy before', False),
    ('learnable fall', False), ('shape agreement fall', False), ('V07 failure', False), ('V06 failure', False),
    ('approval invalid', False), ('margin fall', False), ('no evidence', False),
])
def test_no_gain_waiver_only_keeps_a_complete_nonfalling_specify_shape(shape_run, scenario, kept):
    edit = {'id': 'shape:s', 'section': 'shapes', 'shape': {'id': 's', 'stage': 'specify'},
            'recipe': {'id': 'recipe'}, 'shape_test': {'shape': 's'}, 'examples': [{'id': 'example'}],
            'set': {'stem': 'synthetic_v1'}}
    lines = ['V05 proposal p1: shape:s (drafted) not certified: failed', 'V05 drafts: 2 not approved: failed',
             'V07 proposal p1: s held at specify: reported']
    previous = {}
    if scenario == 'alias':
        edit = {'id': 'alias:a', 'section': 'terminology.aliases'}
    elif scenario == 'incomplete':
        edit.pop('examples')
    elif scenario == 'promoted':
        edit['shape']['stage'] = 'shadow'
    elif scenario == 'existing':
        previous = shape_run
    elif scenario == 'legacy before':
        previous = None
    elif scenario == 'shape agreement fall':
        previous = {'mirror': abtest._ShapeScore(False, (2, 2), 'shadow')}
        shape_run['mirror'] = abtest._ShapeScore(False, (1, 2), 'shadow')
    elif scenario in {'V07 failure', 'V06 failure'}:
        lines.append(f'{scenario[:3]} refusal: failed')
    elif scenario == 'approval invalid':
        lines.append('V05 approval evidence: invalid or unavailable: failed')
    elif scenario == 'margin fall':
        lines.append(f'FAILED: {report.fell_head([])}:')
    elif scenario == 'no evidence':
        shape_run = {}
    after = [{'set': 'team', 'id': 'Q', 'arm': 'treatment', 'ok': scenario != 'learnable fall'}]
    out = abtest.keep_decision({'learnable_passes': {'team:Q': True}}, after, [edit], lines,
                               before_shapes=previous, after_shapes=shape_run)
    assert out['kept'] is kept and out['gained'] == []
