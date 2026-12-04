"""The quality service's routes for golden sets, evaluation runs, and shape maturity."""
from __future__ import annotations

from fastapi import APIRouter, Body as FastBody, Depends, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse

from kge.ports import StoreError
from kge.services import identity
from kge.services.http import Body, matrix, principal, served
from kge.services.onboard import JobRefused
from kge.services.quality import service
from kge.services.quality.models import Comparison, Disagreement, Disagreements, ReviewDecision, ReviewStatus, ShapesView

router = APIRouter()


class EvalRequest(Body):
    arm: str | None = None
    runtimes: list[str] | None = None


@router.get("/golden", tags=["internal: quality"])
def golden(who: str = Depends(principal)):
    """Internal: the profile's golden sets, the page's sample questions: each set's name, version and questions, as text alone;
    never an expectation, a figure or SQL, and never the held-out set; and the samples the page shows first, the
    questions the default arm answered as expected in the profile's A/B baseline, and the misses it marks as known
    misses, those the baseline records the default arm failing (kge/eval/sets.py golden); and golden20, the showcase
    questions the client's pack declares (tests.showcase) where they are this set's, empty otherwise. A question on a
    unit the caller may not read is in none. A pack store that cannot be read is a 503."""
    eng = served.engine()
    meta = dict(service.suggestions_meta(served.PROFILE, eng, identity.readable_units(eng, who)))
    unreadable = meta.pop("unreadable_questions", set())
    try:
        shown = service.golden(served.PROFILE, eng, served.DEFAULT_ARM, follow_stored=not served.SERVE_HASH)
    except StoreError:
        raise HTTPException(503, "The pack store cannot be read right now: try again shortly.") from None
    sets = [
        {
            **s,
            "questions": [q for q in s.get("questions", []) if q not in unreadable],
            "samples": [q for q in s.get("samples", []) if q not in unreadable],
            "misses": [q for q in s.get("misses", []) if q not in unreadable],
            "golden20": [q for q in s.get("golden20", []) if q not in unreadable],
        }
        for s in shown
    ]
    result = {
        "sets": sets,
        **meta,
    }
    if served.SERVE_HASH:
        result["preview"] = {"hash": served.SERVE_HASH, "released": served.SERVE_RELEASED,
                             "banner": f"Artifact {served.SERVE_HASH}, released" if served.SERVE_RELEASED else f"Candidate {served.SERVE_HASH}, not released"}
    return result


@router.get("/ab", tags=["internal: quality"])
def ab():
    """Internal: the A/B harness's runs (make ab, with the API stopped), newest first: what ran each arm, and where its report is;
    and the profile's A/B baseline, by its file's name, or None for a profile with none (a run is then reported alone)."""
    try:
        return service.ab(served.PROFILE, follow_stored=not served.SERVE_HASH)
    except StoreError:
        raise HTTPException(503, "The pack store cannot be read right now: try again shortly.") from None


@router.get("/ab/{run_id}/report.html", tags=["internal: quality"])
def ab_report(run_id: str):
    """Internal: one run's report, as kge/eval/report.py wrote it from the run's records."""
    found = service.report(served.PROFILE, run_id)
    if found is None:
        raise HTTPException(404, f"no A/B run {run_id}; make ab writes one (stop the API first)")
    return FileResponse(found, media_type="text/html")


def evaluator(who: str = Depends(principal)) -> str:
    """Starting a run needs the building process or an administrator role."""
    graph = served.engine().g
    if not (graph.may(who, "building") or "admin" in graph.acting_roles(who) or served.ids().is_admin(who)):
        raise HTTPException(403, "Only identities with the building process or admins may start an evaluation run.")
    return who


@router.post("/eval", tags=["internal: quality"])
def run_eval(body: EvalRequest | None = FastBody(default=None), who: str = Depends(evaluator)):
    """Internal: building identities and admins may start the profile's evaluation job, with the caller's access."""
    try:
        started = service.start_eval(
            served,
            who,
            arm=body.arm if body is not None else None,
            runtimes=body.runtimes if body is not None else None,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except JobRefused as exc:
        raise HTTPException(exc.status, exc.message) from None
    return JSONResponse(started, status_code=202)


@router.get("/eval", tags=["internal: quality"])
def get_eval(who: str = Depends(evaluator)):
    """Internal: building identities and admins may read the running evaluation job state or the latest stored results."""
    try:
        found = service.eval_results(served)
    except JobRefused as exc:
        raise HTTPException(exc.status, exc.message) from None
    if found is None:
        raise HTTPException(404, "no evaluation results found; run POST /eval first")
    return found


@router.get("/shapes", tags=["internal: quality"], response_model=ShapesView)
def shapes(who: str = Depends(evaluator)) -> ShapesView:
    """Internal: building identities and admins read folded evidence for question shapes.

    The view includes coupled groups, declared stages, test and live counts, consecutive qualifying
    releases, and next-stage verdicts. Below the evidence floor, the view reports insufficient live evidence.
    """
    return service.shapes(served.engine())


reviewing = matrix("review", "certification")


@router.get("/shapes/disagreements", tags=["internal: governance"], response_model=Disagreements,
            response_model_exclude_unset=True)
def disagreements(who: str = Depends(reviewing), status: ReviewStatus = "open", release: str | None = None,
                  shape: str | None = None, comparison: Comparison | None = None,
                  limit: int = Query(default=50, ge=1, le=200)) -> Disagreements:
    """Internal: certifying stewards read disagreements and takeovers within their readable units.

    Observations keep normalized plans, declared names and span positions. They omit the asker's text and identity,
    SQL, figures and rows. An entity-key scalar is represented by its type. Viewing an earlier release requires
    its verified source inventory and access to every source in it.
    """
    try:
        return service.disagreements(served.PROFILE, served.engine(), who, status=status, release=release,
                                     shape=shape, comparison=comparison, limit=limit)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except (StoreError, OSError):
        raise HTTPException(503, "The shadow log is unavailable. Try again shortly.") from None


@router.post("/shapes/disagreements/{id}", tags=["internal: governance"], status_code=201,
             response_model=Disagreement, response_model_exclude_unset=True)
def review_disagreement(id: str, body: ReviewDecision, who: str = Depends(reviewing)) -> Disagreement:
    """Internal: append a certifying steward's decision on a visible observation.

    The latest decision applies. A decision of needs a test includes the steward's own reproduction.
    """
    try:
        return service.record_review(served.PROFILE, served.engine(), who, id, body)
    except LookupError:
        raise HTTPException(404, "No disagreement or takeover you may review.") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    except (StoreError, OSError):
        raise HTTPException(503, "The shadow log is unavailable. Try again shortly.") from None
