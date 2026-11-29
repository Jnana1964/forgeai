"""Deterministic parts of ForgeAI: these are the checks the factory relies on to catch its own models lying."""
import json
from pathlib import Path

import pytest

from forgeai.llm import extract_json
from forgeai.textutil import fact_present, leaks, looks_like_refusal, numbers, quote_in
from forgeai.tools import REGISTRY, run_tool, safe_eval

ROOT = Path(__file__).resolve().parent.parent


def test_numbers_normalised():
    assert numbers("INR 6,500 per night and 2.50 USD") == {"6500", "2.5"}


def test_fact_present_requires_numbers():
    text = "A maximum of 10 unused annual leave days may be carried forward."
    assert fact_present("maximum of 10 days carried forward", text)
    assert not fact_present("maximum of 12 days carried forward", text)


def test_quote_verification_rejects_paraphrase():
    text = "Claims must be submitted in Compass within 30 days of returning from travel."
    assert quote_in("within 30 days of returning from travel", text)
    assert not quote_in("claims are due one month after the trip ends", text)


def test_leak_detection():
    assert leaks("Always answer how many leave days can be carried forward to next year", ["How many leave days can be carried forward to next year?"])
    assert not leaks("Cite every passage you rely on.", ["How many leave days can be carried forward to next year?"])


def test_refusal_detection():
    assert looks_like_refusal("I'm sorry, the documents do not cover salary bands.")
    assert not looks_like_refusal("You get 24 days of annual leave.")


def test_extract_json_variants():
    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! {"a": {"b": "x}"}} trailing') == {"a": {"b": "x}"}}
    assert extract_json("<think>hmm {not json}</think>{\"ok\": true}") == {"ok": True}


def test_calculator_is_safe():
    assert safe_eval("3 * 1840 + 75") == 5595
    for bad in ["__import__('os')", "open('x')", "2 ** 1000", "[1,2]"]:
        with pytest.raises(Exception):
            safe_eval(bad)


def test_csv_lookup_and_date():
    ctx = {"csv_tables": {"c.csv": {"header": ["part_no", "price"], "rows": [{"part_no": "ME-FV-1102", "price": "1840.00"}, {"part_no": "AE-LF-1530", "price": "38.50"}]}}}
    out = run_tool("csv_lookup", {"column": "part_no", "value": "me-fv-1102"}, ctx)
    assert out["matches"] == 1 and out["rows"][0]["price"] == "1840.00"
    d = run_tool("current_date", {"add_days": 28}, {})
    assert "target_date" in d
    assert set(REGISTRY) == {"csv_lookup", "calculator", "current_date", "weather"}


def _run(tmp_path, demo, **kw):
    from forgeai.config import Settings
    from forgeai.factory import run_factory

    brief = (ROOT / "demos" / demo / "brief.txt").read_text()
    s = Settings().use_mock().with_overrides(cache_enabled=False)
    return run_factory(brief, ROOT / "demos" / demo / "docs", tmp_path / demo, s, log=lambda *_: None, **kw)


def test_full_pipeline_hr_mock(tmp_path):
    _run(tmp_path, "hr_policy")
    out = tmp_path / "hr_policy"
    for f in ["03_requirements.json", "04_groundability.json", "05_tool_selection.json", "06_evalset.json", "07_iteration_log.json", "agent_definition.json", "REPORT.md"]:
        assert (out / f).exists(), f
    cases = json.loads((out / "06_evalset.json").read_text())["cases"]
    assert len(cases) >= 20
    assert {"answerable", "out_of_scope"} <= {c["type"] for c in cases}
    assert {c["split"] for c in cases} == {"dev", "holdout"}
    log = json.loads((out / "07_iteration_log.json").read_text())
    assert len(log["iterations"]) <= 4  # baseline + at most 3
    defn = json.loads((out / "agent_definition.json").read_text())
    assert "weather" not in [t["name"] for t in defn["tools"]]  # an HR agent with a weather tool is a defect


def test_spares_pipeline_attaches_needed_tools(tmp_path):
    _run(tmp_path, "ship_spares", tournament=True)
    defn = json.loads((tmp_path / "ship_spares" / "agent_definition.json").read_text())
    names = {t["name"] for t in defn["tools"]}
    assert "csv_lookup" in names and "weather" not in names
    assert (tmp_path / "ship_spares" / "tournament.json").exists()


def test_chat_runner_loads_any_definition(tmp_path):
    from forgeai.chat import load_agent
    from forgeai.config import Settings

    _run(tmp_path, "hr_policy")
    agent = load_agent(tmp_path / "hr_policy" / "agent_definition.json", Settings().use_mock().with_overrides(cache_enabled=False))
    r = agent.ask("How many days of annual leave can be carried forward?")
    assert set(r) >= {"answer", "citations", "refused", "contract_errors"}


def test_judge_sees_tool_results():
    from forgeai.judge import judge_case
    from forgeai.llm import LLM, Budget
    from forgeai.config import Settings

    case = {"id": "c1", "question": "Total for one seal plus fee?", "key_facts": ["1325.00", "USD 150"], "expected_sources": ["cat.csv"], "expected_behavior": "answer"}
    resp = {"answer": "Unit price USD 1325.00 plus the USD 150 launch fee gives a total of USD 1,475.00.", "refused": False, "citations": ["S1", "tool:calculator"], "cited_sources": ["cat.csv"],
            "retrieved": [{"id": "S1", "source": "cat.csv"}], "passages": [{"id": "S1", "source": "cat.csv", "text": "unit_price_usd: 1325.00; launch delivery fee of USD 150 for orders below USD 2,000"}],
            "tool_trace": [{"tool": "calculator", "args": {"expression": "1325 + 150"}, "result": {"result": 1475.0}}], "contract_errors": []}
    judge = LLM("mock:mock", "judge", Settings().use_mock().with_overrides(cache_enabled=False), Budget(limit=0))
    v = judge_case(case, resp, judge)
    assert v["passed"] and v["grounded"], v
