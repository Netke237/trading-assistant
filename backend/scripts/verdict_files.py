"""Generate the verdict-relevant file set (STOCKS-HORIZON-T2, ticket T2-B; plan 9.1-9.3).

A tuning verdict is evidence about the code that produced it. The set of files
(and symbols) whose edit must make every recorded verdict stale is *computed*, not
hand-listed: the in-repo ``app.*`` import closure (top-level and function-level
imports, by AST) of ``scripts/tune_horizons.py`` and ``app/services/horizon_tuning/*``,
cut at an explicit ``CUT`` list of broad modules. A cut module contributes only the
source of the named symbols the tuner uses, closed transitively over same-module
top-level names (``_aligned_benchmark`` -> ``_bar_day``). Data files named by string
constants in members (``scoring_rules.yaml``, ``universe_exclusions.yaml`` ...) join as whole
files. ``strategy_params.yaml`` is hashed by section (``canonical_yaml_section_hash``),
and the cron-updated constituent CSVs are excluded on purpose (``EXCLUDED_DATA``).

The result is committed as ``config/verdict_files.lock.json``; a test regenerates it and
fails on any difference, so a new import into the tuning modules cannot silently stay
outside the set. If the set grows too large to review, the answer is another ``CUT``
entry with a recorded reason, never leaving a verdict input out.

    python backend/scripts/verdict_files.py            # rewrite the lock
    python backend/scripts/verdict_files.py --check    # exit 1 when the lock is out of date
"""
from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.services.horizon_verdicts import LOCK_RELPATH, PARAMS_RELPATH, top_level_nodes  # noqa: E402

SEEDS_FILES = ("scripts/tune_horizons.py",)
SEEDS_DIRS = ("app/services/horizon_tuning",)

# module (or package prefix) -> (reason, symbols that are verdict inputs). No symbols: the module
# is not a verdict input at all (an import for a session factory, a model, a notifier ...).
CUT: dict[str, tuple[str, list[str]]] = {
    "app.routers.stock_scan": (
        "a router pulling in most of the app; the tuner uses only the benchmark alignment and the "
        "conviction-drop gate", ["_RS_BENCHMARK_PROXY", "_aligned_benchmark", "_direction_conviction_drop"]),
    "app.database": ("session factory only; the tuner reads bars from files or via historical_store", []),
    "app.data.edgar": ("SEC network adapter; fundamentals_scorer imports only its snapshot dataclass", []),
    "app.services.config_health": ("config-problem reporting registry; it never changes a computed value", []),
    "app.services.scan_reports": ("scan-report persistence; the tuner never reads or writes a report", []),
    "app.services.scan_report_lifecycle": ("scan-report persistence (see scan_reports)", []),
    "app.models.ohlcv_daily": ("ORM table of stored bars; the tuner reads bars through historical_store._read_bars", []),
    "app.models.scan_report": ("ORM model of persisted scan reports", []),
    "app.models.scan_session": ("ORM model of persisted scan sessions", []),
    "app.config": ("process settings (env); not a verdict input", []),
    "app.services.historical_store": ("DB reader; the tuner uses only the bar read/adjust function",
                                      ["_read_bars"]),
}

