"""Local VoiceStudio speech for saved diary pages."""
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
import wave


class VoiceError(Exception):
    pass


class LocalOnly(HTTPRedirectHandler):
    def redirect_request(self, *args):
        raise VoiceError("VoiceStudio redirected the local request. Check its API port.")


def voice_api(endpoint, payload=None, *, timeout=None):
    port = os.environ.get("OMNIVOICE_PORT") or "3900"
    if not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise VoiceError("Invalid OMNIVOICE_PORT.")
    headers = {"Content-Type": "application/json"}
    key = os.environ.get("OMNIVOICE_API_KEY")
    if key:
        headers["Authorization"] = "Bearer " + key
    data = json.dumps(payload).encode() if payload is not None else None
    path = endpoint if endpoint.startswith("/") else f"/v1/audio/{endpoint}"
    request = Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers)
    try:
        with build_opener(ProxyHandler({}), LocalOnly()).open(request, timeout=timeout or (900 if data else 4)) as response:
            if data and response.headers.get_content_type() != "audio/pcm":
                raise VoiceError("VoiceStudio returned an unexpected audio format.")
            return response.read()
    except HTTPError as error:
        if error.code in (401, 403):
            raise VoiceError("Check your VoiceStudio API key (OMNIVOICE_API_KEY).") from error
        raise VoiceError(f"VoiceStudio returned HTTP {error.code}. Check the selected voice and speech engine.") from error
    except (URLError, OSError, HTTPException) as error:
        raise VoiceError(f"Cannot reach VoiceStudio on port {port}. Open VoiceStudio and try again.") from error


def profiles():
    body = json.loads(voice_api("voices"))
    return [{"id": item["voice_id"], "name": item["name"]} for item in body["voices"]
            if item.get("type") == "profile"]


def chunks(text, limit=4096):
    """Prefer a sentence boundary when the page exceeds the speech API limit."""
    while len(text) > limit:
        ends = [m.end() for m in re.finditer(r'[.!?][”"\x27]?\s+|\n\n', text[:limit])]
        cut = ends[-1] if ends else text.rfind(" ", 0, limit)
        if cut <= 0:
            cut = limit
        yield text[:cut].rstrip()
        text = text[cut:].lstrip()
    if text:
        yield text


def narration_file(page, voice):
    if not isinstance(voice, str) or not voice.strip() or len(voice) > 200:
        raise ValueError("Choose a VoiceStudio voice.")
    text = json.loads(page.read_text(encoding="utf-8"))["chronicle"].strip()
    if not text:
        raise ValueError("The diary page is empty.")
    digest = hashlib.sha256(json.dumps([voice, text]).encode()).hexdigest()[:24]
    return page.with_suffix(f".narration.{digest}.wav"), text


def synthesize(page, voice, output, text):
    # VoiceStudio's PCM is always 24 kHz, signed 16-bit mono.
    with tempfile.NamedTemporaryFile(dir=page.parent, suffix=".wav.tmp", delete=False) as handle:
        temp = Path(handle.name)
    try:
        with wave.open(str(temp), "wb") as audio:
            audio.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            for part in chunks(text):
                pcm = voice_api("speech", {"model": "omnivoice", "voice": voice, "input": part,
                                           "language": "en", "response_format": "pcm"})
                if not pcm or len(pcm) % 2:
                    raise VoiceError("VoiceStudio returned incomplete audio.")
                audio.writeframesraw(pcm)
        if narration_file(page, voice)[0] != output:
            raise VoiceError("The page changed while generating speech. Please try again.")
        temp.replace(output)
    finally:
        temp.unlink(missing_ok=True)
