"""The question-set inputs of one improvement candidate, owned by its proposal."""
from __future__ import annotations

import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory

from kge.compiler import inputs
from kge.eval import harness, sets
from kge.improve import CannotImprove
from kge.improve.edits import set_text


def set_root(proposal_dir: Path, client: str) -> Path:
    """The set root beside the candidate pack, even when its client ID is sets."""
    return proposal_dir / ("_sets" if client == "sets" else "sets")


def _sources(candidate: sets.Candidate, estate: Path) -> tuple[inputs.Declared | None, str | None, dict[str, Path]]:
    """Resolve required sets and the present implicit unit sets without reading question content."""
    pack = candidate.pack
    try:
        stems = sets.declared_files(pack)
        declared = inputs.read_declared(pack)
        legacy_sets = sets.declared(candidate.pack_file, candidate=candidate) if declared is None else None
    except ValueError as exc:
        raise CannotImprove(f"invalid candidate inputs: {exc}") from exc
    if declared is None:
        fixture = "fixture" if (pack / "fixture/schema.yaml").is_file() else None
        root = pack / fixture if fixture else estate
        base_sets = harness.base_sets(legacy_sets)
        sources = {stem: root / f"{stem}.json" for stem in base_sets
                   if stem != sets.HELD_OUT or (root / f"{stem}.json").is_file()}
        sources.update({stem: estate / f"{stem}.json" for stem in harness.further(estate)})
        return None, fixture, sources

    fixture = declared.fixture
    root = pack / fixture if fixture else estate
    sources = {stem: root / f"{stem}.json" for stem in declared.sets}
    for stem in stems:
        path = estate / f"{stem}.json"
        if stem not in sources and path.is_file():
            sources[stem] = path
    return declared, fixture, sources


def _read_set(source: Path, estate: Path) -> bytes:
    try:
        data = source.read_bytes()
    except FileNotFoundError as exc:
        raise CannotImprove(f"candidate set {source.name} is missing from {source.parent}") from exc
    previous = estate / source.name
    if source != previous and previous.is_file() and previous.read_bytes() != data:
        raise CannotImprove(f"{source.name} differs between the fixture and the estate: rebuild the estate before improve")
    return data


def take(prof, proposal_dir: Path, new_set: tuple[str, dict] | None) -> dict:
    """Finish a complete, byte-for-byte snapshot before exposing its set root or proposal metadata."""
    pack = proposal_dir / prof.client
    if not (pack / "pack.yaml").is_file():
        raise CannotImprove(f"candidate pack is missing from {pack}")
    estate = prof.estate()
    target = set_root(proposal_dir, prof.client)
    declared, fixture, sources = _sources(sets.Candidate(pack, target), estate)
    if new_set is not None and (declared is None or new_set[0] not in declared.sets):
        raise CannotImprove(f"{new_set[0]} is not declared by the candidate pack")
    digests = {}
    with TemporaryDirectory(prefix=".sets-", dir=proposal_dir) as tmp:
        staged = Path(tmp) / target.name
        staged.mkdir()
        for stem, source in sources.items():
            data = set_text(new_set[1]).encode() if new_set is not None and stem == new_set[0] else _read_set(source, estate)
            (staged / source.name).write_bytes(data)
            digests[stem] = hashlib.sha256(data).hexdigest()
        if target.exists():
            same_names = sorted(target.iterdir()) == [target / path.name for path in sorted(staged.iterdir())]
            if not same_names or any((target / path.name).read_bytes() != path.read_bytes() for path in staged.iterdir()):
                raise CannotImprove(f"candidate set snapshot already exists with different inputs at {target}")
        else:
            staged.rename(target)

    client_dir = prof.clients / prof.client
    return {"pack": pack.relative_to(client_dir).as_posix(), "set_root": target.relative_to(client_dir).as_posix(),
            "fixture": fixture, "sets": digests, **({"declared_sets": list(declared.sets)} if declared is not None else {})}


def review_item(shape: dict, snapshot: dict) -> dict:
    """The new set's review item and eventual destination, separate from the template edit scored by A/B."""
    tests = shape["set"]
    stem = tests["stem"]
    name = f"{stem}.json"
    fixture = snapshot["fixture"]
    target = {"root": "fixture", "path": f"{fixture}/{name}"} if fixture else {"root": "estate", "path": name}
    return {"id": f"set:{stem}", "kind": "set", "title": f"Question set {stem}", "unit": shape["unit"],
            "shape": shape["shape"]["id"], "set": stem, "name": tests["name"], "version": tests["version"],
            "items": list(tests["items"]), "file": f"{snapshot['set_root']}/{name}", "promote_to": target,
            "proposer": shape["proposer"], "state": "drafted"}
