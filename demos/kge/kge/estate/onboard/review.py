"""The business team's acceptance and the steward's certification of drafted items (accept, certify), a unit's
or an open improvement proposal's, a reviewer's approval of a shape proposal's drafted reference SQL and worked examples
(approve), and a reviewer's rejection of an improvement proposal (reject), which removes it."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import logging
import os
import re
import shutil
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from tempfile import TemporaryDirectory

import yaml

from kge.compiler import approvals as example_approvals, compile as compiler, inputs, pack as packs
from kge import packstore
from kge.adapters import appstate
from kge.eval import approvals as test_approvals, sets as eval_sets
from kge.pipeline import access_table, lease, review_upgrade, unit_history
from kge.pipeline.objstore import (PENDING_PROPOSAL, Refused, proposal_pending, read_proposal_record, read_proposal_snapshot,
                                  rejection_key, work_key)
from kge.ports import StoreConflict
from kge.estate.onboard.common import (
    HEADER,
    NEEDS_ROWS,
    OnboardError,
    UPDATE,
    _accepted_items,
    _acting_role,
    _business,
    _commit_manifest,
    _history_entry,
    _item,
    _land,
    _manifest,
    _read_record,
    _record_bytes,
    _state,
    _steward,
    _unit,
    permissions,
)


def _reviewed_items(prof, items, unit=None, version=None, scope=None, entries=None, reader=None):
    """Display the original reviewer from audit; role ids alone never identify the person who reviewed."""
    people = reader if reader is not None else access_table.Access.for_profile(prof)
    audits = {}
    shown = []
    for item in items:
        name = unit or item.get("unit")
        if name not in audits:
            audits[name] = unit_history.review_audit(prof, name, version, scope, entries=entries) if name else {}
        visible = _item(item)
        for step in ("accepted", "certified"):
            review = audits[name].get(item["id"], {}).get(step, {})
            visible.pop(f"{step}_by", None)
            visible.pop(f"{step}_name", None)
            if item.get(f"{step}_as") and review:
                visible[f"{step}_by"] = review["by"]
                visible[f"{step}_name"] = people.name_of(review["by"])
        shown.append(visible)
    return shown


def _accepted_by(prof, unit: str, item: dict, version: int | None = None, scope: str | None = None) -> str | None:
    """Own acceptance is a person check from history, not a comparison of role ids."""
    accepted = unit_history.review_audit(prof, unit, version, scope).get(item["id"], {}).get("accepted", {})
    by = accepted.get("by") or item.get("accepted_by")
    if not by:
        raise OnboardError(409, f"{item['id']} has no acceptance history: accept it again with its review audit")
    return by


def _without_people(record: dict) -> dict:
    """Names may be removed only after their review has been preserved."""
    for item in record.get("items", []):
        for step in ("accepted", "certified"):
            if item.get(f"{step}_by") and not item.get(f"{step}_as"):
                raise ValueError("legacy review must be upgraded before writing")
            item.pop(f"{step}_by", None)
    return record


def _open_proposal_id(store) -> str | None:
    pids = sorted({p.split("/")[1] for p in store.list("proposals") if p.endswith("/proposal.yaml") and p.count("/") == 2})
    return pids[-1] if pids else None


def require_no_pending_proposal(prof) -> None:
    """Keep every proposal awaiting human review, including one outside the selected unit."""
    store = packstore.for_profile(prof)
    for name in store.list("proposals"):
        if name.endswith("/proposal.yaml") and name.count("/") == 2:
            try:
                record = read_proposal_record(store, name)
            except ValueError as exc:
                raise OnboardError(409, str(exc)) from None
            if proposal_pending(record, prof.model_hash()):
                raise OnboardError(409, PENDING_PROPOSAL)


def _read_proposal(store, pid: str) -> tuple[dict, bytes]:
    name = f"proposals/{pid}/proposal.yaml"
    if not store.exists(name):
        raise OnboardError(409, f"proposal {pid} does not exist: run improve first")
    try:
        record, data = read_proposal_snapshot(store, name)
        if all(item.get("unit") for item in record.get("items", [])) and review_upgrade.read(store, name, record) is not record:
            return read_proposal_snapshot(store, name)
        return record, data
    except ValueError as exc:
        raise OnboardError(409, str(exc)) from None


def _proposal_bytes(record: dict) -> bytes:
    return (HEADER + yaml.safe_dump(_without_people(record), sort_keys=False, width=4096)).encode()


@dataclass(frozen=True)
class _ProposalWrite:
    store: packstore.Store
    name: str
    before: bytes | None
    after: bytes


@dataclass(frozen=True)
class ShapePromotion:
    proposal_id: str
    model_hash: str
    pack: Path
    sets: Path
    writes: tuple[_ProposalWrite, ...]


def _stored_bytes(store: packstore.Store, name: str) -> bytes | None:
    try:
        return store.read(name)
    except FileNotFoundError:
        return None


def _proposal_source(store: packstore.Store, name: str) -> bytes:
    """Read exactly the owned proposal key, refusing a mirror alias to another file."""
    try:
        if store.path(name).resolve() != store.root.resolve() / name:
            raise ValueError("proposal file resolves to another path")
    except (OSError, RuntimeError, ValueError) as exc:
        raise OnboardError(409, f"proposal source {name} is missing or invalid") from exc
    try:
        return store.read(name)
    except FileNotFoundError as exc:
        raise OnboardError(409, f"proposal source {name} is missing or invalid") from exc


def _set_promotion(prof, store, prefix: str, candidate, base, new: tuple[str, ...], record: dict,
                   set_items: list[dict]) -> _ProposalWrite:
    """Resolve a reviewed set from its recorded snapshot and derive its installed destination."""
    if (base is None or candidate is None or len(new) != 1 or len(set_items) != 1
            or not set(base.sets).issubset(candidate.sets)
            or (candidate.fixture, candidate.generator) != (base.fixture, base.generator)
            or new[0] not in candidate.sets or not re.fullmatch(r"shapes_[a-z0-9][a-z0-9_]*_v1", new[0])):
        raise OnboardError(409, "a proposal must add exactly one shape test set without changing the existing set root")
    stem = new[0]
    snapshot = record.get("inputs")
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("set_root"), str):
        raise OnboardError(409, "the proposal has no recorded candidate set root")
    if "declared_sets" not in snapshot:
        raise OnboardError(409, "the proposal has no recorded input declarations. Rebuild and recheck it before granting approval credit")
    root = PurePosixPath(snapshot["set_root"])
    if (root.parent.as_posix() != prefix or root.name in {prof.client, ".."} or "\\" in root.name
            or root.as_posix() != snapshot["set_root"] or snapshot.get("pack") != f"{prefix}/{prof.client}"
            or "fixture" not in snapshot or snapshot["fixture"] != candidate.fixture
            or snapshot["declared_sets"] != list(candidate.sets)):
        raise OnboardError(409, "the proposal's candidate paths or input declarations differ from its recorded snapshot")
    name = f"{stem}.json"
    source = (root / name).as_posix()
    target = f"{candidate.fixture}/{name}" if candidate.fixture else name
    expected = {"root": "fixture" if candidate.fixture else "estate", "path": target}
    item = set_items[0]
    if (item.get("id") != f"set:{stem}" or item.get("set") != stem
            or item.get("file") != source or item.get("promote_to") != expected):
        raise OnboardError(409, "the proposal's reviewed set does not match its source and destination")
    data = _proposal_source(store, source)
    digests = snapshot.get("sets")
    if not isinstance(digests, dict) or digests.get(stem) != hashlib.sha256(data).hexdigest():
        raise OnboardError(409, f"{name} differs from the proposal's recorded set snapshot")
    try:
        document = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        document = None
    if not isinstance(document, dict) or not isinstance(document.get("items"), list):
        raise OnboardError(409, f"{name} must be a JSON object with an items list")
    target_store = store if candidate.fixture else packstore.Store(prof.estate())
    before = _stored_bytes(target_store, target)
    if before is not None and before != data:
        raise OnboardError(409, f"the installed set root already holds {name} with different bytes")
    return _ProposalWrite(target_store, target, before, data)


def _proposal_promotion(prof, store, pid: str, record: dict, before: bytes | None) -> list[_ProposalWrite]:
    prefix = f"proposals/{pid}"
    pack_key = f"{prefix}/{prof.client}/pack.yaml"
    set_items = [item for item in record.get("items", []) if item.get("kind") == "set"]
    if set_items:
        candidate_bytes = _proposal_source(store, pack_key)
    elif store.exists(pack_key):
        candidate_bytes = store.read(pack_key)
    else:
        local_pack = store.path(pack_key)
        if not local_pack.is_file():
            raise OnboardError(409, f"proposal {pid} has no candidate pack.yaml")
        candidate_bytes = local_pack.read_bytes()
    if before is None:
        raise FileNotFoundError(store.path("pack.yaml"))
    base = inputs.read_declared(store.root)
    candidate = inputs.read_declared(store.path(pack_key).parent)
    existing = set(base.sets) if base is not None else set()
    additions = tuple(stem for stem in candidate.sets if stem not in existing) if candidate is not None else ()
    installed = bool(set_items) and before == candidate_bytes
    if installed:
        additions = tuple(item.get("set", "") for item in set_items)
    writes = [_set_promotion(prof, store, prefix, candidate, base, additions, record, set_items)] if set_items or additions else []
    if installed and writes[0].before != writes[0].after:
        raise OnboardError(409, "the installed proposal pack is missing its reviewed set: recover the pair before retrying")
    return [*writes, _ProposalWrite(store, "pack.yaml", before, candidate_bytes)]


def _restore_proposal_writes(attempted: list[tuple[_ProposalWrite, packstore.WriteReceipt | None]],
                             failure: Exception) -> str | None:
    """Restore in dependency order, retaining the inputs and history of any unresolved review."""
    blocked_by = None
    for change, receipt in reversed(attempted):
        if blocked_by is not None:
            reason = "the installed pack may still declare it" if blocked_by == "pack.yaml" else f"{blocked_by} could not be restored"
            failure.add_note(f"kept {change.name} because {reason}")
            continue
        try:
            change.store.restore(change.name, change.before, change.after, receipt)
        except Exception as restore_error:
            failure.add_note(f"could not restore {change.name}: {restore_error}")
            blocked_by = change.name
    return blocked_by


def _current_pack(prof, store) -> tuple[str, bytes | None]:
    """Bind the installed pack check and promotion to the same bytes and store generation."""
    before = _stored_bytes(store, "pack.yaml")
    if os.getenv("STORE_URL", "").strip():
        if store.exists("pack.lock"):
            store.read("pack.lock")
        for name in store.list("units"):
            if name.endswith("/draft.yaml"):
                store.read(name)
    return packs.read(prof.clients, prof.client, lock=True).hash, before


def pending_shape_promotion(prof, *, proposal_id: str | None = None) -> ShapePromotion | None:
    """Resolve the current review, or the exact review a checked job is publishing."""
    store = packstore.for_profile(prof)
    pid = _open_proposal_id(store) if proposal_id is None else proposal_id
    if pid is None:
        return None
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", pid):
        raise OnboardError(400, "invalid proposal id")
    try:
        record = read_proposal_record(store, f"proposals/{pid}/proposal.yaml")
    except ValueError as exc:
        raise OnboardError(409, str(exc)) from None
    items = record.get("items", [])
    if not any(item.get("kind") == "set" for item in items):
        if proposal_id is not None:
            raise OnboardError(409, f"proposal {pid} has no shape set to install")
        return None
    reviewed = all(isinstance(item.get(field), str) and item[field]
                   for item in items for field in ("accepted_as", "certified_as"))
    state = record.get("state")
    if proposal_id is None and (not proposal_pending(record, prof.model_hash())
                                or state in ("drafted", "accepted") and not reviewed):
        return None
    model_hash = record.get("candidate_hash")
    checked_run = record.get("after_run_id")
    if (state != "certified" or not reviewed or record.get("heldout_fell") or record.get("kept") is not True
            or not isinstance(checked_run, str) or not checked_run or record.get("id") != pid
            or record.get("client") not in (None, prof.client) or not isinstance(model_hash, str)
            or not re.fullmatch(r"[a-f0-9]{64}", model_hash)):
        raise OnboardError(409, f"proposal {pid} is not an accepted and certified checked shape proposal")
    current, before = _current_pack(prof, store)
    writes = _proposal_promotion(prof, store, pid, record, before)
    if before != writes[-1].after and current != record.get("base_hash"):
        raise OnboardError(409, "the pack changed since this proposal: release or discard those edits, then run improve again")
    snapshot = record["inputs"]
    return ShapePromotion(pid, model_hash, store.path(snapshot["pack"]), store.path(snapshot["set_root"]), tuple(writes))


def _install_promotion(writes: Iterable[_ProposalWrite]) -> None:
    attempted = []
    try:
        for change in writes:
            if change.before != change.after:
                receipt = packstore.WriteReceipt()
                attempted.append((change, receipt))
                change.store.write(change.name, change.after, receipt=receipt)
    except Exception as failure:
        if _restore_proposal_writes(attempted, failure):
            logging.getLogger(__name__).warning("shape proposal installation requires recovery", exc_info=True)
            status = 409 if isinstance(failure, StoreConflict) else 503
            raise OnboardError(status, "Shape installation requires recovery. Check the installed pack and shape set before retrying.") from failure
        raise


def stage_shape_promotion(plan: ShapePromotion) -> tuple[_ProposalWrite, ...]:
    """Stage the reviewed pair only in the onboarding job's local working inputs."""
    writes = []
    for change in plan.writes:
        local = packstore.Store(change.store.root)
        before = _stored_bytes(local, change.name)
        if before != change.after:
            writes.append(_ProposalWrite(local, change.name, before, change.after))
    _install_promotion(writes)
    return tuple(writes)


