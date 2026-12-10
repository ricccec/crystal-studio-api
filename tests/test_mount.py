#!/usr/bin/env python3
"""The mount answers without raising: `find_claims`, `ask_adapter`, `mount`.

Every adapter here is a fake with a neutral name (`alpha`, `beta`, `gamma`), so
the mount is tested as a registry it asks in turn and nothing else. The registry
is controlled by replacing `importlib.metadata.entry_points` with real
`EntryPoint` objects, so `_load_claims` and `_get_registered_hacks` run for real.

Each test is a strict expected failure until the group's code exists: it must
fail on its own assertion (a name that is not built yet is asserted, not
imported), and a test that passes while still marked fails the file. The coder
removes the `expected_failure` decorator of a test when it goes green.

    python tests/test_mount.py              # markers honoured
    python tests/test_mount.py --runxfail   # markers ignored: show each assertion
"""

from __future__ import annotations

import importlib.metadata
import sys
import tempfile
import types
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Generator, cast

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from crystal_studio_api import mount as m  # noqa: E402
from crystal_studio_api.hack import Hack  # noqa: E402
from crystal_studio_api.mount import NearMiss, UnknownTree  # noqa: E402

PLUGIN_GROUP = "crystal_studio.plugins"
TOUCHED_MODULE = "fake_touched_log"
ROOT: Path = Path("/nowhere/tree")
STUB_READS: Any = object()

Behaviour = str  # "claim" | "miss" | "none" | "raise" | "loadfail"
TestFn = Callable[[], None]
_EXPECTED_FAILURES: dict[str, str] = {}


def expected_failure(reason: str) -> Callable[[TestFn], TestFn]:
    def register(fn: TestFn) -> TestFn:
        _EXPECTED_FAILURES[fn.__name__] = reason
        return fn
    return register


def need(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


def api_name(name: str) -> Any:
    need(hasattr(m, name), f"D5: {name} is not built yet")
    return getattr(m, name)


class FakeRegistry:
    """The adapters a test installs, and the names whose `claims` ran."""

    def __init__(self) -> None:
        self.touched: list[str] = []
        self.hacks: dict[str, Hack] = {}
        self.entry_points: list[importlib.metadata.EntryPoint] = []

    def install(self, name: str, behaviour: Behaviour) -> None:
        if behaviour == "loadfail":
            module_name = f"fake_adapter_missing_{name}"
        else:
            module_name = f"fake_adapter_{name}"
            sys.modules[module_name] = self._module_for(name, behaviour)
        entry_point: importlib.metadata.EntryPoint = importlib.metadata.EntryPoint(
            name=name, value=module_name, group=PLUGIN_GROUP)
        self.entry_points.append(entry_point)

    def _module_for(self, name: str, behaviour: Behaviour) -> types.ModuleType:
        hack: Hack = Hack(f"hack-of-{name}", STUB_READS)
        self.hacks[name] = hack
        miss: NearMiss = NearMiss(name, f"{name} sees no marker")

        def claims(root: Path) -> Hack | NearMiss | None:
            self.touched.append(name)
            if behaviour == "claim":
                return hack
            if behaviour == "miss":
                return miss
            if behaviour == "raise":
                raise ValueError(f"{name} is broken")
            return None

        module: types.ModuleType = types.ModuleType(f"fake_adapter_{name}")
        setattr(module, "claims", claims)
        return module


@contextmanager
def registry(adapters: dict[str, Behaviour]) -> Generator[FakeRegistry]:
    fake: FakeRegistry = FakeRegistry()
    for name, behaviour in adapters.items():
        fake.install(name, behaviour)
    real_entry_points: Any = importlib.metadata.entry_points
    log_module: types.ModuleType = types.ModuleType(TOUCHED_MODULE)
    setattr(log_module, "TOUCHED", fake.touched)
    sys.modules[TOUCHED_MODULE] = log_module

    def entry_points(group: str) -> list[importlib.metadata.EntryPoint]:
        return list(fake.entry_points)

    importlib.metadata.entry_points = entry_points  # type: ignore[assignment]
    try:
        yield fake
    finally:
        importlib.metadata.entry_points = real_entry_points
        sys.modules.pop(TOUCHED_MODULE, None)
        for name in adapters:
            sys.modules.pop(f"fake_adapter_{name}", None)


def write_hack_path_adapter(folder: Path, name: str, answer: str) -> Path:
    """A `--hack-path` adapter: `<folder>/<name>/claim.py`, loaded from the file."""
    adapter_dir: Path = folder / name
    adapter_dir.mkdir()
    source: str = (
        f"import {TOUCHED_MODULE}\n"
        "from crystal_studio_api.hack import Hack\n"
        "from crystal_studio_api.mount import NearMiss\n"
        "def claims(root):\n"
        f"    {TOUCHED_MODULE}.TOUCHED.append('{name}-path')\n"
        f"    return {answer}\n")
    (adapter_dir / "claim.py").write_text(source)
    return adapter_dir


def raised_by(fn: Callable[[], Any]) -> BaseException | None:
    try:
        fn()
    except Exception as exc:
        return exc
    return None


# --- find_claims ----------------------------------------------------------

@expected_failure("D5 amendment: find_claims keys claimed by registry name and keeps near-misses")
def test_find_claims_one_claim_is_keyed_by_registry_name() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "claim", "beta": "miss"}) as fake:
        claims: Any = find_claims(ROOT)
        need(list(claims.claimed) == ["alpha"],
             f"claimed keys are {list(claims.claimed)}, not ['alpha'] "
             "(the registry name, not Hack.name)")
        need(claims.claimed["alpha"] is fake.hacks["alpha"],
             "claimed['alpha'] is not alpha's Hack")
        need(claims.missed == [NearMiss("beta", "beta sees no marker")],
             f"missed is {claims.missed}, not beta's own near-miss")


