"""INCOME-SCANNER-T1 (#919): STANDING SAFETY TEST.

No Income code may reach an order, broker, exposure, daily-risk or auto-trade code.
Tickets T5, T9 and T10 of #915 add Income code and must keep this green. Never loosen
the forbidden list to make a new import pass: that is the bug this test exists to catch.

Two checks: (1) a fresh interpreter imports only the Income modules and the loaded
module set must hold none of the forbidden ones (this catches transitive reach);
(2) a static scan of every Income source file's imports (this catches a lazy import
inside a function, which check 1 would never execute).
"""
from __future__ import annotations

import ast
import json
import subprocess
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
APP = BACKEND / "app"

# Name fragments of modules that place orders, call a broker, or spend risk budget.
FORBIDDEN = (
    "broker", "auto_trade", "auto_trader", "daily_risk", "portfolio_risk", "exposure",
    "alpaca_paper_execution", "ibkr_paper", "tastytrade_paper", "tradier_paper",
    "phone_orders", "order_errors", "execution", "conviction_sizing", "money_config",
)


def income_files() -> list[Path]:
    files = [p for p in APP.rglob("*.py") if "income" in p.stem.lower()]
    assert files, "no Income source files found: the guard would pass vacuously"
    return files


def _forbidden(modname: str) -> bool:
    return any(frag in part for part in modname.split(".") for frag in FORBIDDEN)


def test_income_source_files_import_nothing_forbidden():
    bad = []
    for path in income_files():
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                names = [base] + [f"{base}.{a.name}" for a in node.names]
            for n in names:
                if _forbidden(n):
                    bad.append(f"{path.relative_to(BACKEND)}: {n}")
    assert bad == []


def test_importing_income_modules_loads_no_forbidden_module():
    mods = sorted(
        ".".join(p.relative_to(BACKEND).with_suffix("").parts) for p in income_files()
    )
    code = (
        "import importlib, json, sys\n"
        f"for m in {mods!r}: importlib.import_module(m)\n"
        "print(json.dumps(sorted(sys.modules)))"
    )
    out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, capture_output=True,
                         text=True, check=True, env=_env())
    loaded = json.loads(out.stdout.strip().splitlines()[-1])
    reached = [m for m in loaded if m.startswith("app.") and _forbidden(m)]
    assert reached == [], f"Income code reaches order/broker/risk modules: {reached}"


def test_the_guard_itself_catches_a_forbidden_import(tmp_path):
    assert _forbidden("app.services.auto_trader")
    assert _forbidden("app.routers.broker")
    assert _forbidden("app.services.daily_risk")
    assert not _forbidden("app.services.income_config")


def _env():
    import os
    e = dict(os.environ)
    e["PYTHON_DOTENV_DISABLED"] = "1"
    return e
