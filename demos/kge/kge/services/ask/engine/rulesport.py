"""The rules-planner port (docs/use-cases/kge/platform/question-shapes.md §4.3, #450 requirement 1).

Public Ask asks one port for the rules reading of a question and never branches on which adapter gives it. An adapter
takes a `RulesQuestion` and returns a `Propose`, a `Clarify` or an `Abstain` (`kge.semantics.plan.PlanReply`), and
nothing else: `planned` refuses any other reply, so a new adapter cannot hand the caller a shape it does not know.
The reply then goes where the coded reading always went: the plan checks, the compiler and the SQL gate, through the
`Planner` (`planner.py`); an adapter calls neither the model nor the warehouse.

Adapters:

| Adapter | Where | Reads |
|---|---|---|
| `coded` | `planrules.Coded` | `planrules.followup`, else `planrules.read` on the vocabulary a clarification's choice narrows: the coded shapes in `planshapes` |
| `graph` | `graphplanner.GraphPlanner` | The same, with the graph's question shapes and clarification rules (`graphview.Graph.templates`) in place of the coded shape steps |

`rules_planner()` gives the coded adapter on every question, so every served answer is the coded one; the graph adapter
is given only by name (`rules_planner('graph')`), for tests and the comparison to come (#450 requirement 4), and the
stage selector (`shapestage.select`) is what will pick which reply is served.

Neither the port nor its adapters live in `kge/ports.py` or `kge/adapters/`: the coded and the graph adapters
are CPU-only planning code in the `core` layer, reaching no backend, and the port names the plan types of
`kge.semantics.plan`, which `kge/ports.py`, the lowest layer, cannot import.

`RulesQuestion.engine` hands an adapter the whole engine, which the coded adapter reads its release through. That an
adapter asks neither the model nor the warehouse is its own duty, not one the port enforces: the graph adapter's
tests hold it to that (`tests/unit/test_graph_planner.py`).
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Protocol, runtime_checkable

from kge.adapters.shadowlog.record import comparison_of
from kge.ports import SHADOW_COMPARISONS, SHADOW_OUTCOMES
from kge.semantics.plan import Abstain, Clarify, HistoryEntry, PlanReply, Propose, QueryPlan
from kge.semantics.planvocabulary import Vocabulary
from kge.services.ask.engine import graphplanner, planrules
from kge.services.ask.engine.question import Request

REPLIES = (Propose, Clarify, Abstain)
_forced = ContextVar('evaluation_rules_planner', default=None)
_evaluation = ContextVar('evaluation_rules_readings', default=None)


@dataclass(frozen=True)
class Forced:
    """An evaluation-only adapter override; build-time scoring includes specify templates."""
    side: str
    every_stage: bool = False
    plan_only: bool = False


class ForcedUnavailable(RuntimeError):
    """The requested evaluation adapter could not produce its own reading."""


@dataclass
class _Evaluation:
    """Evidence for one forced call or one candidate scope, never a response model."""
    entered: bool = False
    reading: tuple | None = None
    checked_plan: QueryPlan | None = None
    retained: bool = False
    failed: bool = False

    def require(self, *, required=False):
        """Only an unentered nonnumeric parity path may have no checked reading."""
        if self.failed or (self.reading is None and (self.entered or required)):
            raise ForcedUnavailable('the engine did not supply one checked forced rules reading')
        return self.reading

    def retain(self):
        """Mark this candidate scope as the final one after scope fallback has been decided."""
        if self.retained:
            self.failed = True
            self.reading = None
            raise ForcedUnavailable('the evaluation scope was retained twice')
        self.retained = True


@contextmanager
def forced(side: str, *, every_stage: bool = False, plan_only: bool = False):
    """Only evaluation entry points set this override. No API setting selects a serving adapter."""
    if side not in ('coded', 'graph'):
        raise ValueError('the forced rules planner must be coded or graph')
    token = _forced.set(Forced(side, every_stage, plan_only))
    evidence = _Evaluation()
    reporting = _evaluation.set(evidence)
    try:
        yield evidence
    finally:
        _evaluation.reset(reporting)
        _forced.reset(token)


def forced_side() -> Forced | None:
    """The evaluation override, or None on ordinary serving paths."""
    return _forced.get()


@contextmanager
def evaluation_scope():
    """Isolate one scope attempt; only a retained final attempt contributes to its caller."""
    parent = _evaluation.get()
    if parent is None:
        yield None
        return
    evidence = _Evaluation()
    token = _evaluation.set(evidence)
    try:
        yield evidence
        if evidence.retained:
            if parent.retained or parent.failed or parent.reading is not None:
                parent.failed = True
                parent.reading = None
                raise ForcedUnavailable('more than one evaluation scope was retained')
            parent.entered, parent.reading = evidence.entered, evidence.reading
            parent.checked_plan = evidence.checked_plan
            parent.failed, parent.retained = evidence.failed, True
    finally:
        _evaluation.reset(token)


def planner_entered():
    """Mark entry after the request's pre-planner refusals, before any forced reading is attempted."""
    if (evidence := _evaluation.get()) is not None:
        if evidence.retained:
            evidence.failed = True
            evidence.reading = None
            raise ForcedUnavailable('the final evaluation scope is already retained')
        evidence.entered = True