def restore_staged_promotion(writes: Iterable[_ProposalWrite]) -> None:
    """Discard the job-local staging if the candidate fails its checks."""
    failure = RuntimeError("could not restore the staged shape proposal")
    if _restore_proposal_writes([(change, None) for change in writes], failure):
        raise failure


def publish_shape_promotion(plan: ShapePromotion, *, extra: Iterable[_ProposalWrite] = ()) -> None:
    """Install the set and any job artifacts before publishing the declaring pack."""
    _install_promotion((*plan.writes[:-1], *extra, plan.writes[-1]))


def promotion_evidence(plan: ShapePromotion) -> dict:
    shape_set, pack = plan.writes
    return {"proposal_id": plan.proposal_id, "model_hash": plan.model_hash,
            "base_sha256": hashlib.sha256(pack.before).hexdigest(),
            "pack_sha256": hashlib.sha256(pack.after).hexdigest(),
            "set_sha256": hashlib.sha256(shape_set.after).hexdigest()}


def prepare_shape_promotion(store, prof, evidence: dict, run: dict) -> Callable[[bytes], None]:
    """Rebind a passing run to the reviewed inputs and return that job's work publisher."""
    path = prof.run_dir() / lease.LEASE_FILE
    local = json.loads(path.read_text()) if path.is_file() else {}
    held = lease.holder(store, prof.client)
    if held is None or held["command"] != "onboard" or held["token"] != local.get("token"):
        raise Refused("onboard: the job no longer holds the client's lease")
    lock = prof.clients / prof.client / "pack.lock"
    lock_bytes = lock.read_bytes()
    pack = lock.with_name("pack.yaml")
    if (hashlib.sha256(pack.read_bytes()).hexdigest() != evidence["pack_sha256"]
            or run.get("hash") != evidence["model_hash"] or (run.get("gate") or {}).get("passed") is not True):
        raise Refused("onboard: the checked inputs do not match the shape promotion")
    plan = pending_shape_promotion(prof, proposal_id=evidence["proposal_id"])
    if plan is None or promotion_evidence(plan) != evidence:
        raise Refused("onboard: the reviewed shape promotion changed before publication")
    shape_set, pack_write = plan.writes
    set_path = shape_set.store.path(shape_set.name)
    if not set_path.is_file() or set_path.read_bytes() != shape_set.after:
        raise Refused("onboard: the checked work is missing the reviewed shape set")
    old_lock = _stored_bytes(pack_write.store, "pack.lock")
    lock_write = _ProposalWrite(pack_write.store, "pack.lock", old_lock, lock_bytes)

    def publish(payload: bytes) -> None:
        with TemporaryDirectory() as root:
            work = packstore.Store(Path(root), remote=store)
            name = work_key(prof)
            archive = _ProposalWrite(work, name, _stored_bytes(work, name), payload)
            publish_shape_promotion(plan, extra=(archive, lock_write))

    return publish