@expected_failure("D5 amendment: find_claims with no claim returns every near-miss in registry order")
def test_find_claims_none_claims_returns_every_near_miss_in_order() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"gamma": "miss", "alpha": "miss", "beta": "miss"}):
        claims: Any = find_claims(ROOT)
        need(claims.claimed == {}, f"claimed is {claims.claimed}, not empty")
        names: list[str] = [near.hack for near in claims.missed]
        need(names == ["alpha", "beta", "gamma"],
             f"missed names are {names}, not every adapter in registry order")


@expected_failure("D5: several claims are all reported, and the adapters after them are still asked")
def test_find_claims_several_claims_all_reported() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "claim", "beta": "claim", "gamma": "miss"}):
        claims: Any = find_claims(ROOT)
        need(sorted(claims.claimed) == ["alpha", "beta"],
             f"claimed keys are {sorted(claims.claimed)}, not both claimants")
        need([near.hack for near in claims.missed] == ["gamma"],
             f"missed is {claims.missed}, not gamma's near-miss")


@expected_failure("D5 amendment: a raising claims degrades to a near-miss and the next adapter is asked")
def test_find_claims_raising_claims_becomes_near_miss_and_asking_goes_on() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "raise", "beta": "claim"}) as fake:
        claims: Any = find_claims(ROOT)
        need(fake.touched == ["alpha", "beta"],
             f"asked {fake.touched}: adapters after the raising one were skipped")
        need(list(claims.claimed) == ["beta"],
             f"claimed keys are {list(claims.claimed)}, not ['beta']")
        need(len(claims.missed) == 1 and claims.missed[0].hack == "alpha",
             f"missed is {claims.missed}, not one near-miss named alpha")
        reason: str = claims.missed[0].reason
        need(reason.startswith("could not answer: ") and "ValueError" in reason,
             f"reason is {reason!r}, not 'could not answer: ValueError: ...'")


@expected_failure("D5 amendment: an adapter that cannot be loaded degrades to a near-miss")
def test_find_claims_adapter_that_cannot_load_becomes_near_miss() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "loadfail", "beta": "claim"}):
        claims: Any = find_claims(ROOT)
        need(list(claims.claimed) == ["beta"],
             f"claimed keys are {list(claims.claimed)}, not ['beta']")
        need(len(claims.missed) == 1 and claims.missed[0].hack == "alpha"
             and claims.missed[0].reason.startswith("could not answer: "),
             f"missed is {claims.missed}, not a 'could not answer' near-miss for alpha")


@expected_failure("D5 amendment: a None answer says nothing at all in find_claims")
def test_find_claims_none_answer_is_in_neither_list() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "none", "beta": "claim"}):
        claims: Any = find_claims(ROOT)
        need(list(claims.claimed) == ["beta"],
             f"claimed keys are {list(claims.claimed)}, not ['beta']")
        need(claims.missed == [], f"missed is {claims.missed}: None must be silent")


