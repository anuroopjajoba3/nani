"""Works out what each request to Sarvam costs before it leaves, stops at a limit, and keeps what came back.

It sits underneath Sarvam's own SDK, so it sees exactly what the app sends, repeats included. It counts across runs,
because it reads its own file first. Your key travels in a header, and nothing that is sent in a header is written down.
"""
import base64
import json
import math
import os
import re
import threading
import time
from datetime import datetime, timezone

import httpx
from sarvamai import SarvamAI

from experiment.run import seconds_of, sha
from sarvam import RUPEES_A_MINUTE, Sarvam

GST = 1.18
# Sarvam's other published prices, in rupees before GST. Checked on 2026-12-25.
A_THOUSAND_LETTERS = {"bulbul:v4-flash": 2.0, "bulbul:v3": 3.0, "/translate": 2.0, "/transliterate": 2.0}
A_MILLION_TOKENS = {"in": 10.0, "out": 25.0}


class OverLimit(BaseException):
    """Stops everything. It is not an ordinary error, so code that tries again after an error cannot catch it."""


def unpack(request):
    """The fields of a request, and the recording in it if there is one."""
    body, kind = request.read(), request.headers.get("content-type", "")
    if "boundary=" not in kind:
        return json.loads(body or b"{}"), None
    fields, audio = {}, None
    for part in body.split(b"--" + kind.split("boundary=")[1].encode())[1:-1]:
        head, _, value = part.partition(b"\r\n\r\n")
        name, value = re.search(rb'name="([^"]+)"', head)[1].decode(), value[:-2]
        if b"filename=" in head:
            audio = value
        else:
            fields[name] = value.decode()
    return fields, audio


def price(path, fields, audio):
    """What a request can cost at most, in rupees before GST, and what was counted. Unknown requests are refused."""
    if audio is not None and path in ("/speech-to-text", "/v2/dictate"):
        seconds = seconds_of(audio)
        rate = RUPEES_A_MINUTE["dictate-v1" if path == "/v2/dictate" else fields["model"]]
        return math.ceil(seconds) / 60 * rate, {"seconds": round(seconds, 2)}
    if path == "/text-to-speech":
        return len(fields["text"]) * A_THOUSAND_LETTERS[fields["model"]] / 1000, {"letters": len(fields["text"])}
    if path in ("/translate", "/transliterate"):
        return len(fields["input"]) * A_THOUSAND_LETTERS[path] / 1000, {"letters": len(fields["input"])}
    if path.endswith("/chat/completions") and fields["model"] == "sarvam-105b-conversations":
        tokens = len(json.dumps(fields, ensure_ascii=False)) / 2  # one for two letters. In 90 real requests it was one for five
        return (tokens * A_MILLION_TOKENS["in"] + fields["max_tokens"] * A_MILLION_TOKENS["out"]) / 1e6, {}
    raise OverLimit(f"The price of {path} is not known, so it was not sent.")


class Meter(httpx.BaseTransport):
    def __init__(self, path, limit, inner=None):
        """limit is in rupees, GST included."""
        self.path, self.limit, self.inner, self.lock = path, limit, inner or httpx.HTTPTransport(), threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.calls = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []
        self.reserved, self.stage, self.stopped = 0.0, None, False
        self.reuse, self.reused, self.same_sound = False, 0, {}  # same_sound: files that differ only in their header

    @property
    def spent(self):
        """Rupees with GST, counting refused requests too, because only the dashboard shows whether those were charged."""
        return sum(c["at_most"] for c in self.calls) * GST

    @property
    def answered(self):
        """Rupees before GST for the requests that Sarvam answered."""
        return sum(c["rupees"] for c in self.calls)

    def earlier(self, path, asked):
        """What Sarvam already answered to exactly this request. Speech is not kept, so it is always asked for again."""
        same = lambda fields: {k: self.same_sound.get(v, v) if k == "audio" else v for k, v in fields.items()
                               if k not in ("max_tokens", "seconds")}
        for call in self.calls if path != "/text-to-speech" else ():
            if call["path"] == path and call["status"] == 200 and same(call["asked"]) == same(asked):
                if "choices" not in call["answer"] or call["answer"]["choices"][0]["finish_reason"] == "stop":
                    return call

    def handle_request(self, request):
        path, (fields, audio) = request.url.path, unpack(request)
        most, counted = price(path, fields, audio)
        asked = fields | ({"audio": sha(audio), **counted} if audio is not None else {})
        if self.reuse and (known := self.earlier(path, asked)):
            time.sleep(known["ms"] / 1000)  # it takes as long as it did, so waiting times stay true
            self.reused += 1
            return httpx.Response(200, json=known["answer"])
        with self.lock:
            if self.spent + (self.reserved + most) * GST > self.limit:
                self.stopped = True
                raise OverLimit(f"Stopped before passing ₹{self.limit:.2f}. Spent so far: ₹{self.spent:.2f} with GST.")
            self.reserved += most
        call = {"at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"), "stage": self.stage, "path": path,
                "asked": asked}
        started = time.perf_counter()
        try:
            response = self.inner.handle_request(request)
            response.read()
        except Exception as e:
            self.keep(call | {"status": None, "error": repr(e), "at_most": most, "rupees": 0.0}, most)
            raise
        call |= {"status": response.status_code, "ms": round((time.perf_counter() - started) * 1000),
                 "headers": {k: v for k, v in response.headers.items() if k != "set-cookie"}}
        try:
            answer = response.json()
        except ValueError:
            answer = response.text[:500]
        ok = response.status_code < 400
        if ok and path.endswith("/chat/completions"):  # Sarvam says how many tokens it counted
            used = answer["usage"]
            counted = {"tokens_in": used["prompt_tokens"], "tokens_out": used["completion_tokens"], "by": "Sarvam"}
            cost = (counted["tokens_in"] * A_MILLION_TOKENS["in"] + counted["tokens_out"] * A_MILLION_TOKENS["out"]) / 1e6
        else:
            cost = most
        if ok and path == "/text-to-speech":  # keep how long the speech is, not the speech itself
            answer = answer | {"audios": [{"seconds": round(seconds_of(base64.b64decode(a)), 2)} for a in answer["audios"]]}
        self.keep(call | {"answer": answer, "counted": counted, "at_most": cost, "rupees": cost if ok else 0.0}, most)
        return response

    def keep(self, call, reserved):
        with self.lock:
            self.reserved -= reserved
            self.calls.append(call)
            with open(os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600), "a", encoding="utf-8") as f:
                f.write(json.dumps(call, ensure_ascii=False) + "\n")


def metered(key, meter):
    """The app's own Sarvam client, with every request going through the meter."""
    ai = Sarvam(key)
    ai.client = SarvamAI(api_subscription_key=key, httpx_client=httpx.Client(transport=meter, timeout=60))
    return ai