def _transition_proposal(prof, pid: str | None, item: str | list[str], who: str, on: str | None, certify_: bool) -> dict:
    (_steward if certify_ else _business)(prof, who)
    acting = _acting_role(prof, who, "certify" if certify_ else "accept")
    on = on or dt.datetime.now(dt.timezone.utc).date().isoformat()
    store, changed, unchanged = packstore.for_profile(prof), [], []
    with store.lock():
        pid = pid or _open_proposal_id(store)
        if not pid:
            raise OnboardError(409, "no open proposal: run improve first")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", pid):
            raise OnboardError(400, f"proposal id {pid!r} must match ^[a-z0-9][a-z0-9_-]{{0,39}}$")
        record, proposal_before = _read_proposal(store, pid)
        proposal_key = f"proposals/{pid}/proposal.yaml"
        if record.get("state") == "rejected":
            raise OnboardError(409, f"proposal {pid} was rejected: run improve again")
        if record.get("heldout_fell"):
            raise OnboardError(409, f"proposal {pid} regressed on a held-out set: held-out score fell")
        if record.get("kept") is not True or not record.get("after_run_id"):
            raise OnboardError(409, f"proposal {pid} has not passed its candidate A/B check: run improve first")
        items = record.get("items") or []
        wanted = {x["id"] for x in items} if item == "all" else set(item if isinstance(item, list) else [item])
        if wanted - {x["id"] for x in items}:
            raise OnboardError(400, "unknown proposal item(s): " + ", ".join(sorted(wanted - {x["id"] for x in items})))
        missing_units = [x["id"] for x in items if x["id"] in wanted and not x.get("unit")]
        if missing_units:
            raise OnboardError(409, "review history is unavailable for proposal items without a unit: " +
                               ", ".join(missing_units))
        if certify_:
            drafts = _snapshot_drafts(prof, store, pid, record, strict=False)
            if drafts is not None and drafts.waiting:
                raise OnboardError(409, f"proposal {pid} holds drafts no one has approved: "
                                        f"{', '.join(drafts.waiting)}: approve them before certifying")
            cur_hash, pack_before = _current_pack(prof, store)
            already_all_certified = all(x.get("certified_as") for x in items)
            if not already_all_certified and cur_hash != record.get("base_hash"):
                raise OnboardError(409, "the pack changed since this proposal: release or discard those edits, then run the job again")
        for entry in items:
            if entry["id"] not in wanted:
                continue
            field = "certified_as" if certify_ else "accepted_as"
            if entry.get(field) and (certify_ or entry.get("certified_as") or
                    unit_history.review_audit(prof, entry.get("unit", ""), scope=f"proposal:{pid}").get(entry["id"], {}).get("accepted")):
                unchanged.append(entry["id"])
                continue
            if certify_ and not entry.get("accepted_as"):
                raise OnboardError(409, f"{entry['id']} has not been accepted")
            if certify_ and _accepted_by(prof, entry.get("unit", ""), entry, scope=f"proposal:{pid}") == who:
                raise OnboardError(403, f"{who} accepted {entry['id']} and may not certify their own acceptance")
            entry[field], entry["certified_on" if certify_ else "accepted_on"] = (
                acting,
                on,
            )
            entry["state"] = "certified" if entry.get("certified_as") else "accepted" if entry.get("accepted_as") else "drafted"
            changed.append(entry["id"])
        all_certified = bool(items) and all(x.get("certified_as") for x in items)
        all_accepted = bool(items) and all(x.get("accepted_as") for x in items)
        record["state"] = "certified" if all_certified else "accepted" if all_accepted else "drafted"
        if changed:
            review_units = sorted({x.get("unit") for x in items if x["id"] in changed and x.get("unit")})
            writes = _proposal_promotion(prof, store, pid, record, pack_before) if certify_ and all_certified else []
            paired = len(writes) > 1
            if paired:
                writes = []
            writes.append(_ProposalWrite(store, proposal_key, proposal_before, _proposal_bytes(record)))
            state = appstate.for_profile(prof, store)
            checkpoint = state.capture_units(review_units)
            attempted = []
            try:
                for unit in review_units:
                    reviewed = [x["id"] for x in items if x["id"] in changed and x.get("unit") == unit]
                    unit_history.record(prof, "certify" if certify_ else "accept", who,
                                        {"items": reviewed, "as": acting, "on": on, "scope": f"proposal:{pid}"},
                                        [unit], locked=True)
                for change in writes:
                    if change.before != change.after:
                        receipt = packstore.WriteReceipt() if paired else None
                        attempted.append((change, receipt))
                        if receipt is None:
                            change.store.write(change.name, change.after)
                        else:
                            change.store.write(change.name, change.after, receipt=receipt)
            except Exception as failure:
                blocked_by = _restore_proposal_writes(attempted, failure)
                history_restored = not paired or blocked_by != proposal_key
                if history_restored:
                    try:
                        state.restore_units(checkpoint)
                    except Exception as restore_error:
                        history_restored = False
                        failure.add_note(f"could not restore proposal review history: {restore_error}")
                else:
                    failure.add_note("kept the review history because the proposal write could not be restored")
                if paired and (blocked_by is not None or not history_restored):
                    logging.getLogger(__name__).warning("proposal %s requires certification recovery", pid, exc_info=True)
                    status = 409 if isinstance(failure, StoreConflict) else 503
                    raise OnboardError(status, "Certification requires recovery. Check the installed pack, shape set, and "
                                               "proposal review before retrying.") from failure
                raise

    return {"proposal": pid, "changed": changed, "unchanged": unchanged,
            "said": ("certified" if certify_ else "accepted") if changed else "nothing changed",
            "items": _reviewed_items(prof, items, scope=f"proposal:{pid}")}


