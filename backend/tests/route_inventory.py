"""Shared route walk for tests that must see EVERY registered route.

FastAPI 0.141 nests an included router as an `_IncludedRouter` whose routes
live on `original_router.routes`; `app.routes` itself holds only a handful of
leaf entries (the docs `Route`s), so a flat loop would pass vacuously. These
helpers recurse through the nesting.

`iter_api_routes` is the walk NUMERIC-API-INPUTS T3 introduced (APIRoute only);
it was moved here unchanged and `test_request_finite_inventory` imports it.
`iter_all_routes` also yields websocket routes and plain Starlette `Route`s.
"""
from __future__ import annotations

from typing import Iterator

from fastapi.routing import APIRoute


def iter_api_routes(routes) -> Iterator[APIRoute]:
    for r in routes:
        original = getattr(r, "original_router", None)
        if original is not None:
            yield from iter_api_routes(original.routes)
        elif isinstance(r, APIRoute):
            yield r


def iter_all_routes(routes) -> Iterator:
    """Every leaf route: APIRoute, APIWebSocketRoute and plain Route."""
    for r in routes:
        original = getattr(r, "original_router", None)
        if original is not None:
            yield from iter_all_routes(original.routes)
        else:
            yield r


def concrete_path(path: str) -> str:
    """Fill every `{param}` / `{param:path}` of a route template with `x`."""
    out, depth = [], 0
    for ch in path:
        if ch == "{":
            depth += 1
            if depth == 1:
                out.append("x")
        elif ch == "}":
            depth -= 1
        elif depth == 0:
            out.append(ch)
    return "".join(out)
