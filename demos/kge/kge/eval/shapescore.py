"""Report each declared shape's approved tests and worked examples through both checked rules paths.

Scoring changes no gate. Held-out sets are never opened here. Runtime and candidate set roots are supplied by callers;
all expected figures use the ordinary golden judge and its shared truth cache.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from kge.adapters.graphstore import missing_type
from kge.adapters.shadowlog import shadow_log
from kge.eval import approvals, maturity, sets
from kge.eval.asking import each
from kge.eval.run_golden import TruthCache, answer_table, asked_as, asking_runtimes, judge, partial
from kge.services.ask.engine import rulesport, runtrace
from kge.services.ask.engine.config import PRESETS
from kge.services.ask.engine.shadow import normalise
from kge.services.ask.engine.shapestage import Declarations
from kge.semantics.plan import QueryPlan
from kge.semantics.plancheck import CheckedPlan, check_plan

SHAPES = ('MATCH (s:Shape) RETURN s.id AS id, s.label AS label, s.stage AS stage, s.replaces AS replaces, '
          's.coupled_group AS coupled_group, s.defined_in AS defined_in ORDER BY id')
SHAPE_TESTS = ('MATCH (s:Shape)-[:TESTED_BY]->(g:Golden) RETURN s.id AS shape, g.`set` AS set_name, g.version AS version, '
               'g.item AS item ORDER BY shape, set_name, item')
SHAPE_EXAMPLES = ('MATCH (x:WorkedExample)-[:EXAMPLE_OF]->(s:Shape) RETURN x.id AS id, s.id AS shape, '
                  'x.question AS question, x.plan AS plan, x.draft AS draft ORDER BY id')


class CannotScore(RuntimeError):
    """A declared shape could not be evaluated through its own checked adapter."""


@dataclass(frozen=True)
class ShapeTests:
    id: str
    label: str | None
    stage: str
    group: str
    replaces: str | None
    born: bool
    defined_in: str
    tests: tuple[tuple[str, str, str], ...]
    examples: tuple[dict, ...]


def declared(eng) -> list[ShapeTests]:
    """Read only the loaded graph, with metadata independent of the serving template cache."""
    try:
        rows = eng.g.q(SHAPES)
    except Exception as exc:
        if missing_type(exc):
            return []
        raise
    if not rows:
        return []
    declarations = Declarations.of(rows)
    tests, examples = eng.g.q(SHAPE_TESTS), eng.g.q(SHAPE_EXAMPLES)
    out = []
    for row in sorted(rows, key=lambda r: (r.get('defined_in') != 'platform', r['id'])):
        definition = declarations.shapes[row['id']]
        own_examples = []
        for example in examples:
            if example['shape'] == row['id']:
                own_examples.append({**example, 'plan': json.loads(example['plan']) if isinstance(example['plan'], str) else example['plan']})
        out.append(ShapeTests(row['id'], row.get('label'), row['stage'], definition.group, row.get('replaces'), definition.born,
                              row.get('defined_in') or '', tuple((t['set_name'], t['version'], t['item']) for t in tests if t['shape'] == row['id']),
                              tuple(own_examples)))
    return out


def set_file(root: Path, name: str, version: str, declared: list[str] | None = None, *, isolated: bool = False) -> Path | None:
    """Resolve the declared version, never reading a held-out file or guessing another version."""
    if sets.is_heldout(name):
        return None
    stem = approvals.stem(name, version, declared)
    if declared is not None and stem not in declared:
        return None
    direct = sets.shape_path(root, stem, isolated=isolated)
    if direct is not None and direct.is_file() and sets.read(direct)['version'] == version:
        return direct
    if declared is not None:
        return None
    paths = (sets.shape_path(root, p.stem, isolated=isolated) for p in sorted(root.glob(f'{name}_v*.json')))
    found = [p for p in paths if p is not None and sets.read(p)['version'] == version]
    return found[0] if len(found) == 1 else None


def phrasings(root: Path, shape: ShapeTests, declared: list[str] | None = None, *, isolated: bool = False) -> tuple[list[dict], list[dict]]:
    """Base items and every declared alternate, leaving missing, draft and held-out inputs apart."""
    found, apart, seen = [], [], set()
    for name, version, ident in shape.tests:
        reason = 'held out: evaluation only, never a shape test' if sets.is_heldout(name) else None
        path = None if reason else set_file(root, name, version, declared, isolated=isolated)
        if path is None and reason is None:
            reason = f'set {name} {version} not found'
        items = sets.items(path) if path else []
        base = next((i for i in items if i['id'] == ident and not i.get('variant_of')), None)
        if reason is None and base is None:
            reason = 'test does not name a base item'
        if reason:
            apart.append({'set': name, 'item': ident, 'why': reason})
            continue
        for item in items:
            if item['id'] != ident and item.get('variant_of') != ident:
                continue
            key = (name, version, item['id'])
            if key not in seen:
                seen.add(key)
                if not sets.reference_sql(item) or not sets.approved(item):
                    apart.append({'set': name, 'item': item['id'], 'why': 'reference SQL is not approved'})
                else:
                    found.append({**item, '_set': name, '_base': ident})
    return found, apart


def observation(answer: dict) -> dict | None:
    """Only the checked comparison emitted by the forced evaluation seam, never an inferred agreement."""
    return next(iter((answer.get('run_trace') or {}).get('shadow', {}).get('observations', [])), None)


def _ask(eng, question, principal, side, runtimes, *, plan_only=False):
    try:
        with rulesport.forced(side, every_stage=True, plan_only=plan_only) as evidence:
            answer = runtrace.run('answer', lambda: eng.answer(question, principal=principal, config=PRESETS['graph'], runtimes=runtimes),
                                  graph=eng.g)
        observation, _, _ = evidence.require(required=True)
    except rulesport.ForcedUnavailable as exc:
        raise CannotScore(str(exc)) from exc
    answer['run_trace']['shadow'] = {'observations': [observation]}
    return answer, evidence


def _checked_example(example, vocabulary, turn):
    """Check the stored example with words and the selected adapter's permitted vocabulary."""
    try:
        plan = QueryPlan.model_validate(example['plan'])
        turns = []
        def spans(value):
            if isinstance(value, dict):
                if all(k in value for k in ('turn', 'start', 'end')):
                    turns.append(value['turn'])
                for part in value.values():
                    spans(part)
            elif isinstance(value, list):
                for part in value:
                    spans(part)
        spans(example['plan'])
        checked = check_plan(plan, vocabulary, example['question'], turns[0] if turns else turn, words=True)
        return checked.plan if isinstance(checked, CheckedPlan) else None
    except (ValueError, TypeError):
        return None