PROPOSAL_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,39}")


def _delete_proposal_files(prof, store, pid: str) -> list[str]:
    """Remove proposals/<pid>/ (its candidate pack, the sets it declares and its record) from the pack store and from
    the local clients folder, and the proposals folder once it is empty. The record goes last, so a removal cut short
    always leaves the record a retry needs. The names it removed."""
    record = f"proposals/{pid}/proposal.yaml"
    removed = sorted(store.list(f"proposals/{pid}"))
    for name in [name for name in removed if name != record] + [name for name in removed if name == record]:
        store.delete(name)
    folder = prof.clients / prof.client / "proposals"
    shutil.rmtree(folder / pid, ignore_errors=True)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    return removed


def _rejected_bytes(record: dict) -> bytes:
    return yaml.safe_dump(record, sort_keys=False, allow_unicode=True).encode()


def _record_rejected(prof, store, record: dict, pid: str) -> None:
    """Name a rejected record's candidate hash in proposals/_rejected/, from the rejection the record saved, so that
    hash fails V05 and is never signed off or released while no proposal is open for it. The served hash is never
    named, and naming one already named changes nothing."""
    model_hash = record.get("candidate_hash")
    if (record.get("state") != "rejected" or not isinstance(model_hash, str)
            or not re.fullmatch(r"[a-f0-9]{64}", model_hash) or model_hash == prof.model_hash()):
        return
    key = rejection_key(model_hash)
    if store.exists(key):
        return
    entry = {"proposal": pid, "as": record.get("rejected_as"), "on": record.get("rejected_on"), "why": record.get("rejected_why")}
    store.write(key, yaml.safe_dump({k: v for k, v in entry.items() if v}, sort_keys=True, allow_unicode=True).encode())


def remove_proposal(prof, pid: str, why: str | None = None) -> bool:
    """A job's removal of its own replaceable proposal, never kept work awaiting review nor an unreadable record. With
    why (a run that built a candidate and kept none), an unreviewed record is first marked rejected and not kept, so a
    removal cut short is never pending. A rejected record, this run's or one an interrupted rejection left, has its
    candidate named in proposals/_rejected/ before anything is removed. Whether it removed the proposal."""
    store = packstore.for_profile(prof)
    name = f"proposals/{pid}/proposal.yaml"
    if store.exists(name):
        try:
            record = read_proposal_record(store, name)
        except ValueError:
            return False
        if proposal_pending(record, prof.model_hash()):
            return False
        if why and record.get("state") not in ("rejected", "certified"):
            record = {**record, "state": "rejected", "kept": False, "rejected_as": "improve job",
                      "rejected_on": dt.datetime.now(dt.timezone.utc).date().isoformat(), "rejected_why": why}
            store.write(name, _rejected_bytes(record))
        _record_rejected(prof, store, record, pid)
    _delete_proposal_files(prof, store, pid)
    return True


