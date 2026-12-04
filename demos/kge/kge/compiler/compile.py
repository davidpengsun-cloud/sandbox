"""Compile a client's pack into a graph artifact.

    python3 -m kge.compiler.compile [--profile <id>] [--meta-model meta-model.yaml] [--check]
    python3 -m kge.compiler.compile --client <client> --clients clients --out build/artifacts
    make compile
    make check                       # --check, after the lock's check: writes nothing

Reads the platform's meta-model (meta-model.yaml), the client's pack
(<clients>/<client>/pack.yaml and the files its manifest includes) and its lock
(pack.lock beside it), and nothing else: no landing, no warehouse, no graph.
It checks the pack first (kge/compiler/checks.py) and lists every finding on
stderr as "<rule> <path>: <message>"; on any finding it exits 2 and writes
nothing. Otherwise it writes the artifact (kge/compiler/emit.py) to
<out>/<client>/<model_hash>/ and prints that path, its one line on stdout.

With --check it checks the pack and builds the artifact in memory, and writes
nothing: it prints the path the artifact has, or would have, and says on
stderr whether it is compiled yet. make check runs it after the lock's check,
and make load and make release read the pack's model hash from it.

The same pack, lock and compiler give the same hash and the same bytes, so a
second compile finds the artifact there and writes nothing; a folder already
under the hash that holds other bytes stops the compile (exit 2). The checks it
cannot make are printed as not checked here, and so is how many of the foreign
keys the lock harvested no declared join covers: candidates for one, which
graph-model.yaml lists (join_candidates). Where the pack or the platform's
preload declares a question shape, a full compile also says into how many
coupled groups the shapes fall, which graph-model.yaml lists (shape_groups).

The client, the folder holding its pack and where artifacts go are the
profile's (kge/pipeline/profile.py: --profile, else PROFILE, else the registry's
default; deploy/profiles.yaml in the demo): its client, its clients and its
artifacts. --client, --clients and --out name them instead, each one given
replacing the profile's. The path it prints is relative to the current folder
where it is under it.

The compiler's own version, VERSION, is what a pack's manifest.platform.compiler
range is held to: 0.2 filled meta-model 1.1's types, 0.3 1.2's, and 0.4 fills
1.3's, the platform's preloaded standards and the pack's mappings to them.

Names no client: the client is the deployment's.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import yaml

from kge.pipeline.settings import ROOT
from kge.compiler import approvals, checks, emit
from kge.compiler import pack as packs
from kge.compiler.pack import Finding
from kge.landing.zone import CLIENT_ID, CLIENT_ID_RULE
from kge.pipeline.profile import ProfileError, resolve, shown

DEMO = ROOT
VERSION = "0.4.0"

class Refused(Exception):
    """The pack, its client id or the meta-model refused: the lines compile prints for it on stderr."""

    def __init__(self, lines: list[str]):
        super().__init__("; ".join(lines))
        self.lines = lines


def _finding_lines(found: list[Finding], checked: bool = True) -> list[str]:
    return [*map(str, found), *([f"compile: {checks.NOT_CHECKED}"] if checked else []),
            f"compile: {len(found)} finding{'' if len(found) == 1 else 's'}; nothing was written."]


def report(found: list[Finding], checked: bool = True) -> int:
    for line in _finding_lines(found, checked):
        print(line, file=sys.stderr)
    return 2


def artifact_of(clients: Path, client: str, meta_model: Path = DEMO / "meta-model.yaml", prof=None, *,
                write_lock: bool = True):
    """(pack, meta-model, artifact, warnings) for a client's pack: checked, its catalogue derived, built in memory, with
    the warnings compile prints. With write_lock, a pack declaring runtimes has their pins written to its lock, as a
    compile does. Refused names why nothing can be built."""
    if not CLIENT_ID.fullmatch(client):
        raise Refused(_finding_lines([Finding("S00", "--client", f"--client {client!r} is refused: {CLIENT_ID_RULE}; it "
                                              "names the client's folder")], checked=False))
    try:
        meta = packs.meta_model(Path(meta_model))
        if not isinstance(meta, dict) or not all(isinstance(meta.get(k), dict) for k in ("node_types", "edge_types")):
            raise ValueError("it has no node_types and edge_types")
        if checks.semver(meta.get("version")) is None:
            raise ValueError(f"its version, {meta.get('version')!r}, is not semver")
    except (OSError, yaml.YAMLError, ValueError) as exc:
        raise Refused([f"compile: the meta-model, {meta_model}, cannot be read "
                       f"({exc if isinstance(exc, ValueError) else type(exc).__name__}). Nothing was written."]) from None
    pack = packs.read(Path(clients), client)
    found = checks.check(pack, meta, VERSION, emit.FILLS)
    if found:
        raise Refused(_finding_lines(found))
    from kge.compiler import catalogue as discovery_catalogue
    catalogue, found = discovery_catalogue.read(pack)
    if found:
        raise Refused(_finding_lines(found))
    warnings = discovery_catalogue.warnings(pack) + approvals.example_lines(pack)
    if os.environ.get("CATALOGUE_TARGET") == "graph" and catalogue and prof is not None:
        from kge.compiler.catalogue_publish import frozen_descriptive
        catalogue = frozen_descriptive(catalogue, prof)
    catalogue = discovery_catalogue.derive(catalogue, pack)
    if pack.data.get("runtimes"):
        pack.lock = {**pack.lock, "runtimes": checks.pin_runtimes(pack.data, pack.lock)}
        pack.lock_bytes = (packs.canonical(pack.lock) + "\n").encode()
        if write_lock:
            from kge.compiler.lock import write as write_lock_file
            write_lock_file(pack.folder / packs.LOCK, packs.canonical(pack.lock) + "\n")
    return pack, meta, emit.build(pack, meta, VERSION, catalogue), warnings


def compile_pack(clients: Path, client: str, out: Path) -> str:
    """Compile a client's pack into <out>/<client>/<model hash>/, as compile does, printing nothing: its model hash.
    Refused names why it cannot be compiled."""
    _, _, artifact, _ = artifact_of(clients, client)
    try:
        emit.write(artifact, Path(out), client)
    except emit.Clash as exc:
        raise Refused([f"compile: {exc}"]) from None
    return artifact.model_hash


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", help="whose pack, from where, to where: the profile's client, clients and artifacts (default: "
                                      "PROFILE, else the registry's default)")
    ap.add_argument("--client", help="whose pack to compile, instead of the profile's client")
    ap.add_argument("--clients", help="the folder holding each client's pack, instead of the profile's")
    ap.add_argument("--out", help="where artifacts go, a folder per client, instead of the profile's artifacts")
    ap.add_argument("--meta-model", default=str(DEMO / "meta-model.yaml"), help="the platform's meta-model (default meta-model.yaml)")
    ap.add_argument("--check", action="store_true", help="check the pack and print the artifact's path, writing nothing")
    args = ap.parse_args(argv)
    prof = None
    if None in (args.client, args.clients, args.out):
        try:
            prof = resolve(args.profile)
        except ProfileError as exc:
            print(f"compile: {exc}. Nothing was written.", file=sys.stderr)
            return 2
        args.client = prof.client if args.client is None else args.client
        args.clients = prof.clients if args.clients is None else args.clients
        args.out = prof.artifacts if args.out is None else args.out
    try:
        pack, meta, artifact, warnings = artifact_of(Path(args.clients), args.client, Path(args.meta_model), prof,
                                                     write_lock=not args.check)
    except Refused as exc:
        for line in exc.lines:
            print(line, file=sys.stderr)
        return 2
    for line in warnings:
        print(f"compile: warning: {line}", file=sys.stderr)
    if args.check:
        folder = Path(args.out) / args.client / artifact.model_hash
        man = artifact.manifest
        print(f"compile: {checks.NOT_CHECKED}", file=sys.stderr)
        print(f"compile: {man['pack']['id']} {man['pack']['version']} for {args.client}, against meta-model {meta['version']}: no "
              f"findings; its model hash is {artifact.model_hash}, "
              f"{'compiled' if (folder / emit.MANIFEST).is_file() else 'not compiled yet (make compile writes it)'}. Nothing was "
              "written.", file=sys.stderr)
        print(f"{shown(folder)}/")
        return 0
    try:
        folder, written = emit.write(artifact, Path(args.out), args.client)
    except emit.Clash as exc:
        print(f"compile: {exc}", file=sys.stderr)
        return 2
    man = artifact.manifest
    print(f"compile: {checks.NOT_CHECKED}", file=sys.stderr)
    keys = sum(len(t["foreign_keys"]) for held in pack.lock["sources"].values() for t in held["tables"])
    print(f"compile: {len(checks.candidates(pack))} of {keys} harvested foreign keys no declared join covers: join candidates, "
          "listed in graph-model.yaml (join_candidates)", file=sys.stderr)
    groups = checks.coupled(pack)
    if groups:
        print(f"compile: {len(groups)} coupled shape groups over {sum(len(g) for g in groups)} shapes, listed in graph-model.yaml "
              "(shape_groups)", file=sys.stderr)
    print(f"compile: {man['pack']['id']} {man['pack']['version']} for {args.client}, against meta-model {meta['version']}: "
          f"{len(artifact.tree())} files, {sum(man['counts']['nodes'].values())} node rows and "
          f"{sum(man['counts']['edges'].values())} edge rows; {'written' if written else 'already compiled, unchanged'}", file=sys.stderr)
    print(f"{shown(folder)}/")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