# Data files that exist in config/ or app/data but are deliberately not staleness inputs.
EXCLUDED_DATA: dict[str, str] = {
    "app/data/sp500.csv": "committed seed of the constituent/liquidity list; the runtime copy is rewritten by "
                          "the cron update; the evidence is about the run's own frozen universe (recorded as "
                          "provenance by the importer), not the live list",
    "app/data/ndx100.csv": "committed seed of the Nasdaq-100 list; the runtime copy is refreshed automatically "
                           "(see sp500.csv)",
    "app/data/dow30.csv": "committed seed of the Dow 30 list; the runtime copy is refreshed automatically "
                          "(see sp500.csv)",
    "data/index_lists/sp500.csv": "runtime S&P 500 list (git-ignored, cron-updated); see app/data/sp500.csv",
    "data/index_lists/ndx100.csv": "runtime Nasdaq-100 list (git-ignored, refreshed); see app/data/sp500.csv",
    "data/index_lists/dow30.csv": "runtime Dow 30 list (git-ignored, refreshed); see app/data/sp500.csv",
    "data/index_lists/retired.csv": "runtime record of sectors of symbols removed from a list (git-ignored); "
                                    "see app/data/sp500.csv",
    "config/valuation.yaml": "valuation lines on the Analysis page: display only, never read by the tuner; "
                             "named in config_loader (a tuner import) so it would otherwise join the set",
    PARAMS_RELPATH: "hashed by section (canonical_yaml_section_hash): active/adopted are written by Adopt",
}

# Constant *values* hashed in addition to source (a config-like constant edited in place).
CONSTANTS: dict[str, list[str]] = {
    "app/services/horizon_profiles.py": ["HOLD_MAX_DAYS", "TUNED_HORIZONS"],
    "app/scoring/stock_scorer.py": ["DEFAULT_HOLD_MAX"],
    "app/services/horizon_tuning/cache.py": ["SIGNAL_CACHE_VERSION"],
}

_DATA_RE = re.compile(r"^[\w\-./]+\.(?:ya?ml|csv|json)$")
_DATA_DIRS = ("config", "app/data")


def _module_file(root: Path, module: str) -> str | None:
    rel = module.replace(".", "/")
    for cand in (f"{rel}.py", f"{rel}/__init__.py"):
        if (root / cand).is_file():
            return cand
    return None


def _cut_for(module: str, cut: dict) -> str | None:
    for key in sorted(cut, key=len, reverse=True):
        if module == key or module.startswith(key + "."):
            return key
    return None