def reject(prof, proposal: str | None = None, as_: str = "", on: str | None = None, why: str | None = None) -> dict:
    """Reject an improvement proposal whole, as the business team or a steward: record the rejection in each item's
    unit history, mark the record rejected and not kept, name its candidate hash in proposals/_rejected/ so it is never
    signed off or released, then remove its folder, candidate pack, declared sets and record locally and in the pack store. A
    certified proposal is refused: its pack is promoted, or is promoted at the next onboard, so undoing it is a rollback.
    A rejection cut short after its record is marked completes when run again; one cut short before keeps nothing."""
    if not permissions(prof, as_)["accept"]:
        raise OnboardError(403, f"{as_} is not a business-team principal or a steward")
    acting = _acting_role(prof, as_, "accept")
    on = on or dt.datetime.now(dt.timezone.utc).date().isoformat()
    store = packstore.for_profile(prof)
    with store.lock():
        pid = proposal or _open_proposal_id(store)
        if not pid:
            raise OnboardError(409, "no open proposal: run improve first")
        if not PROPOSAL_ID.fullmatch(pid):
            raise OnboardError(400, f"proposal id {pid!r} must match ^[a-z0-9][a-z0-9_-]{{0,39}}$")
        record, before = _read_proposal(store, pid)
        scope = f"proposal:{pid}"
        if record.get("state") == "certified":
            raise OnboardError(409, f"proposal {pid} is certified: its pack is promoted, or is promoted at the next "
                                    "onboard, so roll the pack back instead; it cannot be rejected")
        if record.get("state") != "rejected":
            if record.get("kept") is not True:
                raise OnboardError(409, f"proposal {pid} is not awaiting review: the next improve run replaces it")
            _mark_rejected(prof, store, pid, record, before, as_, acting, on, why)
        try:
            _record_rejected(prof, store, record, pid)
            removed = _delete_proposal_files(prof, store, pid)
        except Exception as failure:
            logging.getLogger(__name__).warning("proposal %s was rejected but not fully removed", pid, exc_info=True)
            raise OnboardError(503, f"proposal {pid} is rejected but its files were not all removed: run reject again") from failure
    return {"proposal": pid, "said": f"rejected proposal {pid}", "removed": removed,
            "items": _reviewed_items(prof, record.get("items") or [], scope=scope)}


def _mark_rejected(prof, store, pid: str, record: dict, before: bytes, who: str, acting: str, on: str,
                   why: str | None) -> None:
    """Record the rejection in each unit's history, then mark the record rejected and not kept. A failed mark is
    compensated as certification is: the record is restored when its write can be undone, and the history with it; a
    record that stays rejected keeps its history, so a retry never removes a proposal whose rejection went unrecorded."""
    items = record.get("items") or []
    units = sorted({x["unit"] for x in items if x.get("unit")})
    state = appstate.for_profile(prof, store)
    checkpoint = state.capture_units(units)
    record.update(state="rejected", kept=False, rejected_as=acting, rejected_on=on, **({"rejected_why": why} if why else {}))
    change = _ProposalWrite(store, f"proposals/{pid}/proposal.yaml", before, _proposal_bytes(record))
    attempted = []
    try:
        for unit in units:
            detail = {"items": [x["id"] for x in items if x.get("unit") == unit], "as": acting, "on": on,
                      "scope": f"proposal:{pid}", **({"why": why} if why else {})}
            unit_history.record(prof, "reject", who, detail, [unit], locked=True)
        receipt = packstore.WriteReceipt()
        attempted.append((change, receipt))
        store.write(change.name, change.after, receipt=receipt)
    except Exception as failure:
        if _restore_proposal_writes(attempted, failure):
            failure.add_note("kept the rejection history because the proposal record could not be restored")
            logging.getLogger(__name__).warning("proposal %s requires rejection recovery", pid, exc_info=True)
            raise OnboardError(503, f"proposal {pid} may be marked rejected: run reject again") from failure
        state.restore_units(checkpoint)
        raise


@dataclass(frozen=True)
class _Drafts:
    """A shape proposal's snapshot as approval reads it: its candidate pack and new test set, by store key and bytes,
    the shape it proposes, the ids of its test items and worked examples still waiting for a person's approval, and
    each of those as a reviewer reads it: a test's question and reference SQL, an example's question and plan."""
    shape: dict
    pack_key: str
    pack: bytes
    set_key: str
    set_bytes: bytes
    tests: tuple[str, ...]
    examples: tuple[str, ...]
    shown: tuple[dict, ...] = ()

    @property
    def waiting(self) -> tuple[str, ...]:
        return (*self.tests, *self.examples)


def _snapshot_drafts(prof, store, pid: str, record: dict, *, strict: bool = True) -> _Drafts | None:
    """The drafts of a shape proposal's snapshot: each test item of its new set with a reference SQL and neither
    approval field, and each worked example of its shape with neither approved_by nor approved_on while the shape is at
    specify. None for a proposal without a proposed shape, whose review installs no set, and, unless strict, for a
    snapshot that cannot be read, which the promotion's own checks then refuse with their reason."""
    shapes = [item for item in record.get("items") or [] if isinstance(item, dict) and item.get("section") == "shapes"]
    if not shapes:
        return None
    shape = shapes[0]
    try:
        sid, stem, cited = shape["shape"]["id"], shape["set"]["stem"], set(shape["set"]["items"])
        set_key = f"{record['inputs']['set_root']}/{stem}.json"
    except (KeyError, TypeError) as exc:
        if not strict:
            return None
        raise OnboardError(409, f"proposal {pid} does not record its proposed shape and test set") from exc
    pack_key = f"proposals/{pid}/{prof.client}/pack.yaml"
    try:
        pack_bytes, set_bytes = _proposal_source(store, pack_key), _proposal_source(store, set_key)
    except OnboardError:
        if not strict:
            return None
        raise
    try:
        data = yaml.safe_load(pack_bytes)
        document = json.loads(set_bytes.decode("utf-8"))
        tests = tuple(item["id"] for item in document["items"]
                      if isinstance(item, dict) and item.get("id") in cited and test_approvals.unapproved(item))
    except (yaml.YAMLError, UnicodeDecodeError, json.JSONDecodeError, KeyError, TypeError) as exc:
        if not strict:
            return None
        raise OnboardError(409, f"proposal {pid} has an unreadable candidate pack or test set") from exc
    if not isinstance(data, dict):
        if not strict:
            return None
        raise OnboardError(409, f"proposal {pid} has an unreadable candidate pack")
    examples = tuple(row.id for row in example_approvals.example_holds(data, example_approvals.stages(data))
                     if row.draft and row.shape == sid)
    by_id = {item.get("id"): item for item in document["items"] if isinstance(item, dict)}
    rows = {row.get("id"): row for row in data.get("examples") or [] if isinstance(row, dict)}
    shown = (*({"id": name, "kind": "test", "question": by_id[name].get("question"),
                "reference_sql": eval_sets.reference_sql(by_id[name])} for name in tests),
             *({"id": name, "kind": "worked example", "question": rows.get(name, {}).get("question"),
                "plan": rows.get(name, {}).get("plan")} for name in examples))
    return _Drafts(shape, pack_key, pack_bytes, set_key, set_bytes, tests, examples, shown)


