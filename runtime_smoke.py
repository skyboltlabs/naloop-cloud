"""Verify the deployed image and runtime identity without sending WhatsApp messages."""

import json

from main import ESCALATION_SCHEMA, GEMINI_MODEL, gemini


def main():
    config = ESCALATION_SCHEMA.model_copy(
        update={"system_instruction": "This is a synthetic connectivity check."}
    )
    chat = gemini.chats.create(model=GEMINI_MODEL, config=config, history=[])
    response = chat.send_message(
        'Set reply to "OK", and set needs_human and lead_captured to false.'
    )
    result = json.loads(response.text)
    if (
        result.get("reply") != "OK"
        or result.get("needs_human") is not False
        or result.get("lead_captured") is not False
    ):
        raise RuntimeError("Unexpected structured Gemini test response")
    print("Cloud Run runtime Gemini smoke passed")


if __name__ == "__main__":
    main()
