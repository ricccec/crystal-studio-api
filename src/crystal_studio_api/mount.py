"""Which hack is this tree. **The mount point.**

This is the one module allowed to know that hacks exist at all — and it knows
them only as a registry of names it asks in turn, never by branching on one.
What a hack must *answer* once mounted is the rest of this package, which knows
no names; how a hack recognises its own tree is its adapter's `claims`, which
knows only its own. This module owns the space between: discover the registered
adapters, ask each whether it claims this tree, and hand back the answers.

Recognition is inverted on purpose. A mount that recognised trees itself would
hold knowledge of every layout that no third-party adapter could join or
correct. Each hack answers for itself instead:
`claims(root)` returns the built adapter, nothing, or a :class:`NearMiss` with a
reason, and this module only counts the claims and collects the reasons.

Three functions, by how much of the registry they ask and whether they raise:

- :func:`find_claims` asks every adapter and returns every claim and every
  near-miss. It raises nothing: an adapter that cannot be loaded or whose
  `claims` raises is reported as a near-miss.
- :func:`ask_adapter` asks only the adapter of one name, and likewise returns a
  :class:`NearMiss` instead of raising.
- :func:`mount` is for callers that have nobody to ask. It raises
  :class:`UnknownTree` when nothing claims the tree and :class:`AmbiguousTree`
  when several do, because two adapters may both honestly recognise one tree
  and the mount does not rank them: the caller chooses.

Registration is entry points (`[project.entry-points."crystal_studio.plugins"]`
in the adapter's `pyproject.toml`), and it is the same path for every adapter,
whoever ships it. `--hack-path` (`hack_path` here) loads one more from a file,
for an author iterating on a tree who would rather not reinstall between runs.
"""

from __future__ import annotations

import importlib.metadata
import importlib.util
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Callable, TypeAlias

from .hack import Hack

_GROUP = "crystal_studio.plugins"


class UnknownTree(RuntimeError):
    """No registered adapter claimed this tree. The message gathers what each
    one *looked for*, because "unknown" is not actionable and "no map file ends
    with _MapEvents, and no maps/second_map_headers.asm either" is."""


class AmbiguousTree(UnknownTree):
    """Several adapters claimed this tree and the mount does not rank them.
    `adapters` holds their registry names, sorted. It is an :class:`UnknownTree`
    so that a handler written before two claims were possible still catches it."""

    def __init__(self, root: Path, adapters: tuple[str, ...]) -> None:
        self.adapters: tuple[str, ...] = adapters
        names: str = ", ".join(adapters)
        super().__init__(
            f"{root} is claimed by more than one adapter ({names}); the mount "
            "does not rank adapters, so the user must choose which one to use.")


@dataclass(frozen=True)
class NearMiss:
    """A hack's "almost": it looked at this tree, did not claim it, and this is
    why. Owned by the hack that produced it — the reason is that hack's own words
    about its own layout — and collected here to report what
    each adapter looked for. `hack` names the speaker, so two
    near-misses read as two voices rather than one committee-authored sentence."""
    hack: str
    reason: str


_Claims: TypeAlias = Callable[[Path], Hack | NearMiss | None]
_LoadClaims: TypeAlias = Callable[[], _Claims]


@dataclass(frozen=True)
class Claims:
    """Every adapter's answer for one tree. `claimed` is keyed by the name the
    adapter is registered under, which is the name :func:`ask_adapter` takes and
    can differ from the mounted hack's own name; `missed` holds every near-miss,
    in registry order. An adapter that answered `None` is in neither."""
    claimed: dict[str, Hack]
    missed: list[NearMiss]


def find_claims(root: Path, hack_path: Path | None = None) -> Claims:
    """Ask every registered adapter whether it claims `root`.

    Every adapter is asked, not just the first to match, so a caller can see all
    the claimants and every reason a hack declined. Nothing here raises: the
    moment an adapter this repo did not write can run here it can also fail, and
    one broken adapter should degrade to a near-miss, not take discovery down
    with it."""
    claimed: dict[str, Hack] = {}
    missed: list[NearMiss] = []
    for name, load in _get_registered_hacks(hack_path):
        answer: Hack | NearMiss | None = _ask_one(root, name, load)
        if isinstance(answer, Hack):
            claimed[name] = answer
        elif isinstance(answer, NearMiss):
            missed.append(answer)
    return Claims(claimed, missed)


