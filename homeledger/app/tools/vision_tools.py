"""
Vision analysis for homeowner-submitted evidence photos.

Unlike everything in real_data_tools.py, this doesn't call a third-party
API -- it's a real (billed) Claude vision call, made directly from the
"Mark Addressed" route rather than through an agent's tool loop, since
it's a one-shot "read this photo" task, not a multi-step decision.

Confidence note: a photo being machine-read does not make it "verified"
evidence in this app's sense (see Equipment.confidence / ConfidenceLevel).
"Verified" means a professional inspection or manufacturer spec lookup --
this is still a homeowner-submitted photo, just read more reliably than a
free-text self-report. Callers must not upgrade confidence based on this
alone.
"""

import base64
import logging

from app.claude_client import create_message

logger = logging.getLogger(__name__)

_EXTENSION_TO_MEDIA_TYPE = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
    ".webp": "image/webp",
    ".gif": "image/gif",
}

_SYSTEM_PROMPT = (
    "You are analyzing a homeowner-submitted photo for HomeLedger, a home-management platform. "
    "Report only what you can actually observe in the photo -- do not guess or infer beyond what's "
    "visible. Most photos will not show a spec plate or label at all; that's expected, not a failure."
)

_ANALYSIS_TOOL = {
    "name": "report_photo_analysis",
    "description": "Report what this photo shows, structured for the home-management ledger.",
    "input_schema": {
        "type": "object",
        "properties": {
            "description": {
                "type": "string",
                "description": "Plain-language description of what the photo shows, relevant to the equipment/flag context.",
            },
            "manufacturer": {
                "type": "string",
                "description": "Manufacturer name, ONLY if clearly legible on a spec plate/label in the photo. Omit otherwise -- never guess.",
            },
            "model": {
                "type": "string",
                "description": "Model number, ONLY if clearly legible in the photo. Omit otherwise -- never guess.",
            },
            "serial_number": {
                "type": "string",
                "description": "Serial number, ONLY if clearly legible in the photo. Omit otherwise -- never guess.",
            },
        },
        "required": ["description"],
    },
}


def analyze_evidence_photo(
    image_bytes: bytes, file_extension: str, equipment_name: str, equipment_category: str, context: str
) -> dict:
    """Analyzes a homeowner-submitted photo of a piece of equipment. `context` is a
    short free-text phrase describing why the photo was submitted (e.g. "as evidence
    toward resolving a HomeLedger flag titled 'X'" or "while adding it to their
    HomeLedger equipment inventory") -- callers each have a different reason to be
    calling this, but the vision prompt and extraction schema are identical either way.
    Returns {"description", "manufacturer", "model", "serial_number",
    "analysis_succeeded"} -- the three extracted fields are None when not present in
    the photo (a real, common outcome, not a failure) or when analysis_succeeded is
    False (the API call itself failed -- missing key, no credits, rate limit, etc.).
    Never raises; callers should fall back to today's non-analyzed behavior on
    analysis_succeeded=False."""
    media_type = _EXTENSION_TO_MEDIA_TYPE.get(file_extension.lower())
    if media_type is None:
        logger.warning("analyze_evidence_photo: unsupported file extension %r", file_extension)
        return {"description": None, "manufacturer": None, "model": None, "serial_number": None, "analysis_succeeded": False}

    image_b64 = base64.standard_b64encode(image_bytes).decode("ascii")
    messages = [
        {
            "role": "user",
            "content": [
                {"type": "image", "source": {"type": "base64", "media_type": media_type, "data": image_b64}},
                {
                    "type": "text",
                    "text": (
                        f"This photo was submitted by a homeowner {context} on their {equipment_category} "
                        f"('{equipment_name}'). Describe what it shows, and extract manufacturer/model/serial "
                        "number only if clearly visible on a label or spec plate."
                    ),
                },
            ],
        }
    ]

    try:
        response = create_message(
            system=_SYSTEM_PROMPT,
            messages=messages,
            tools=[_ANALYSIS_TOOL],
            tool_choice={"type": "tool", "name": "report_photo_analysis"},
            max_tokens=500,
        )
    except RuntimeError as exc:
        logger.warning("analyze_evidence_photo: Claude vision call failed: %s", exc)
        return {"description": None, "manufacturer": None, "model": None, "serial_number": None, "analysis_succeeded": False}

    tool_use = next((block for block in response.content if block.type == "tool_use"), None)
    if tool_use is None:
        logger.warning("analyze_evidence_photo: no tool_use block in response despite forced tool_choice")
        return {"description": None, "manufacturer": None, "model": None, "serial_number": None, "analysis_succeeded": False}

    result = tool_use.input
    return {
        "description": result.get("description"),
        "manufacturer": result.get("manufacturer"),
        "model": result.get("model"),
        "serial_number": result.get("serial_number"),
        "analysis_succeeded": True,
    }
