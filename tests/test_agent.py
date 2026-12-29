"""Exercise the installed Harness request/config types without contacting a provider."""
import asyncio
from types import SimpleNamespace

from datapilot.agent import Analyst, CODE

def test_stream_contract(tmp_path, monkeypatch):
    import nexus_harness
    monkeypatch.setenv("OPENAI_API_KEY", "offline-test")
    monkeypatch.setenv("OPENAI_MODEL_NAME", "offline-model")
    events = []

    class Manager:
        def create_agent(self, config):
            assert config.name == "datapilot"
            return SimpleNamespace(agent_id="one")

        async def stream(self, agent_id, request):
            assert agent_id == "one"
            assert request.allowed_tools == []
            assert "amount" in str(request.messages)
            for part in ['{"code":', '"print(1)"}']:
                yield {"type":"token", "content":part}

        async def aclose(self):
            events.append(("close", True))

    monkeypatch.setattr(nexus_harness, "HarnessAgentManager", Manager)
    async def run():
        async with Analyst(tmp_path, lambda *args: events.append(args)) as agent:
            return await agent.ask(CODE, {"column":"amount"})
    assert asyncio.run(run()) == {"code":"print(1)"}
    assert [e[0] for e in events] == ["model","model","close"]
