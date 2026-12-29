"""Gemini over plain HTTPS. Check your key and model first:  python gemini.py"""
import json
import os
import time
import urllib.error
import urllib.request

BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiError(RuntimeError):
    def __init__(self, message, code=0):
        super().__init__(message)
        self.code = code


class Gemini:
    """fallbacks: other models to try when one is overloaded, too slow or out of quota.
    The evaluation leaves it empty, so its results always come from one model."""

    def __init__(self, key=None, model=None, fallbacks=(), timeout=40):
        self.key = key or os.environ.get("GEMINI_API_KEY", "")
        self.model = model or os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
        self.fallbacks, self.timeout = [m for m in fallbacks if m != self.model], timeout
        self.low_thinking = True             # quicker; switched off if a model refuses it
        if not self.key:
            raise RuntimeError("GEMINI_API_KEY is not set")

    def _request(self, path, body=None, tries=2):
        req = urllib.request.Request(f"{BASE}/{path}", data=json.dumps(body).encode() if body else None,
                                     headers={"x-goog-api-key": self.key, "Content-Type": "application/json"})
        for attempt in range(1, tries + 1):
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                detail = " ".join(e.read().decode(errors="replace").split())[:300]
                error = GeminiError(f"Gemini error {e.code}: {detail}", e.code)
                if e.code not in (429, 500, 502, 503, 504):
                    raise error from None
            except (TimeoutError, urllib.error.URLError, ConnectionError) as e:
                error = GeminiError(f"Gemini did not answer in {self.timeout} s ({type(e).__name__})", 504)
            if attempt < tries:
                time.sleep(4)
        raise error

    def models(self):
        found = self._request("models?pageSize=200").get("models", [])
        return [m["name"].split("/")[1] for m in found if "generateContent" in m.get("supportedGenerationMethods", [])]

    def __call__(self, system, contents, schemas):
        body = {"systemInstruction": {"parts": [{"text": system}]}, "contents": contents,
                "tools": [{"functionDeclarations": schemas}],
                "toolConfig": {"functionCallingConfig": {"mode": "ANY"}}}
        while True:
            if self.low_thinking:
                body["generationConfig"] = {"thinkingConfig": {"thinkingLevel": "low"}}
            else:
                body.pop("generationConfig", None)
            try:
                data = self._request(f"models/{self.model}:generateContent", body)
                break
            except GeminiError as e:
                if e.code == 400 and self.low_thinking and "think" in str(e).lower():
                    self.low_thinking = False
                elif e.code in (404, 429, 500, 502, 503, 504) and self.fallbacks:
                    self.model = self.fallbacks.pop(0)       # stays on the model that works
                else:
                    raise
        candidates = data.get("candidates") or [{}]
        if not candidates[0].get("content", {}).get("parts"):
            raise GeminiError(f"Empty answer from Gemini: {candidates[0].get('finishReason', 'no reason given')}")
        return candidates[0]["content"]


if __name__ == "__main__":
    from tools import SCHEMAS
    g = Gemini()
    names = g.models()
    print("Key works. Flash models you can use:", [n for n in names if "flash" in n])
    print("Testing tool calling with", g.model)
    m = g("Use the tools.", [{"role": "user", "parts": [{"text": "Show alert A003."}]}], SCHEMAS)
    print("Tool chosen:", [p["functionCall"] for p in m["parts"] if "functionCall" in p])
