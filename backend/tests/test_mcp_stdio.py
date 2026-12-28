"""Exercise real protocol negotiation, schemas and all tools in a fresh subprocess."""
import asyncio
import sys

import pytest

pytest.importorskip("mcp")
from mcp import Client
from mcp.client.stdio import StdioServerParameters

PAY = "1. The Client may withhold any payment indefinitely without providing a reason."
DUE = "1. The Client shall pay the Supplier GBP 300 within 30 days of receipt."
CONFLICT = ("1. Term and Termination\nEither party may terminate this Agreement upon 7 days written notice.\n\n"
            "2. Termination Notice Override\nTermination for convenience requires 60 days prior written notice.")


async def exercise():
    server = StdioServerParameters(command=sys.executable, args=["-B","-m","app.mcp_server"],
        env={"DOCKET_ALLOW_CLOUD":"0", "DOCKET_EMBEDDING_BACKEND":"off", "DOCKET_DISABLE_DOTENV":"1",
             "GEMINI_API_KEY":"", "GOOGLE_API_KEY":"", "OMP_NUM_THREADS":"1", "OPENBLAS_NUM_THREADS":"1"})
    scope = {"jurisdiction":"india", "domain":"nda_service"}
    cases = {
        "analyze_contract": (dict(text=PAY), lambda r:r["summary"]["high"] and r["findings"][0]["source"]["clause"]==1),
        "extract_obligations": (dict(text=DUE), lambda r:r["duties"][0]["amounts"] and r["duties"][0]["deadlines"]),
        "detect_contradictions": (dict(text=CONFLICT), lambda r:r["conflicts"][0]["second"]["clause"]==2),
        "ask_contract": (dict(text=DUE, question="What are the payment deadlines?"), lambda r:"300" in r["sources"][0]["excerpt"]),
        "compare_contract_versions": (dict(text=PAY,revised_text=DUE), lambda r:r["summary"]["high"]>r["revised"]["high"]),
        "suggest_redline": (dict(text=PAY,clause=1), lambda r:r["proposal"] and r["proposal"]!=PAY and r["answer"]),
        "search_statutes": (dict(query="Restraint of trade non-compete agreement"), lambda r:r["evidence"][0]["id"].startswith("india:")),
    }
    async with Client(server, read_timeout_seconds=60) as client:
        tools = (await client.list_tools()).tools
        assert {t.name for t in tools} == set(cases) and all(t.output_schema for t in tools)
        for name,(params, check) in cases.items():
            response = await client.call_tool(name, {"request":scope | params})
            assert not response.is_error, (name, response.content)
            data = response.structured_content
            assert data and not data["error"] and check(data), (name, data)
            print(name, "passed")
        for invalid in (dict(jurisdiction="us"), dict(path="sample.txt"), dict(text="x"*50001)):
            response = await client.call_tool("analyze_contract", {"request":scope | {"text":PAY} | invalid})
            assert response.is_error
        response = await client.call_tool("analyze_contract", {"request":scope | dict(text=PAY,party_role="tenant")})
        assert response.structured_content["error"] == "invalid_input"


def test_stdio():
    asyncio.run(exercise())
