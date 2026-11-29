"""Tool registry the factory chooses from. Four tools, each small and safe.

Every tool declares `requires` (a precondition the documents must meet) and `signals` (words that
suggest a brief needs it). Selection is done by the factory model, then checked deterministically in
generator.select_tools: a tool is attached only with a justification quoted from the brief or
requirements, and only if its precondition holds. An HR agent with a weather tool is a defect.
"""
from __future__ import annotations

import ast
import datetime as dt
import operator
from dataclasses import dataclass, field
from typing import Callable

import requests

from .textutil import normalize, tokens


@dataclass
class Tool:
    name: str
    description: str
    args: dict
    fn: Callable
    requires: str | None = None  # "csv" means at least one CSV document must exist
    signals: list[str] = field(default_factory=list)

    def spec(self) -> dict:
        return {"name": self.name, "description": self.description, "args": self.args}


# calculator ------------------------------------------------------------------------
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos,
}
_FUNCS = {"round": round, "min": min, "max": max, "abs": abs, "sum": lambda *a: sum(a)}


def safe_eval(expr: str) -> float:
    expr = expr.replace("^", "**").replace(",", "")
    if len(expr) > 200:
        raise ValueError("expression too long")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 10:
                raise ValueError("exponent too large")
            return _OPS[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
            return _OPS[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ValueError(f"unsupported expression element: {type(node).__name__}")

    return ev(ast.parse(expr, mode="eval"))


def calculator(args: dict, ctx: dict) -> dict:
    expr = str(args.get("expression", ""))
    try:
        val = safe_eval(expr)
        if isinstance(val, float):
            val = round(val, 4)
        return {"expression": expr, "result": val}
    except Exception as e:
        return {"expression": expr, "error": str(e)}


# csv lookup --------------------------------------------------------------------------
def csv_lookup(args: dict, ctx: dict) -> dict:
    tables: dict = ctx.get("csv_tables", {})
    if not tables:
        return {"error": "no CSV documents loaded"}
    name = args.get("file")
    if name and name not in tables:
        match = [k for k in tables if normalize(name) in normalize(k)]
        name = match[0] if match else None
    targets = [name] if name else list(tables)
    column, value, query = args.get("column"), args.get("value"), args.get("query")
    limit = min(int(args.get("limit", 8) or 8), 20)
    hits = []
    for t in targets:
        for row in tables[t]["rows"]:
            if column and value is not None:
                col = next((c for c in row if normalize(c) == normalize(str(column))), None)
                if col is None:
                    continue
                cell, v = normalize(row[col]), normalize(str(value))
                ok = cell == v if args.get("match") == "exact" else v in cell
                if ok:
                    hits.append((1.0, t, row))
            elif query:
                q = set(tokens(str(query)))
                rt = set(tokens(" ".join(row.values())))
                score = len(q & rt) / max(1, len(q))
                if score >= 0.5:
                    hits.append((score, t, row))
    hits.sort(key=lambda h: -h[0])
    return {
        "matches": len(hits),
        "rows": [{"file": t, **r} for _, t, r in hits[:limit]],
        "columns": {t: tables[t]["header"] for t in targets},
        "note": "showing first %d" % limit if len(hits) > limit else "",
    }


# current date --------------------------------------------------------------------------
def current_date(args: dict, ctx: dict) -> dict:
    today = dt.date.today()
    out = {"today": today.isoformat(), "weekday": today.strftime("%A")}
    add = args.get("add_days")
    if add not in (None, ""):
        try:
            target = today + dt.timedelta(days=int(float(add)))
            out.update({"add_days": int(float(add)), "target_date": target.isoformat(), "target_weekday": target.strftime("%A")})
        except ValueError:
            out["error"] = f"add_days must be a number, got {add!r}"
    return out


# weather (keyless open-meteo) -------------------------------------------------------------
def weather(args: dict, ctx: dict) -> dict:
    loc = str(args.get("location", "")).strip()
    if not loc:
        return {"error": "location is required"}
    try:
        g = requests.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": loc, "count": 1}, timeout=10).json()
        if not g.get("results"):
            return {"error": f"location not found: {loc}"}
        r = g["results"][0]
        f = requests.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": r["latitude"], "longitude": r["longitude"],
                "current": "temperature_2m,wind_speed_10m,precipitation,weather_code",
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
                "forecast_days": min(int(args.get("days", 3) or 3), 7), "timezone": "auto",
            },
            timeout=10,
        ).json()
        return {"location": f"{r.get('name')}, {r.get('country', '')}", "current": f.get("current"), "daily": f.get("daily")}
    except Exception as e:
        return {"error": f"weather service unavailable: {e}"}


REGISTRY: dict[str, Tool] = {
    t.name: t
    for t in [
        Tool(
            "csv_lookup",
            "Look up rows in the CSV documents (catalogues, price lists, tables). Filter by column and value, or by free text query.",
            {"file": "optional CSV file name", "column": "column name", "value": "value to match", "query": "free text alternative to column/value", "match": "contains (default) or exact"},
            csv_lookup, requires="csv",
            signals=["catalogue", "catalog", "part number", "price list", "lookup", "look up", "sku", "inventory", "table", "spreadsheet", "csv", "list of"],
        ),
        Tool(
            "calculator",
            "Evaluate arithmetic exactly, e.g. totals, quantity times unit price, pro rata leave, percentages.",
            {"expression": "arithmetic expression such as 12 * 45.5 + 30"},
            calculator,
            signals=["calculate", "calculation", "compute", "total", "totals", "cost of", "multiply", "percentage", "pro rata", "arithmetic"],
        ),
        Tool(
            "current_date",
            "Return today's date, optionally plus a number of days (for deadlines, lead times, delivery dates).",
            {"add_days": "optional integer number of days to add"},
            current_date,
            signals=["today", "date", "deadline", "lead time", "delivery date", "when will", "days from now", "due"],
        ),
        Tool(
            "weather",
            "Current weather and short forecast for a named place (open-meteo, no key).",
            {"location": "city or port name", "days": "forecast days, 1 to 7"},
            weather,
            signals=["weather", "forecast", "wind", "rain", "temperature", "storm", "sea state"],
        ),
    ]
}


def run_tool(name: str, args: dict, ctx: dict) -> dict:
    tool = REGISTRY.get(name)
    if not tool:
        return {"error": f"unknown tool {name}"}
    if not isinstance(args, dict):
        return {"error": "args must be an object"}
    try:
        return tool.fn(args, ctx)
    except Exception as e:  # tools must never crash the agent
        return {"error": f"{type(e).__name__}: {e}"}