def _approved_pack(text: str, examples: Iterable[str], who: str, on: str) -> str:
    """The candidate pack's text with approved_by and approved_on added to each named worked example, every other byte
    kept. Refused where an example is not one line of its own, as the improvement job writes it, or where the result
    reads as anything but the same pack with those two fields added."""
    data = yaml.safe_load(text)
    expected = copy.deepcopy(data)
    for eid in examples:
        line = re.compile(rf"^(\s*- \{{id: {re.escape(eid)}, )", re.M)
        if len(line.findall(text)) != 1:
            raise OnboardError(409, f"worked example {eid} is not one line of the candidate pack: approve it in the pack")
        text = line.sub(lambda m: f"{m.group(1)}approved_by: {json.dumps(who)}, approved_on: {json.dumps(on)}, ", text, 1)
        for row in expected.get("examples") or []:
            if isinstance(row, dict) and row.get("id") == eid:
                row.update(approved_by=who, approved_on=on)
    if yaml.safe_load(text) != expected:
        raise OnboardError(409, "the approved candidate pack does not read as the pack with its approvals added")
    return text


TEST_APPROVAL = ("reference_sql_approved_by", "reference_sql_approved_on")
EXAMPLE_APPROVAL = ("approved_by", "approved_on")


def _set_text(document: dict) -> bytes:
    """A set document as the improvement job writes its file."""
    return (json.dumps(document, indent=2, ensure_ascii=False) + "\n").encode()


def _stamped_set(document: dict, stamps: dict[str, tuple[str, str]]) -> bytes:
    """The test set with reference_sql_approved_by and reference_sql_approved_on, (person, date), on each item stamps
    names."""
    items = [{**item, **dict(zip(TEST_APPROVAL, stamps[item.get("id")]))} if item.get("id") in stamps else item
             for item in document["items"]]
    return _set_text({**document, "items": items})


def _stamped_examples(entries: Iterable[dict], stamps: dict[str, tuple[str, str]]) -> list[dict]:
    return [{**row, **dict(zip(EXAMPLE_APPROVAL, stamps[row.get("id")]))} if row.get("id") in stamps else row
            for row in entries]