def record_forced(observation, vocabulary, turn, *, checked_plan: QueryPlan | None = None):
    """Keep the selected checked reading once, after its inputs validate, in this evaluation scope only."""
    evidence = _evaluation.get()
    if evidence is not None:
        valid = (isinstance(observation, Mapping) and observation.get('comparison') in SHADOW_COMPARISONS
                 and observation.get('graph_outcome') in SHADOW_OUTCOMES and observation.get('coded_outcome') in SHADOW_OUTCOMES
                 and observation['comparison'] == comparison_of(observation['graph_outcome'], observation['coded_outcome'],
                                                                observation['comparison']))
        if evidence.retained or not evidence.entered or evidence.reading is not None or evidence.failed or not valid:
            evidence.failed = True
            evidence.reading = None
            raise ForcedUnavailable('forced evidence is invalid, missing planner entry or was recorded more than once')
        evidence.reading = (observation, vocabulary, turn)
        evidence.checked_plan = checked_plan


@dataclass(frozen=True)
class RulesQuestion:
    """What a rules adapter reads: the engine whose release it plans against, the parsed request, the words as the
    caller asks them (`question`, which a clarification's choice is matched against), the release's plan vocabulary
    for this principal and scope, the run config, the turn id, the conversation so far and whether the request reads a
    cohort."""
    engine: Any
    request: Request
    question: str
    vocabulary: Vocabulary
    cfg: Any
    turn: str
    history: tuple[HistoryEntry, ...] = ()
    cohort: bool = False


@runtime_checkable
class RulesPlanner(Protocol):
    """One rules adapter: `name` says which, for a trace or an observation; `plan` reads one question, CPU only."""
    name: str

    def plan(self, question: RulesQuestion) -> PlanReply: ...


def planned(planner: RulesPlanner, question: RulesQuestion) -> PlanReply:
    """The adapter's reply to one question, refused with `TypeError` unless it is a `Propose`, `Clarify` or `Abstain`."""
    reply = planner.plan(question)
    if not isinstance(reply, REPLIES):
        raise TypeError(f'The {planner.name} rules planner replied {type(reply).__name__}, not a plan reply.')
    return reply


def rules_planner(adapter: str = 'coded') -> RulesPlanner:
    """The adapter that plans the rules path: the coded one, which serves every answer. The graph adapter (#518) is
    given by name, for tests and the comparison to come, and serves nothing; any other name is refused."""
    adapters = {'coded': planrules.CODED, 'graph': graphplanner.GRAPH}
    if adapter not in adapters:
        raise ValueError(f'No rules planner is named {adapter!r}: the adapters are {", ".join(adapters)}.')
    return adapters[adapter]