@expected_failure("D5 amendment: a --hack-path adapter replaces the installed adapter of the same name")
def test_find_claims_hack_path_replaces_installed_adapter_of_same_name() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "claim"}) as fake, tempfile.TemporaryDirectory() as d:
        folder: Path = Path(d)
        override: Path = write_hack_path_adapter(
            folder, "alpha", "NearMiss('alpha', 'path declines')")
        claims: Any = find_claims(ROOT, override)
        need(claims.claimed == {}, f"claimed is {claims.claimed}: the installed alpha ran")
        need(claims.missed == [NearMiss("alpha", "path declines")],
             f"missed is {claims.missed}, not the override's near-miss")
        need(fake.touched == ["alpha-path"],
             f"asked {fake.touched}: the installed alpha must never run")


@expected_failure("D5 amendment: a --hack-path adapter of a new name is added beside the installed ones")
def test_find_claims_hack_path_of_new_name_is_added_beside_installed() -> None:
    find_claims: Any = api_name("find_claims")
    with registry({"alpha": "claim"}), tempfile.TemporaryDirectory() as d:
        folder: Path = Path(d)
        added: Path = write_hack_path_adapter(folder, "delta", "Hack('hack-of-delta', None)")
        claims: Any = find_claims(ROOT, added)
        need(sorted(claims.claimed) == ["alpha", "delta"],
             f"claimed keys are {sorted(claims.claimed)}, not alpha and delta")


# --- ask_adapter ----------------------------------------------------------

@expected_failure("D5 amendment: ask_adapter loads and asks only the named adapter")
def test_ask_adapter_claiming_adapter_returns_its_hack_and_asks_only_it() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "claim", "beta": "claim", "gamma": "miss"}) as fake:
        answer: Any = ask_adapter(ROOT, "beta")
        need(answer is fake.hacks["beta"], f"answer is {answer!r}, not beta's Hack")
        need(fake.touched == ["beta"], f"asked {fake.touched}, not only beta")


@expected_failure("D5 amendment: ask_adapter returns the declining adapter's own near-miss")
def test_ask_adapter_declining_adapter_returns_its_own_near_miss() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "miss"}):
        answer: Any = ask_adapter(ROOT, "alpha")
        need(answer == NearMiss("alpha", "alpha sees no marker"),
             f"answer is {answer!r}, not the adapter's own near-miss unchanged")


@expected_failure("D5 amendment: ask_adapter returns a near-miss, and raises nothing, when claims raises")
def test_ask_adapter_raising_claims_returns_near_miss() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "raise"}):
        answer: Any = ask_adapter(ROOT, "alpha")
        need(isinstance(answer, NearMiss) and answer.hack == "alpha"
             and answer.reason.startswith("could not answer: ")
             and "ValueError" in answer.reason,
             f"answer is {answer!r}, not a 'could not answer: ValueError' near-miss")


@expected_failure("D5 amendment + review settlement 3: ask_adapter turns a None answer into a near-miss")
def test_ask_adapter_none_answer_returns_near_miss() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "none"}):
        answer: Any = ask_adapter(ROOT, "alpha")
        need(isinstance(answer, NearMiss) and answer.hack == "alpha"
             and answer.reason != "",
             f"answer is {answer!r}, not a near-miss with a reason")


@expected_failure("D5 amendment: ask_adapter returns a near-miss for a name that is not installed")
def test_ask_adapter_unknown_name_returns_near_miss_not_key_error() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "claim"}):
        answer: Any = ask_adapter(ROOT, "zeta")
        need(isinstance(answer, NearMiss) and answer.hack == "zeta"
             and "no adapter by that name is installed" in answer.reason,
             f"answer is {answer!r}, not 'no adapter by that name is installed' for zeta")


@expected_failure("D5 amendment: ask_adapter honours hack_path")
def test_ask_adapter_hack_path_override_answers_for_the_name() -> None:
    ask_adapter: Any = api_name("ask_adapter")
    with registry({"alpha": "claim"}) as fake, tempfile.TemporaryDirectory() as d:
        folder: Path = Path(d)
        override: Path = write_hack_path_adapter(
            folder, "alpha", "NearMiss('alpha', 'path declines')")
        answer: Any = ask_adapter(ROOT, "alpha", override)
        need(answer == NearMiss("alpha", "path declines"),
             f"answer is {answer!r}, not the override's near-miss")
        need(fake.touched == ["alpha-path"],
             f"asked {fake.touched}: the installed alpha must never run")


# --- mount and AmbiguousTree ---------------------------------------------

