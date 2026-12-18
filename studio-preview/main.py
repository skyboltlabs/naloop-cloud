"""Signed, inference-only frontend preview API."""

import hashlib
import hmac
import json
import os
import re
import time

import functions_framework
from google import genai
from google.genai.types import GenerateContentConfig, HttpOptions


SECRET = os.environ.get("VERTEX_PREVIEW_SIGNING_SECRET", "")
MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash")
LOCATION = os.environ.get("GEMINI_LOCATION", "us")
ENDPOINT = f"https://aiplatform.{LOCATION}.rep.googleapis.com" if LOCATION in ("us", "eu") else None
MAX_BYTES = 262_144
client = genai.Client(
    vertexai=True, project=os.environ["GCP_PROJECT"], location=LOCATION,
    http_options=HttpOptions(api_version="v1", base_url=ENDPOINT, timeout=18_000),
)


@functions_framework.http
def preview(request):
    if request.path != "/preview":
        return "", 404
    if request.method != "POST":
        return "", 405
    if len(SECRET) < 32:
        return "", 503
    timestamp = request.headers.get("X-Preview-Timestamp", "")
    signature = request.headers.get("X-Preview-Signature", "")
    if not re.fullmatch(r"[0-9]{10}", timestamp) or abs(time.time() - int(timestamp)) > 60:
        return "", 401
    if not re.fullmatch(r"[a-f0-9]{64}", signature):
        return "", 401
    if request.content_length is not None and request.content_length > MAX_BYTES:
        return "", 413
    raw = request.stream.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        return "", 413
    expected = hmac.new(SECRET.encode(), timestamp.encode() + b"." + raw, hashlib.sha256).hexdigest()
    if not hmac.compare_digest(expected, signature):
        return "", 401
    try:
        data = json.loads(raw)
        contents = data["contents"]
        system = data["systemInstruction"]["parts"][0]["text"]
        generation = data["generationConfig"]
        schema = generation["responseSchema"]
        temperature = generation.get("temperature", 0.2)
        if type(temperature) not in (int, float) or not 0 <= temperature <= 0.7:
            return "", 422
        if not isinstance(contents, list) or not 1 <= len(contents) <= 9 or not isinstance(system, str):
            return "", 422
        config = GenerateContentConfig(
            system_instruction=system, response_mime_type="application/json",
            response_schema=schema, temperature=temperature, max_output_tokens=3000,
        )
    except (KeyError, IndexError, TypeError, ValueError, RecursionError):
        return "", 422
    try:
        response = client.models.generate_content(model=MODEL, contents=contents, config=config)
        if not response.text:
            return "", 503
        return {
            "model": MODEL,
            "candidates": [{"content": {"parts": [{"text": response.text}]}}],
        }, 200, {"Cache-Control": "no-store"}
    except Exception as exc:
        print(f"Vertex preview failed: {type(exc).__name__}")
        return "", 503
