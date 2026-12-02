import hashlib
import hmac
import json
import os
import time
import unittest
from unittest.mock import Mock, patch

from werkzeug.test import EnvironBuilder
from werkzeug.wrappers import Request


SECRET = "synthetic-vertex-preview-signing-secret"
with patch.dict(os.environ, {"GCP_PROJECT": "fixture", "VERTEX_PREVIEW_SIGNING_SECRET": SECRET}):
    with patch("google.genai.Client"):
        from main import preview


class PreviewTest(unittest.TestCase):
    def test_requires_signature_and_calls_only_vertex_for_valid_requests(self):
        body = json.dumps({
            "contents": [{"role": "user", "parts": [{"text": "Synthetic question"}]}],
            "systemInstruction": {"parts": [{"text": "Synthetic instructions"}]},
            "generationConfig": {"responseSchema": {
                "type": "OBJECT", "properties": {"reply": {"type": "STRING"}}
            }},
        })
        stamp = str(int(time.time()))
        signature = hmac.new(SECRET.encode(), f"{stamp}.{body}".encode(), hashlib.sha256).hexdigest()
        headers = {"X-Preview-Timestamp": stamp, "X-Preview-Signature": signature}

        def post(data, request_headers=None):
            return preview(Request(EnvironBuilder(
                path="/preview", method="POST", data=data, content_type="application/json",
                headers=request_headers,
            ).get_environ()))

        with patch("main.client.models.generate_content", return_value=Mock(text='{"reply":"OK"}')) as generate:
            self.assertEqual(post(body)[1], 401)
            self.assertEqual(post(body + " ", headers)[1], 401)
            with patch("main.time.time", return_value=int(stamp) + 61):
                self.assertEqual(post(body, headers)[1], 401)
            generate.assert_not_called()
            payload, status, _ = post(body, headers)
            self.assertEqual(status, 200)
            self.assertEqual(payload["model"], "gemini-3.5-flash")
            generate.assert_called_once()