def _compiled_hash(prof, store, pid: str, pack: bytes) -> str:
    """The model hash of the proposal's candidate pack with these pack.yaml bytes: the candidate folder from the store,
    its pack.yaml replaced, compiled into the profile's artifacts as the onboarding job will compile the installed pack."""
    prefix = f"proposals/{pid}/{prof.client}/"
    with TemporaryDirectory() as root:
        folder = Path(root) / prof.client
        for name in store.list(prefix.rstrip("/")):
            target = folder / name[len(prefix):]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(store.read(name))
        (folder / "pack.yaml").write_bytes(pack)
        try:
            model_hash = compiler.compile_pack(Path(root), prof.client, prof.artifacts)
        except compiler.Refused as exc:
            raise OnboardError(409, "the candidate pack does not compile: " + "; ".join(exc.lines[-3:])) from None
    if not isinstance(model_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", model_hash):
        raise OnboardError(409, f"the candidate pack compiled to {model_hash!r}, which is not a model hash")
    return model_hash


def _own_approvals(prof, store, unit: str | None, pid: str, run: str | None) -> dict[str, tuple[str, str]]:
    """Each draft an approval of this proposal recorded in the unit's history, with its person and date: the stamps an
    approval cut short may have written before its record. Only approvals of this proposal's own run count, named by
    its candidate check's run id, so an earlier proposal under the same id never vouches for this one's stamps; a
    rejection in the scope clears those before it."""
    found: dict[str, tuple[str, str]] = {}
    if not run:
        return found
    for entry in appstate.for_profile(prof, store).history(unit) if unit else []:
        detail = entry.get("detail") or {}
        if detail.get("scope") != f"proposal:{pid}":
            continue
        if entry.get("step") == "reject":
            found.clear()
        elif entry.get("step") == "approve" and detail.get("run") == run:
            found.update({name: (entry.get("by"), detail.get("on")) for name in detail.get("items", [])})
    return found


@dataclass(frozen=True)
class _Snapshot:
    """A shape proposal's snapshot as the record holds it: its test set's document and its candidate pack's text as
    recorded, and the stamps of an approval cut short after it wrote them and before it wrote the record."""
    document: dict
    pack: bytes
    pending_tests: dict
    pending_examples: dict


def _recorded_snapshot(prof, store, pid: str, record: dict, drafts: _Drafts) -> _Snapshot:
    """The snapshot, refused (409, naming the difference) unless its test set and candidate pack are the ones the
    record holds: every test item and worked example as recorded, no approval the record does not hold except the
    stamps of this proposal's own approval cut short, the set's bytes as its recorded digest, and the pack compiling to
    the recorded candidate hash."""
    shape, fields_of = drafts.shape, {"test": TEST_APPROVAL, "worked example": EXAMPLE_APPROVAL}
    sid, stem = shape["shape"]["id"], shape["set"]["stem"]
    recorded = {"test": {row.get("id"): row for row in ((shape.get("set") or {}).get("document") or {}).get("items") or []
                         if isinstance(row, dict)},
                "worked example": {row.get("id"): row for row in shape.get("examples") or [] if isinstance(row, dict)}}
    own = _own_approvals(prof, store, shape.get("unit"), pid, record.get("after_run_id"))

    def as_recorded(row: dict, what: str) -> tuple[dict, tuple[str, str] | None]:
        ident, fields = row.get("id"), fields_of[what]
        held = recorded[what].get(ident)
        if held is None:
            raise OnboardError(409, f"proposal {pid}: {what} {ident} is not one the proposal recorded")
        given = {key: row[key] for key in fields if key in row and held.get(key) != row[key]}
        base = {key: value for key, value in row.items() if key not in given}
        stamp = None
        if given:
            stamp = own.get(ident)
            if set(given) != set(fields) or any(key in held for key in fields) or stamp != tuple(given[key] for key in fields):
                raise OnboardError(409, f"proposal {pid}: {what} {ident} carries an approval the proposal did not record")
        if base != held:
            raise OnboardError(409, f"proposal {pid}: {what} {ident} differs from the one the proposal recorded")
        return base, stamp

    try:
        document = json.loads(drafts.set_bytes.decode("utf-8"))
        rows = document["items"]
        data = yaml.safe_load(drafts.pack)
        examples = [row for row in data.get("examples") or [] if isinstance(row, dict) and row.get("shape") == sid]
    except (UnicodeDecodeError, json.JSONDecodeError, yaml.YAMLError, KeyError, TypeError, AttributeError) as exc:
        raise OnboardError(409, f"proposal {pid} has an unreadable candidate pack or test set") from exc
    if ({row.get("id") for row in rows if isinstance(row, dict)} != set(recorded["test"]) or len(rows) != len(recorded["test"])
            or {row.get("id") for row in examples} != set(recorded["worked example"])):
        raise OnboardError(409, f"proposal {pid}: its test set or worked examples are not the ones it recorded")
    items, pending_tests, pending_examples = [], {}, {}
    for row in rows:
        base, stamp = as_recorded(row, "test")
        items.append(base)
        if stamp:
            pending_tests[row["id"]] = stamp
    for row in examples:
        _, stamp = as_recorded(row, "worked example")
        if stamp:
            pending_examples[row["id"]] = stamp
    document = {**document, "items": items}
    if hashlib.sha256(_set_text(document)).hexdigest() != (record.get("inputs") or {}).get("sets", {}).get(stem):
        raise OnboardError(409, f"proposal {pid}: its test set {stem} differs from its recorded snapshot")
    text = drafts.pack.decode("utf-8")
    for ident, (who, on) in pending_examples.items():
        stamp = f"approved_by: {json.dumps(who)}, approved_on: {json.dumps(on)}, "
        line = re.compile(rf"^(\s*- \{{id: {re.escape(ident)}, ){re.escape(stamp)}", re.M)
        if len(line.findall(text)) != 1:
            raise OnboardError(409, f"proposal {pid}: worked example {ident} carries an approval the proposal did not record")
        text = line.sub(lambda m: m.group(1), text, 1)
    if _compiled_hash(prof, store, pid, text.encode()) != record.get("candidate_hash"):
        raise OnboardError(409, f"proposal {pid}: its candidate pack does not compile to the candidate it recorded")
    return _Snapshot(document, text.encode(), pending_tests, pending_examples)


def approve(prof, proposal: str | None = None, item: str | list[str] = "all", as_: str = "", on: str | None = None) -> dict:
    """Approve, as the business team or a steward, the drafted reference SQL of a shape proposal's test items and its
    drafted worked examples: item is all of them, or the ids named (a list, or ids separated by commas). Each test item
    gains reference_sql_approved_by and reference_sql_approved_on, each example approved_by and approved_on: the person
    and the date. The snapshot must first be the one the proposal recorded; then the set digest and the candidate hash
    are recorded again, so the candidate is checked again as approved, and the approval is recorded in the unit's
    history. An approval cut short after writing some files completes when run again. Nothing is approved without being
    named or asked for whole; a rejected or certified proposal, or one with no shape, is refused."""
    if not as_:
        raise OnboardError(400, "approve needs the approving person: PRINCIPAL=<business team or steward>")
    if not permissions(prof, as_)["accept"]:
        raise OnboardError(403, f"{as_} is not a business-team principal or a steward")
    acting = _acting_role(prof, as_, "accept")
    on = on or dt.datetime.now(dt.timezone.utc).date().isoformat()
    if not _is_date(on):
        raise OnboardError(400, f"on must be a date, YYYY-MM-DD, not {on!r}")
    store = packstore.for_profile(prof)
    with store.lock():
        pid = proposal or _open_proposal_id(store)
        if not pid:
            raise OnboardError(409, "no open proposal: run improve first")
        if not PROPOSAL_ID.fullmatch(pid):
            raise OnboardError(400, f"proposal id {pid!r} must match ^[a-z0-9][a-z0-9_-]{{0,39}}$")
        record, before = _read_proposal(store, pid)
        if record.get("state") == "rejected":
            raise OnboardError(409, f"proposal {pid} was rejected: run improve again")
        drafts = _snapshot_drafts(prof, store, pid, record)
        if drafts is None:
            raise OnboardError(409, f"proposal {pid} proposes no question shape, so it has no drafts to approve")
        if record.get("state") == "certified":
            raise OnboardError(409, f"proposal {pid} is certified: approval comes before certification")
        if record.get("heldout_fell"):
            raise OnboardError(409, f"proposal {pid} regressed on a held-out set: held-out score fell")
        if record.get("kept") is not True or not record.get("after_run_id"):
            raise OnboardError(409, f"proposal {pid} has not passed its candidate A/B check: run improve first")
        snapshot = _recorded_snapshot(prof, store, pid, record, drafts)
        pending = {**snapshot.pending_tests, **snapshot.pending_examples}
        if item == "all":
            wanted = list(drafts.waiting)
        else:
            named = item if isinstance(item, list) else str(item).split(",")
            asked = list(dict.fromkeys(name.strip() for name in named if name.strip()))
            unknown = [name for name in asked if name not in drafts.waiting and name not in pending]
            if unknown or not asked:
                raise OnboardError(400, "not a draft of the proposal: " + (", ".join(unknown) or "no item named") +
                                   (f"; its drafts: {', '.join(drafts.waiting)}" if drafts.waiting else "; it has none"))
            wanted = [name for name in asked if name in drafts.waiting]
        if not wanted and not pending:
            return {"proposal": pid, "approved": [], "said": "nothing changed", "waiting": []}
        tests = {**snapshot.pending_tests, **{name: (as_, on) for name in wanted if name in drafts.tests}}
        examples = {**snapshot.pending_examples, **{name: (as_, on) for name in wanted if name in drafts.examples}}
        try:
            text = snapshot.pack.decode("utf-8")
            for who, when in sorted(set(examples.values())):
                text = _approved_pack(text, [name for name, stamp in examples.items() if stamp == (who, when)], who, when)
        except (UnicodeDecodeError, yaml.YAMLError) as exc:
            raise OnboardError(409, f"proposal {pid} has an unreadable candidate pack") from exc
        pack, set_bytes = text.encode(), _stamped_set(snapshot.document, tests)
        model_hash = _compiled_hash(prof, store, pid, pack)
        stem = drafts.shape["set"]["stem"]
        updated = copy.deepcopy(record)
        updated["candidate_hash"] = model_hash
        updated["inputs"]["sets"][stem] = hashlib.sha256(set_bytes).hexdigest()
        for entry in updated["items"]:
            if entry.get("section") == "shapes":
                document = (entry.get("set") or {}).get("document") or {}
                document["items"] = json.loads(_stamped_set(document, tests))["items"]
                entry["examples"] = _stamped_examples(entry.get("examples") or [], examples)
        changes = [_ProposalWrite(store, drafts.set_key, drafts.set_bytes, set_bytes),
                   _ProposalWrite(store, drafts.pack_key, drafts.pack, pack),
                   _ProposalWrite(store, f"proposals/{pid}/proposal.yaml", before, _proposal_bytes(updated))]
        unit = drafts.shape.get("unit")
        state = appstate.for_profile(prof, store)
        checkpoint = state.capture_units([unit] if unit else [])
        attempted = []
        try:
            if unit and wanted:
                unit_history.record(prof, "approve", as_, {"items": wanted, "as": acting, "on": on, "scope": f"proposal:{pid}",
                                                           "run": record["after_run_id"]},
                                    [unit], locked=True)
            for change in changes:
                if change.before != change.after:
                    receipt = packstore.WriteReceipt()
                    attempted.append((change, receipt))
                    change.store.write(change.name, change.after, receipt=receipt)
        except Exception as failure:
            if _restore_proposal_writes(attempted, failure):
                failure.add_note("kept the approval history because the proposal could not be restored")
                logging.getLogger(__name__).warning("proposal %s requires approval recovery", pid, exc_info=True)
                raise OnboardError(503, f"proposal {pid} may be partly approved: run approve again to finish it") from failure
            state.restore_units(checkpoint)
            raise
    waiting = [name for name in drafts.waiting if name not in wanted]
    finished = [name for name in pending if name not in wanted]
    return {"proposal": pid, "approved": wanted, "waiting": waiting, "candidate_hash": model_hash,
            "said": f"approved {len(wanted)} draft(s) of proposal {pid}" + (f"; {len(waiting)} still waiting" if waiting else "")
                    + (f"; finished an earlier approval of {len(finished)}" if finished else "")}


def _is_date(value: str) -> bool:
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except (TypeError, ValueError):
        return False


def _transition(prof, unit: str, item: str | list[str], who: str, on: str | None, certify_: bool) -> dict:
    """Accept, or certify, items of a unit's draft. While an update is pending, review is of its draft; the live draft
    stays as released until the update lands."""
    _unit(unit)
    (_steward if certify_ else _business)(prof, who)
    acting = _acting_role(prof, who, "certify" if certify_ else "accept")
    on = on or dt.datetime.now(dt.timezone.utc).date().isoformat()
    store, changed, unchanged = packstore.for_profile(prof), [], []
    with appstate.for_profile(prof, store).lock():
        meta = _manifest(prof, store, unit)
        before = copy.deepcopy(meta)
        update = meta.get("update")
        if update and not update.get("drafted"):
            raise OnboardError(409, f"unit {unit} has an update (v{update['version']}) not drafted yet: run draft first")
        if meta["rows"]["origin"] == "none" and not update:
            raise OnboardError(409, NEEDS_ROWS.format(unit=unit))
        record = _read_record(store, unit, update=bool(update))
        draft_name = _state(store, unit, f"{UPDATE}/draft.yaml" if update else "draft.yaml")
        wanted = {x["id"] for x in record["items"]} if item == "all" else set(item if isinstance(item, list) else [item])
        if wanted - {x["id"] for x in record["items"]}:
            raise OnboardError(400, "unknown draft item(s): " + ", ".join(sorted(wanted - {x["id"] for x in record["items"]})))
        version = update["version"] if update else meta["version"]
        for entry in record["items"]:
            if entry["id"] not in wanted:
                continue
            field = "certified_as" if certify_ else "accepted_as"
            if entry.get(field) and (certify_ or entry.get("certified_as") or
                    unit_history.review_audit(prof, unit, version).get(entry["id"], {}).get("accepted")):
                unchanged.append(entry["id"])
                continue
            if certify_ and not entry.get("accepted_as"):
                raise OnboardError(409, f"{entry['id']} has not been accepted")
            if certify_ and _accepted_by(prof, unit, entry, version) == who:
                raise OnboardError(403, f"{who} accepted {entry['id']} and may not certify their own acceptance")
            entry[field], entry["certified_on" if certify_ else "accepted_on"] = (
                acting,
                on,
            )
            changed.append(entry["id"])
        if not update:
            _accepted_items(meta, record)
        if changed:
            graph = "certify" if certify_ else "accept"
            history = [_history_entry(who, graph, version, {"items": changed, "as": acting, "on": on})]
            committed = _commit_manifest(prof, store, unit, meta, record, who, history)
            _land(prof, store, unit, committed, before, {draft_name: _record_bytes(_without_people(record))}, who)
        else:
            _commit_manifest(prof, store, unit, meta, record, who)
    return {"unit": unit, "changed": changed, "unchanged": unchanged,
            "said": ("certified" if certify_ else "accepted") if changed else "nothing changed",
            "items": _reviewed_items(prof, record["items"], unit, version)}


def accept(prof, unit: str | None = None, item="all", as_: str = "", on: str | None = None, proposal: str | None = None) -> dict:
    if proposal is not None or (isinstance(unit, str) and unit.startswith("proposal:")) or unit in (None, ""):
        pid = proposal or (unit.removeprefix("proposal:") if isinstance(unit, str) and unit.startswith("proposal:") else None)
        return _transition_proposal(prof, pid, item, as_, on, False)
    return _transition(prof, unit, item, as_, on, False)


def certify(prof, unit: str | None = None, item="all", as_: str = "", on: str | None = None, proposal: str | None = None) -> dict:
    if proposal is not None or (isinstance(unit, str) and unit.startswith("proposal:")) or unit in (None, ""):
        pid = proposal or (unit.removeprefix("proposal:") if isinstance(unit, str) and unit.startswith("proposal:") else None)
        return _transition_proposal(prof, pid, item, as_, on, True)
    return _transition(prof, unit, item, as_, on, True)
