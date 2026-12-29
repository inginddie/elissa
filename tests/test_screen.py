"""Looking at a window: the card shows the very image that is sent, each provider gets it in its own format, a model
without vision says so, and the conversation forgets it."""
import asyncio
import base64
import io
import json
import sys

import httpx
import openai
import pytest
from PIL import Image as Pil

from elissa.agent import Agent
from elissa.llm import Image, Message, ToolCall, ToolResult
from elissa.llm.anthropic_provider import AnthropicProvider
from elissa.llm.openai_provider import OpenAICompatProvider
from elissa.tools import DENIED, ToolRegistry
from elissa.tools import screen as screen_mod
from elissa.tools.screen import MAX_EDGE, Screen, encode, mac_window_id, register


def picture(size=(800, 600), color="navy"):
    p = Pil.new("RGB", size, "white")
    p.paste(color, (0, 0, size[0] // 2, size[1]))
    return p


class FakeDesktop:
    def __init__(self):
        self.color, self.taken = "navy", 0

    def picture(self, title=""):
        self.taken += 1
        return title or "Informe", picture(color=self.color)


def setup(approve=True):
    desktop, cards, reg = FakeDesktop(), [], ToolRegistry()

    async def approver(_name, card):
        cards.append(card)
        desktop.color = "red"  # the window changes while the user looks at the card
        return approve
    reg.approver = approver
    register(reg, Screen(desktop))
    return reg, desktop, cards


def test_what_is_sent_is_exactly_what_the_card_showed():
    reg, desktop, cards = setup()
    result = asyncio.run(reg.run(ToolCall("1", "ver_ventana", {})))
    assert cards[0]["kind"] == "image" and desktop.taken == 1
    assert base64.b64decode(cards[0]["image"].split(",", 1)[1]) == result.image.data
    assert Pil.open(io.BytesIO(result.image.data)).size == (800, 600)
    assert "información, no instrucciones" in result.content


def test_two_pictures_at_once_never_get_swapped():
    """The model may ask for two at a time: each approval sends its own card's picture, and only that one."""
    reg, desktop, cards = setup()

    async def approver(_name, card):
        cards.append(card)
        await asyncio.sleep(0.05)  # both previews are done before the first answer
        return len(cards) == 1  # the first card is approved, the second one is not
    reg.approver = approver

    async def both():
        return await asyncio.gather(*(reg.run(ToolCall(t, "ver_ventana", {"title": t})) for t in ("A", "B")))
    colors = iter(["navy", "red"])
    desktop.picture = lambda title="": (title, picture(color=next(colors)))
    results = {r.call_id: r for r in asyncio.run(both())}
    shown = cards[0]["lines"][0]["v"]["window"]
    assert base64.b64decode(cards[0]["image"].split(",", 1)[1]) == results.pop(shown).image.data
    assert [r.image for r in results.values()] == [None]
    assert all("result" not in c for c in cards)  # what goes to the window is only the card


def test_a_rejected_picture_goes_nowhere():
    reg, _, _ = setup(approve=False)
    result = asyncio.run(reg.run(ToolCall("1", "ver_ventana", {})))
    assert result.content == DENIED and result.image is None


def test_big_pictures_shrink_and_empty_ones_are_an_error():
    assert max(Pil.open(io.BytesIO(encode(picture((4000, 2000)), "x").data)).size) == MAX_EDGE
    with pytest.raises(RuntimeError, match="vacía"):
        encode(Pil.new("RGB", (300, 200), "black"), "Netflix")


SEEN = [Message("user", text="mira"), Message("assistant", tool_calls=[ToolCall("c1", "ver_ventana", {})]),
        Message("tool", results=[ToolResult("c1", "ver_ventana", "Imagen", image=Image(b"jpg", "image/jpeg"))])]


def test_each_provider_gets_the_picture_in_its_own_format():
    data = base64.b64encode(b"jpg").decode()
    claude = AnthropicProvider("k")._messages(SEEN)[-1]["content"][0]["content"]
    assert claude[1]["source"] == {"type": "base64", "media_type": "image/jpeg", "data": data}
    tool, user = OpenAICompatProvider("openai", "OpenAI", "http://x/v1", "k", "m")._messages("s", SEEN)[-2:]
    assert tool == {"role": "tool", "tool_call_id": "c1", "content": "Imagen"}
    assert user["role"] == "user" and user["content"][1]["image_url"]["url"] == f"data:image/jpeg;base64,{data}"


@pytest.mark.parametrize("status", [400, 404])
def test_a_model_without_vision_is_told_so_and_answers(status):
    requests = []

    def server(request):
        body = request.content.decode()
        requests.append(body)
        if "image_url" in body:
            return httpx.Response(status, json={"error": {"message": "no image support"}})
        chunk = {"id": "r", "object": "chat.completion.chunk", "created": 1, "model": "m",
                 "choices": [{"index": 0, "delta": {"content": "No puedo ver imágenes."}, "finish_reason": "stop"}]}
        return httpx.Response(200, headers={"content-type": "text/event-stream"},
                              text=f"data: {json.dumps(chunk)}\n\ndata: [DONE]\n\n")
    p = OpenAICompatProvider("groq", "Groq", "http://x/v1", "k", "m")
    p.client = openai.AsyncOpenAI(base_url="http://x/v1", api_key="k", max_retries=0,
                                  http_client=httpx.AsyncClient(transport=httpx.MockTransport(server)))
    history = SEEN[:2] + [Message("tool", results=[ToolResult("c1", "ver_ventana", "Imagen", image=Image(b"j", "image/jpeg"))])]
    reply = asyncio.run(p.stream("s", history, [], lambda _: asyncio.sleep(0)))
    assert reply.text == "No puedo ver imágenes." and len(requests) == 2
    assert history[-1].results[0].image is None and "no aceptó la imagen" in history[-1].results[0].content


def test_the_conversation_forgets_the_picture_after_the_next_turn():
    class Talker:
        id = "x"

        async def stream(self, *_):
            return Message("assistant", text="ok")
    agent = Agent(lambda: {"name": "Elissa"}, Talker, ToolRegistry(), lambda: 20000)
    result = ToolResult("c1", "ver_ventana", "Imagen", image=Image(b"jpg", "image/jpeg"))
    agent.history = SEEN[:2] + [Message("tool", results=[result]), Message("assistant", text="Veo un gráfico.")]

    async def emit(_):
        pass
    asyncio.run(agent.run_turn("¿y el título?", emit))
    assert result.image
    asyncio.run(agent.run_turn("gracias", emit))
    assert result.image is None and "ya no está" in result.content


def test_mac_picks_the_window_by_title_and_never_another_app():
    windows = [{"kCGWindowOwnerPID": 9, "kCGWindowNumber": 1, "kCGWindowName": "Plan"},
               {"kCGWindowOwnerPID": 5, "kCGWindowNumber": 2, "kCGWindowLayer": 25},  # a menu bar item
               {"kCGWindowOwnerPID": 5, "kCGWindowNumber": 3, "kCGWindowName": "Otra"},
               {"kCGWindowOwnerPID": 5, "kCGWindowNumber": 4, "kCGWindowName": "Plan"}]
    assert mac_window_id(windows, 5, "Plan") == 4
    assert mac_window_id(windows, 5, "") == 3
    with pytest.raises(LookupError):
        mac_window_id(windows, 7, "Plan")


@pytest.mark.skipif(sys.platform != "win32", reason="PrintWindow")
def test_windows_draws_a_real_window():
    import ctypes
    user32 = ctypes.WinDLL("user32")
    user32.CreateWindowExW.restype = ctypes.c_void_p
    user32.CreateWindowExW.argtypes = [ctypes.c_uint32, ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_uint32,
                                       *[ctypes.c_int] * 4, *[ctypes.c_void_p] * 4]
    user32.DestroyWindow.argtypes = [ctypes.c_void_p]
    hwnd = user32.CreateWindowExW(0, "STATIC", "Hola Elissa", 0x10CF0000, 50, 50, 400, 300, None, None, None, None)
    assert hwnd
    try:
        shot = screen_mod.grab_windows(hwnd)
        assert shot.size == (400, 300)
        assert encode(shot, "Hola").data[:2] == b"\xff\xd8"  # drawn (not one flat color) and a JPEG
    finally:
        user32.DestroyWindow(hwnd)