def _examples(eng, shape, principal, runtimes):
    failed, replayed, total, drafts = [], 0, 0, 0
    for example in shape.examples:
        if example.get('draft'):
            drafts += 1
            continue
        total += 1
        reason = None
        for side in ('graph', 'coded') if not shape.born else ('graph',):
            _, evidence = _ask(eng, example['question'], principal, side, runtimes, plan_only=True)
            reading, vocabulary, turn = evidence.require(required=True)
            actual = evidence.checked_plan
            if actual is None:
                reason = f'{side} declined'
            elif shape.id not in reading.get('graph_shapes', ()):
                reason = 'own shape was not matched'
            elif (approved := _checked_example(example, vocabulary, turn)) is None:
                reason = 'not checked'
            elif normalise(actual.model_dump(mode='json', by_alias=True)) != normalise(approved.model_dump(mode='json', by_alias=True)):
                reason = f'{side} plan differs'
            if reason:
                break
        if reason:
            failed.append({'id': example['id'], 'why': reason})
        else:
            replayed += 1
    return {'replayed': replayed, 'of': total, 'drafts': drafts, 'failed': failed}


def score(eng, shapes: list[ShapeTests], root: Path, principal: str, *, runtimes=None, cache=None, workers=None,
          declared_sets: list[str] | None = None, isolated: bool = False) -> list[dict]:
    """Evaluate only declarations, using one reference truth cache across shapes and adapters."""
    if not shapes:
        return []
    cache = TruthCache() if cache is None else cache
    rows = []
    for shape in shapes:
        items, apart = phrasings(root, shape, declared_sets, isolated=isolated)
        results = {}
        for side in ('coded', 'graph'):
            def ask(item):
                who, rts = asked_as(item, principal), asking_runtimes(item, runtimes)
                answer, _ = _ask(eng, item['question'], who, side, rts)
                verdict = judge(item, answer, w=eng.w, runtimes=rts, default_unit=next(iter(eng.UNIT_ORDER), None),
                                readable_units=eng.g.readable_units(who), principal=who, cache=cache)
                return answer, verdict
            results[side] = each(ask, items, lambda i: i['id'], workers)
        totals = {side: {'passed': 0, 'of': 0, 'wrong': 0} for side in results}
        agreement, matched, detail, eligible = [], 0, [], set()
        for index, item in enumerate(items):
            outcomes = {side: results[side][index] for side in results}
            if any(verdict['status'] in ('draft', 'unavailable') for _, verdict in outcomes.values()):
                apart.append({'set': item['_set'], 'item': item['id'], 'why': 'expectation unavailable on an evaluated runtime'})
                continue
            eligible.add(item['_base'])
            for side, (answer, verdict) in outcomes.items():
                total = totals[side]
                total['of'] += 1
                total['passed'] += verdict['status'] == 'passed'
                total['wrong'] += verdict['status'] == 'failed' and bool(partial(answer) or answer_table(answer) is not None)
            obs = observation(outcomes['coded'][0])
            if obs is not None:
                agreement.append(obs)
                matched += shape.id in obs.get('graph_shapes', ())
            detail.append({'set': item['_set'], 'item': item['id'], 'question': item['question'],
                           'sides': {s: {'status': v['status'], 'why': v.get('why', '')} for s, (_, v) in outcomes.items()},
                           'comparison': obs})
        buckets = maturity.tally(agreement)
        counted = maturity.total(buckets) if shape.born else buckets['live']
        excluded = 0 if shape.born else buckets['new_phrase'].compared + buckets['via_terms'].compared
        rows.append({'id': shape.id, 'label': shape.label, 'stage': shape.stage, 'group': shape.group, 'replaces': shape.replaces,
                     'born': shape.born, 'defined_in': shape.defined_in,
                     'tests': {'phrasings': len(items), 'items': sorted(eligible), 'apart': apart, **totals},
                     'agreement': {'agreed': counted.agreed, 'of': counted.compared, 'new_phrase': excluded,
                                   'unscored': totals['coded']['of'] - len(agreement)},
                     'matched': {'graph_matched': matched, 'of': totals['coded']['of']},
                     'examples': _examples(eng, shape, principal, runtimes), 'detail': detail})
    return rows