def _imports(tree: ast.AST, file_rel: str) -> list[tuple[str, list[str]]]:
    """(module, imported names) per import statement, relative imports resolved."""
    pkg = file_rel[:-3].split("/")
    pkg = pkg[:-1] if not file_rel.endswith("__init__.py") else pkg[:-1]
    out: list[tuple[str, list[str]]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out += [(a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = pkg[:len(pkg) - (node.level - 1)] if node.level > 1 else pkg
                module = ".".join(base + ([node.module] if node.module else []))
            else:
                module = node.module or ""
            out.append((module, [a.name for a in node.names]))
    return [(m, n) for m, n in out if m == "app" or m.startswith("app.")]


def _symbol_closure(tree_nodes: dict[str, ast.stmt], names: list[str]) -> list[str]:
    """``names`` plus every same-module top-level name their bodies reference, to a fixed point."""
    seen: list[str] = []
    todo = [n for n in names if n in tree_nodes]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.append(name)
        for sub in ast.walk(tree_nodes[name]):
            if isinstance(sub, ast.Name) and sub.id in tree_nodes and sub.id not in seen:
                todo.append(sub.id)
    return sorted(seen)


def _data_files(root: Path, tree: ast.AST) -> set[str]:
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and _DATA_RE.match(node.value):
            base = node.value.rsplit("/", 1)[-1]
            for d in _DATA_DIRS:
                if (root / d / base).is_file():
                    found.add(f"{d}/{base}")
    return found


def generate(root: Path | str = BACKEND, *, seeds_files=SEEDS_FILES, seeds_dirs=SEEDS_DIRS,
             cut: dict | None = None, constants: dict | None = None,
             excluded_data: dict | None = None) -> dict:
    """The lock document for the tree at ``root`` (pure function of the files under it)."""
    root = Path(root)
    cut = CUT if cut is None else cut
    constants = CONSTANTS if constants is None else constants
    excluded = EXCLUDED_DATA if excluded_data is None else excluded_data

    seeds = [f for f in seeds_files if (root / f).is_file()]
    for d in seeds_dirs:
        seeds += sorted(p.relative_to(root).as_posix() for p in (root / d).glob("*.py"))
    files: set[str] = set()
    symbols: dict[str, set[str]] = {}
    data: set[str] = set()
    queue = list(seeds)
    pending_syms: list[tuple[str, str, list[str]]] = []   # (cut key, cut module file, from-imported names)

    def visit_import(module: str, names: list[str]) -> None:
        targets = []
        for name in names:
            sub = _module_file(root, f"{module}.{name}")
            if sub is not None:
                targets.append((f"{module}.{name}", sub, []))
        if not names or any(n for n in names if _module_file(root, f"{module}.{n}") is None):
            f = _module_file(root, module)
            if f is not None:
                targets.append((module, f, [n for n in names if _module_file(root, f"{module}.{n}") is None]))
        for mod, f, imported in targets:
            key = _cut_for(mod, cut)
            if key is not None:
                pending_syms.append((key, f, imported if mod == module else []))
            elif f not in files and f not in queue:
                queue.append(f)

    while queue or pending_syms:
        while queue:
            rel = queue.pop()
            if rel in files:
                continue
            files.add(rel)
            tree = ast.parse((root / rel).read_bytes().decode("utf-8").replace("\r\n", "\n"))
            data |= _data_files(root, tree)
            for module, names in _imports(tree, rel):
                visit_import(module, names)
        while pending_syms:
            key, f, imported = pending_syms.pop()
            wanted = list(cut[key][1])
            imported = imported if wanted else []     # a module cut with no symbols contributes nothing
            text = (root / f).read_bytes().decode("utf-8").replace("\r\n", "\n")
            nodes = top_level_nodes(text)
            wanted += [n for n in imported if n in nodes]
            closed = _symbol_closure(nodes, wanted)
            symbols.setdefault(f, set()).update(closed)
            tree = ast.parse(text)
            for name in closed:
                sub = nodes[name]
                data |= _data_files(root, sub)
                for module, names in _imports(sub, f):
                    visit_import(module, names)
            # imports at the cut module's top level that a kept symbol references by name
            used = {n.id for name in closed for n in ast.walk(nodes[name]) if isinstance(n, ast.Name)}
            for stmt in tree.body:
                if isinstance(stmt, (ast.Import, ast.ImportFrom)):
                    bound = {(a.asname or a.name).split(".")[0] for a in stmt.names}
                    if bound & used:
                        for module, names in _imports(stmt, f):
                            visit_import(module, [n for n in names if (n in used)] or names)

    data_files = sorted(d for d in data if d not in excluded)
    for rel in list(symbols):
        if rel in files:       # a whole-file member already covers its symbols
            del symbols[rel]
    const = {p: sorted(n for n in names if n in top_level_nodes((root / p).read_bytes().decode("utf-8")))
             for p, names in constants.items() if p in files and (root / p).is_file()}
    return {
        "version": 1,
        "seeds": sorted(seeds),
        "files": sorted(files),
        "symbols": {p: sorted(s) for p, s in sorted(symbols.items()) if s},
        "data_files": data_files,
        "constants": {p: n for p, n in sorted(const.items()) if n},
        "yaml_sections": PARAMS_RELPATH,
        "cut": {m: {"reason": r, "symbols": sorted(s)} for m, (r, s) in sorted(cut.items())},
        "excluded_data": dict(sorted(excluded.items())),
    }


def render(lock: dict) -> str:
    return json.dumps(lock, indent=1, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="fail when the committed lock differs")
    args = ap.parse_args(argv)
    path = BACKEND / LOCK_RELPATH
    text = render(generate(BACKEND))
    if args.check:
        current = path.read_bytes().decode("utf-8").replace("\r\n", "\n") if path.exists() else ""
        if current != text:
            print(f"{LOCK_RELPATH} is out of date; run python backend/scripts/verdict_files.py")
            return 1
        return 0
    path.write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote {LOCK_RELPATH}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