def ask_adapter(
        root: Path, name: str, hack_path: Path | None = None) -> Hack | NearMiss:
    """Ask only the adapter registered as `name`, and load only that one.

    Always answers with the hack or a reason: an adapter that declines keeps its
    own near-miss, one that fails or says nothing, or is not installed, gets one
    written here, because the caller named it and needs to be told why it did
    not mount."""
    registry: dict[str, _LoadClaims] = dict(_get_registered_hacks(hack_path))
    load: _LoadClaims | None = registry.get(name)
    if load is None:
        return NearMiss(name, "no adapter by that name is installed")
    answer: Hack | NearMiss | None = _ask_one(root, name, load)
    if answer is None:
        return NearMiss(name, "declined without giving a reason")
    return answer


def mount(root: Path, hack_path: Path | None = None) -> Hack:
    """The one adapter that claims this tree; :class:`UnknownTree` when none
    does, :class:`AmbiguousTree` when several do.

    Loud on purpose, and measured: before this gate existed, five of the eight
    prism parsers failed *silently* on a pokecrystal checkout (`None`, `[]`,
    `{}`), so the studio opened on one and reported an empty repo with a
    straight face. An error that names the tree beats a session that swears the
    repo has no maps in it."""
    claims: Claims = find_claims(root, hack_path)
    if len(claims.claimed) == 1:
        (only,) = claims.claimed.values()
        return only
    if claims.claimed:
        raise AmbiguousTree(root, tuple(sorted(claims.claimed)))
    raise UnknownTree(_explain_no_claim(root, claims.missed))


def _ask_one(root: Path, name: str, load: _LoadClaims) -> Hack | NearMiss | None:
    """One adapter's answer; a failure to load or to answer is a near-miss."""
    try:
        answer: Hack | NearMiss | None = load()(root)
    except Exception as exc:  # a third-party adapter is now in the loop
        return NearMiss(name, f"could not answer: {type(exc).__name__}: {exc}")
    if isinstance(answer, (Hack, NearMiss)):
        return answer
    return None


def _explain_no_claim(root: Path, missed: list[NearMiss]) -> str:
    """The message when nothing claimed: every near-miss, by hack, sorted for a
    stable read. Empty means no adapter is registered at all, which is not the
    tree's fault and says so — and is not necessarily anybody's fault, because an
    adapter is a separate distribution that may simply not be installed yet.
    Both readings of an empty registry are offered rather than one asserted."""
    if not missed:
        return (f"no adapter is registered under the {_GROUP!r} entry-point "
                f"group, so nothing could even look at {root}. An adapter is what "
                "teaches these tools one hack's layout, and it registers itself "
                "when installed — so either none is installed yet, or one is on "
                "disk and was never installed, which registers nothing.")
    reasons = "; ".join(f"{m.hack} {m.reason}"
                        for m in sorted(missed, key=lambda m: m.hack))
    return f"{root} is a tree no adapter claims: {reasons}."


def _get_registered_hacks(
        hack_path: Path | None) -> list[tuple[str, _LoadClaims]]:
    """Each registered adapter as `(name, load)`, sorted by name for stable
    messages. `load()` imports the adapter and returns its `claims` — deferred,
    so enumerating the registry imports no reader, writer or linter, only the
    predicate that gets asked. A `--hack-path` override replaces the entry point
    of the same name, which is how an author iterates on `prism` without
    reinstalling over the installed one."""
    reg: dict[str, _LoadClaims] = {}
    for ep in importlib.metadata.entry_points(group=_GROUP):
        reg[ep.name] = partial(_load_claims, ep)
    if hack_path is not None:
        name, load = _load_hack_from_path(Path(hack_path))
        reg[name] = load
    return sorted(reg.items())


def _load_claims(entry_point: importlib.metadata.EntryPoint) -> _Claims:
    return getattr(entry_point.load(), "claims")


def _load_hack_from_path(path: Path) -> tuple[str, _LoadClaims]:
    """A `--hack-path` adapter, loaded from a file rather than the registry: the
    `claim.py` inside a directory, or the file itself, named for its package so
    an override of `prism` replaces prism. Loaded this way it has no package to
    hang a relative import on, so the module must reach the contract by its
    installed name (`crystal_studio_api`) — the package a third-party
    adapter depends on anyway."""
    claim = path / "claim.py" if path.is_dir() else path
    name = claim.parent.name if claim.name == "claim.py" else claim.stem

    def load() -> _Claims:
        spec = importlib.util.spec_from_file_location(f"_hack_path_{name}", claim)
        if spec is None or spec.loader is None:
            raise ImportError(f"{claim} is not an importable Python module")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return getattr(module, "claims")

    return name, load
