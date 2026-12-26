"""A stand-in for Sarvam: a real server on this computer that takes the same requests and speaks the same live protocol.

The app talks to it through Sarvam's own library, so everything between the two is really exercised. It notes all that
arrives, and a test can make it refuse, wait, repeat itself or drop the line. Its answers are made up.
"""
import asyncio
import base64
import json
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import suppress

import uvicorn
from sarvamai.environment import SarvamAIEnvironment
from starlette.applications import Starlette
from starlette.responses import JSONResponse, Response
from starlette.routing import Route, WebSocketRoute
from starlette.websockets import WebSocketDisconnect

from audio import tone
from sarvam import Practice

OX = Practice.WORD["te-IN"]
TIRED = {"error": {"message": "stand-in: no", "code": "x"}}


class StandIn:
    def __init__(self):
        self.asked = []  # (path, fields, seconds of sound) of every request that arrived, refused ones too
        self.trouble = defaultdict(deque)  # path: what happens to the next requests. A status, "drop", or seconds to wait
        self.sentences = deque()  # what is said next on a live line
        self.lines = []  # live connections, each {"sound": seconds, "sent": number of sentences, "over": bool, ...}
        self.refuse = deque()  # statuses for the next live connections. None lets one in
        self.cut_after = None  # seconds of sound after which a live line is dropped without a word
        self.twice = self.deaf = False  # send every sentence twice; take sound and never answer
        self.usage = {"prompt_tokens": 400, "completion_tokens": 40, "total_tokens": 440}

    # ---- Starting and stopping ----

    def __enter__(self):
        routes = [Route("/{path:path}", self.http, methods=["POST"]), WebSocketRoute("/speech-to-text-realtime/ws", self.live)]
        self.server = uvicorn.Server(uvicorn.Config(Starlette(routes=routes), host="127.0.0.1", port=0, log_level="critical", timeout_graceful_shutdown=1))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.005)
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.environment = SarvamAIEnvironment(base=f"http://127.0.0.1:{port}", creative=f"http://127.0.0.1:{port}", production=f"ws://127.0.0.1:{port}")
        return self

    def __exit__(self, *_):
        self.server.should_exit = True
        self.thread.join(5)

    def count(self, path=""):
        return sum(1 for p, *_ in self.asked if path in p)

    # ---- Requests ----

    async def http(self, request):
        path, seconds = request.url.path, None
        if "form" in request.headers.get("content-type", ""):
            form = await request.form()
            fields = {k: v for k, v in form.items() if isinstance(v, str)}
            seconds = (len(await form["file"].read()) - 44) / 32000
        else:
            fields = await request.json()
        self.asked.append((path, fields, seconds))
        what = self.trouble[path].popleft() if self.trouble[path] else None
        if isinstance(what, float):
            await asyncio.sleep(what)
        elif what == "drop":
            return Response(b"{", headers={"content-length": "999"})  # the answer breaks off, and so does the connection
        elif what:
            return JSONResponse(TIRED, status_code=what)
        return JSONResponse({"request_id": f"r{len(self.asked)}"} | self.answer(path, fields, seconds))

    def answer(self, path, fields, seconds):
        if path == "/speech-to-text":
            english, language = fields["mode"] == "translate", fields["language_code"]
            text = (Practice.ENGLISH if english else Practice.STORY[language])[int(seconds) % len(Practice.STORY[language])]
            each = seconds / len(text.split())
            return {"transcript": text, "language_code": language} | ({} if english else {"words": [
                {"text": w, "start": round(i * each, 2), "end": round((i + 1) * each, 2)} for i, w in enumerate(text.split())]})
        if path == "/text-to-speech":
            return {"audios": [base64.b64encode(tone(0.5)).decode()]}
        if path == "/translate":
            return {"translated_text": Practice.PROMPT["te-IN"], "source_language_code": "en-IN"}
        if path == "/transliterate":
            return {"transliterated_text": "edlabandi", "source_language_code": "te-IN"}
        assert path.endswith("/chat/completions"), path
        return {"id": "c", "object": "chat.completion", "created": 1, "model": fields["model"], "usage": self.usage, "choices": [
            {"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": self.chat(fields)}}]}

    def chat(self, fields):
        system, user = (m["content"] for m in fields["messages"])
        kind = ((fields.get("response_format") or {}).get("json_schema") or {}).get("name")
        if not kind:
            return ("It rained so hard that the groom's party arrived by bullock cart." if "grandparent says on the phone" in system
                    else Practice.MEANING["te-IN"] if "dictionary entry" in system else Practice.PROMPT["te-IN"])
        lines = dict(re.findall(r"^(\d+)\. (.*)$", user, re.M))
        return json.dumps({
            "story_card": {"title": "The bullock cart", "topics": ["wedding"], "follow_ups": ["Who drove it?"]},
            "rare_words": {"words": [{"word": OX, "line": int(n), "guess": "A cart"} for n, line in lines.items() if OX in line][:1]},
            "meaning": {"explained": True, "meaning": "A cart that is pulled by oxen"},
            "spellings": {"words": [OX], "sentence": (re.findall(r"Their sentence: (.*)", user) or [""])[0]},
            "call_question": {"line": 0, "quote": " ".join(lines.get("0", "x").split()[:3]), "question": "Who drove the cart?"},
        }[kind], ensure_ascii=False)

    # ---- The live line ----

    async def live(self, socket):
        if self.refuse and (status := self.refuse.popleft()):
            self.lines.append({"refused": status, "sound": 0, "over": True, "sent": 0})
            return await socket.send_denial_response(JSONResponse(TIRED, status_code=status))
        await socket.accept()
        line = {"sound": 0.0, "bytes": 0, "sent": 0, "over": False, "largest": 0, "terms": json.loads(socket.query_params.get("keyterms", "[]"))}
        self.lines.append(line)
        began, stopped = None, 0.0

        async def finish():
            nonlocal began
            text, start, length = self.sentences.popleft() if self.sentences else "మాట.", began, stopped - began
            words = text.split()
            said = {"event": "transcript.final", "utterance_idx": line["sent"], "text": text, "start_s": start, "end_s": stopped, "language": "te-IN", "words": [
                {"text": w, "start": start + length * i / len(words), "end": start + length * (i + 1) / len(words)} for i, w in enumerate(words)]}
            line["sent"], began = line["sent"] + 1, None
            for _ in range(2 if self.twice else 1):
                await socket.send_text(json.dumps(said, ensure_ascii=False))

        with suppress(WebSocketDisconnect, RuntimeError):
            await socket.send_text(json.dumps({"event": "session.begin", "request_id": "live", "config": {"model": "saaras:v4"}}))
            while True:
                message = json.loads(await socket.receive_text())
                if message["event"] == "end":
                    if began is not None and not self.deaf:
                        await finish()
                    await socket.send_text(json.dumps({"event": "session.end", "request_id": "live", "total_utterances": line["sent"], "audio_duration_s": line["sound"]}))
                    continue  # the app closes the line, as Sarvam asks it to
                pcm = base64.b64decode(message["audio"])
                line["largest"] = max(line["largest"], len(pcm))
                for i in range(0, len(pcm), 3200):
                    piece = pcm[i:i + 3200]
                    if any(piece[:200]) and began is None:
                        began = line["sound"]
                    line["bytes"] += len(piece)
                    line["sound"] = line["bytes"] / 32000
                    if any(piece[:200]):
                        stopped = line["sound"]
                    elif began is not None and line["sound"] - stopped > 0.69 and not self.deaf:
                        await finish()
                if self.cut_after is not None and line["sound"] >= self.cut_after:
                    await socket.close(1011)
                    break
        line["over"] = True
