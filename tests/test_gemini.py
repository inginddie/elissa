"""Gemini 3 through its OpenAI-compatible API: every tool call comes with a thought signature that must go back
unchanged with the call, or the next request of the same turn is refused with a 400 (issue #20). The fake server below
applies that rule; the real OpenAI SDK parses its streams."""
import asyncio
import json

import httpx
import openai
import pytest

from elissa.agent import Agent
from elissa.llm import Message, ToolCall
from elissa.llm.openai_provider import OpenAICompatProvider
from elissa.tools import ToolRegistry


def signed(value: str) -> dict:
    return {"google": {"thought_signature": value}}


def call(call_id, name, args="{}", signature=None, index=None) -> dict:
    tc = ({} if index is None else {"index": index}) | {"id": call_id, "type": "function", "function": {"name": name, "arguments": args}}
    return tc | ({"extra_content": signed(signature)} if signature else {})


class FakeGemini:
    """Replays scripted answers; like Gemini 3, refuses a turn whose steps come back without their signature."""

    def __init__(self, *script):
        self.script, self.requests = list(script), []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        messages = json.loads(request.content)["messages"]
        self.requests.append(messages)
        turn = max(i for i, m in enumerate(messages) if m["role"] == "user")
        for m in messages[turn:]:
            if m.get("tool_calls") and not m["tool_calls"][0].get("extra_content", {}).get("google"):
                return httpx.Response(400, json=[{"error": {"code": 400, "status": "INVALID_ARGUMENT", "message":
                                      "Function call is missing a thought_signature in functionCall parts."}}])
        deltas = self.script.pop(0)
        chunks = [{"id": "r", "object": "chat.completion.chunk", "created": 1, "model": "g",
                   "choices": [{"index": 0, "delta": {"role": "assistant", **d}}]} for d in deltas]
        chunks[-1]["choices"][0]["finish_reason"] = "tool_calls" if "tool_calls" in deltas[-1] else "stop"
        body = "".join(f"data: {json.dumps(c)}\n\n" for c in chunks) + "data: [DONE]\n\n"
        return httpx.Response(200, headers={"content-type": "text/event-stream"}, text=body)


def provider(server, provider_id="gemini") -> OpenAICompatProvider:
    p = OpenAICompatProvider(provider_id, "Google Gemini", "http://gemini.test/v1", "k", "gemini-3.5-flash-lite")
    p.client = openai.AsyncOpenAI(base_url="http://gemini.test/v1", api_key="k", max_retries=0,
                                  http_client=httpx.AsyncClient(transport=httpx.MockTransport(server)))
    return p


def run(server, *texts):
    opened = []
    reg = ToolRegistry()
    reg.add("abrir_app", "", "Abriendo…", lambda name: opened.append(name) or f"abrí {name}",
            {"name": {"type": "string"}}, ["name"])
    agent = Agent(lambda: {"name": "Elissa"}, lambda: provider(server), reg, lambda: 20000)

    async def emit(_):
        pass

    async def go():
        return [await agent.run_turn(t, emit) for t in texts]
    return asyncio.run(go()), opened


def test_the_signature_goes_back_with_each_call_of_the_turn():
    server = FakeGemini([{"tool_calls": [call("a", "abrir_app", '{"name": "notepad"}', "S1")]}],
                        [{"tool_calls": [call("b", "abrir_app", '{"name": "word"}', "S2")]}],
                        [{"content": "Listo."}], [{"content": "De nada."}])
    replies, opened = run(server, "Abre el Bloc de notas y Word", "gracias")
    assert replies == ["Listo.", "De nada."] and opened == ["notepad", "word"]
    sent = [m["tool_calls"][0] for m in server.requests[2] if m.get("tool_calls")]
    assert [c["extra_content"] for c in sent] == [signed("S1"), signed("S2")]


@pytest.mark.parametrize("indexes", [(0, 1), (None, None), (0, 0)])  # Gemini's stream may leave the index out
def test_parallel_calls_sign_only_the_first(indexes):
    server = FakeGemini([{"tool_calls": [call("a", "abrir_app", '{"name": "notepad"}', "S1", indexes[0])]},
                         {"tool_calls": [call("b", "abrir_app", '{"name": "word"}', None, indexes[1])]}],
                        [{"content": "Listo."}])
    _, opened = run(server, "Abre los dos")
    assert sorted(opened) == ["notepad", "word"]  # they run at the same time: either may finish first
    first, second = next(m for m in server.requests[1] if m.get("tool_calls"))["tool_calls"]
    results = {m["tool_call_id"]: m["content"] for m in server.requests[1] if m["role"] == "tool"}
    assert [first["id"], second["id"]] == list(results) == ["a", "b"]
    assert "notepad" in results["a"] and "word" in results["b"]
    assert first["extra_content"] == signed("S1") and "extra_content" not in second


def test_a_signature_never_reaches_another_provider():
    server = FakeGemini([{"tool_calls": [call("a", "abrir_app", '{"name": "x"}', "S1")]}])
    msg = asyncio.run(provider(server).stream("s", [Message("user", text="hola")], [], lambda _: asyncio.sleep(0)))
    assert "extra_content" in json.dumps(provider(server)._messages("s", [msg]))
    assert "extra_content" not in json.dumps(provider(server, "openai")._messages("s", [msg]))
    plain = Message("assistant", tool_calls=[ToolCall("c", "abrir_app", {})])
    assert "extra_content" not in json.dumps(provider(server)._messages("s", [plain]))


def test_ordinary_openai_streams_still_join_by_index():
    def piece(index, args, **first):
        return {"index": index, "function": {"arguments": args} | ({"name": "abrir_app"} if first else {})} | first
    server = FakeGemini([{"tool_calls": [piece(0, "", id="a")]}, {"tool_calls": [piece(0, '{"name": ')]},
                         {"tool_calls": [piece(0, '"word"}')]}, {"tool_calls": [piece(1, "{", id="b")]},
                         {"tool_calls": [piece(1, "}")]}])
    msg = asyncio.run(provider(server, "openai").stream("s", [Message("user", text="hola")], [], lambda _: asyncio.sleep(0)))
    assert msg.tool_calls == [ToolCall("a", "abrir_app", {"name": "word"}), ToolCall("b", "abrir_app", {})]
    assert msg.raw is None