@expected_failure("D5: one claim mounts it; none raises UnknownTree and not AmbiguousTree")
def test_mount_one_claim_mounts_and_none_raises_plain_unknown_tree() -> None:
    ambiguous: Any = api_name("AmbiguousTree")
    with registry({"alpha": "claim", "beta": "miss"}) as fake:
        mounted: Hack = m.mount(ROOT)
        need(mounted is fake.hacks["alpha"], f"mounted {mounted!r}, not alpha's Hack")
    with registry({"alpha": "miss", "beta": "miss"}):
        error: BaseException | None = raised_by(lambda: m.mount(ROOT))
        need(isinstance(error, UnknownTree), f"raised {error!r}, not UnknownTree")
        need(not isinstance(error, ambiguous),
             "nothing claimed, yet AmbiguousTree was raised")
        need("alpha sees no marker" in str(error) and "beta sees no marker" in str(error),
             f"message {str(error)!r} does not carry every near-miss")


@expected_failure("D5: several claims raise AmbiguousTree, an UnknownTree that names the sorted registry names")
def test_mount_several_claims_raise_ambiguous_tree_naming_adapters() -> None:
    ambiguous: Any = api_name("AmbiguousTree")
    with registry({"gamma": "claim", "alpha": "claim", "beta": "miss"}):
        error: BaseException | None = raised_by(lambda: m.mount(ROOT))
        need(isinstance(error, ambiguous), f"raised {error!r}, not AmbiguousTree")
        need(isinstance(error, UnknownTree),
             "AmbiguousTree is not a subclass of UnknownTree")
        need(getattr(error, "adapters", None) == ("alpha", "gamma"),
             f"adapters is {getattr(error, 'adapters', None)!r}, not ('alpha', 'gamma') "
             "(sorted registry names, not Hack.name)")
        message: str = str(error)
        need("alpha" in message and "gamma" in message,
             f"message {message!r} does not name the claimants")
        need("choose" in message.lower(),
             f"message {message!r} does not say the user must choose")


@expected_failure("D5: mount is find_claims plus a decision, for each setup")
def test_mount_agrees_with_find_claims_for_each_setup() -> None:
    find_claims: Any = api_name("find_claims")
    ambiguous: Any = api_name("AmbiguousTree")
    one: dict[str, Behaviour] = {"alpha": "claim", "beta": "miss", "gamma": "raise"}
    none: dict[str, Behaviour] = {"alpha": "miss", "beta": "none"}
    several: dict[str, Behaviour] = {"alpha": "claim", "beta": "claim"}
    with registry(one):
        claims: Any = find_claims(ROOT)
        (only,) = claims.claimed.values()
        need(m.mount(ROOT) is only, "mount did not return find_claims' sole claim")
    with registry(none):
        need(find_claims(ROOT).claimed == {}, "find_claims found a claim in 'none'")
        error: BaseException | None = raised_by(lambda: m.mount(ROOT))
        need(type(error) is UnknownTree, f"mount raised {error!r}, not UnknownTree")
    with registry(several):
        need(len(find_claims(ROOT).claimed) == 2, "find_claims did not see both claims")
        error: BaseException | None = raised_by(lambda: m.mount(ROOT))
        need(type(error) is ambiguous, f"mount raised {error!r}, not AmbiguousTree")


def collect_tests() -> list[tuple[str, TestFn]]:
    """Every module-level `test_*` function in definition order, marked or not."""
    return [(name, cast(TestFn, fn)) for name, fn in list(globals().items())
            if name.startswith("test_") and callable(fn)]


def main(argv: list[str]) -> int:
    run_markers_ignored: bool = "--runxfail" in argv
    unexpected: int = 0
    for name, fn in collect_tests():
        reason: str | None = _EXPECTED_FAILURES.get(name)
        marked: bool = reason is not None and not run_markers_ignored
        try:
            fn()
        except AssertionError as exc:
            if marked:
                print(f"  ok   {name} (expected failure: {reason})")
            else:
                print(f"  FAIL {name}: {exc}")
                unexpected += 1
            continue
        except Exception as exc:
            print(f"  FAIL {name}: {type(exc).__name__}: {exc}")
            unexpected += 1
            continue
        if marked:
            print(f"  FAIL {name}: passes while marked as an expected failure; "
                  "remove its expected_failure decorator")
            unexpected += 1
        else:
            print(f"  ok   {name}")
    print(f"\n{'FAILURES: ' + str(unexpected) if unexpected else 'all ok'}")
    return 1 if unexpected else 0


if __name__ == "__main__":
    exit_code: int = main(sys.argv[1:])
    sys.exit(exit_code)