def evidence_fields(row):
    """The existing stage-selector contract, without release-event fields assigned by the fold."""
    examples = row['examples']
    return {'tests_passed': row['tests']['graph']['passed'],
            'tests_total': row['tests']['graph']['of'] if row['born'] else row['agreement']['of'],
            'wrong_figures': row['tests']['graph']['wrong'], 'agreed': row['agreement']['agreed'],
            'examples_replayed': examples['of'] > 0 and examples['of'] == examples['replayed'],
            'items': frozenset(row['tests']['items'])}


def maturity_tests(row):
    """Preserve distinct test and comparison denominators in the current maturity contract."""
    return maturity.Tests(passed=row['tests']['graph']['passed'], total=row['tests']['graph']['of'],
                          wrong=row['tests']['graph']['wrong'], agreed=row['agreement']['agreed'],
                          compared=row['agreement']['of'], examples_replayed=row['examples']['of'] > 0 and
                          row['examples']['of'] == row['examples']['replayed'], drafts=row['examples']['drafts'],
                          items=frozenset(row['tests']['items']))


def live_counts(observations, shape, *, mirror):
    buckets = maturity.tally(o for o in observations if shape in o.get('shapes', ()))
    counted = buckets['live'] if mirror else maturity.total(buckets)
    return {'compared': counted.compared, 'agreed': counted.agreed,
            'new_phrase': buckets['new_phrase'].compared + buckets['via_terms'].compared if mirror else 0}


def live(prof, rows):
    """Read retained evidence once for the served release, reporting unavailable evidence without gating."""
    if not rows:
        return {}
    try:
        release = prof.serve().identity().get('release')
        if not release:
            return {r['id']: {'release': None, 'why': 'no served release'} for r in rows}
        observations = list(shadow_log(prof.run_dir(), prof.client).read(release))
        return {r['id']: {'release': release, **live_counts(observations, r['id'], mirror=not r['born'])} for r in rows}
    except Exception as exc:
        return {r['id']: {'release': None, 'why': type(exc).__name__} for r in rows}


def gate_rows(rows):
    """Only identifiers, declarations and counts, never per-phrasing content or free-text explanations."""
    out = []
    for row in rows:
        clean = {k: v for k, v in row.items() if k not in ('detail', 'label', 'live')}
        clean['tests'] = {**row['tests'], 'apart': [{k: a[k] for k in ('set', 'item')} for a in row['tests']['apart']]}
        clean['examples'] = {**row['examples'], 'failed': [{'id': f['id']} for f in row['examples']['failed']]}
        clean['live'] = {k: v for k, v in row.get('live', {}).items() if k != 'why'}
        out.append(clean)
    return out


def lines(rows):
    if not rows:
        return ['no question shape is declared (the preload or the pack): nothing to score']
    result = []
    for row in rows:
        kind = 'born in graph' if row['born'] else f"mirror of {row['replaces']}"
        live = row.get('live', {})
        observed = (f"live agreement {live['agreed']} of {live['compared']} on release {live['release']}"
                    if live.get('release') else 'live agreement unavailable')
        result.append(f"{row['id']} ({row['stage']}, group {row['group']}, {kind}): "
                      f"graph tests {row['tests']['graph']['passed']} of {row['tests']['graph']['of']}, "
                      f"coded {row['tests']['coded']['passed']} of {row['tests']['coded']['of']}, "
                      f"wrong figures {row['tests']['graph']['wrong']} (coded {row['tests']['coded']['wrong']}), "
                      f"agreement {row['agreement']['agreed']} of {row['agreement']['of']} "
                      f"({row['agreement']['new_phrase']} non-baseline), graph matched {row['matched']['graph_matched']} "
                      f"of {row['matched']['of']}, examples {row['examples']['replayed']} of {row['examples']['of']}, {observed}")
    return result
