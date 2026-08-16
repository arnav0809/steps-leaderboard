"""Extract a step count from a fitness-app screenshot using GPT-4o-mini vision."""

import base64
import json
from dataclasses import dataclass

from openai import OpenAI, APIError, RateLimitError, AuthenticationError

MODEL = "gpt-4o-mini"

# The prompt is deliberately strict: fitness screenshots often show several
# numbers (calories, distance, heart rate, time). We force the model to pick
# only the number explicitly labeled as steps, and to admit failure instead
# of guessing.
SYSTEM_PROMPT = """\
You read step counts from screenshots of fitness apps (Apple Health, Google Fit,
Samsung Health, Fitbit, etc.).

Rules:
- Find the number explicitly labeled as steps ("steps", "Steps", "step count",
  a shoe/footprint icon, etc.). Screenshots often contain other numbers
  (calories, km, heart rate, minutes) - NEVER return those.
- If the image is not a step counter, is too blurry to read, or you cannot
  find a clearly-labeled step count, set steps to null and explain in notes.
- Respond ONLY with JSON: {"steps": <integer or null>,
  "confidence": "high"|"medium"|"low", "notes": "<short explanation>"}
"""


@dataclass
class ExtractionResult:
    steps: int | None
    confidence: str
    notes: str
    error: str | None = None  # user-facing error, set when the call itself failed

    @property
    def ok(self) -> bool:
        """True when we got a usable step count we're confident enough to save."""
        return (
            self.error is None
            and self.steps is not None
            and self.steps >= 0
            and self.confidence in ("high", "medium")
        )


def extract_steps(image_bytes: bytes, mime_type: str, api_key: str) -> ExtractionResult:
    """Send the screenshot to GPT-4o-mini and parse the structured response."""
    b64 = base64.b64encode(image_bytes).decode("utf-8")

    try:
        client = OpenAI(api_key=api_key)
        response = client.chat.completions.create(
            model=MODEL,
            response_format={"type": "json_object"},
            temperature=0,
            max_tokens=200,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": "What is the step count in this screenshot?"},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime_type};base64,{b64}"},
                        },
                    ],
                },
            ],
        )
    except AuthenticationError:
        return ExtractionResult(None, "low", "", error="OpenAI API key is invalid or missing.")
    except RateLimitError:
        return ExtractionResult(None, "low", "", error="OpenAI rate limit hit - wait a minute and try again.")
    except APIError as e:
        return ExtractionResult(None, "low", "", error=f"OpenAI API error: {e}")
    except Exception as e:  # network issues etc.
        return ExtractionResult(None, "low", "", error=f"Could not reach OpenAI: {e}")

    raw = response.choices[0].message.content or ""

    # Models occasionally wrap JSON in code fences or add stray text - be lenient.
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        start, end = raw.find("{"), raw.rfind("}")
        if start == -1 or end == -1:
            return ExtractionResult(None, "low", "", error="Model returned unreadable output. Please try again.")
        try:
            data = json.loads(raw[start : end + 1])
        except json.JSONDecodeError:
            return ExtractionResult(None, "low", "", error="Model returned malformed JSON. Please try again.")

    steps = data.get("steps")
    if isinstance(steps, str):
        # e.g. "12,345"
        digits = steps.replace(",", "").strip()
        steps = int(digits) if digits.isdigit() else None
    if isinstance(steps, float):
        steps = int(steps)
    if not isinstance(steps, int):
        steps = None

    confidence = str(data.get("confidence", "low")).lower()
    if confidence not in ("high", "medium", "low"):
        confidence = "low"

    return ExtractionResult(steps=steps, confidence=confidence, notes=str(data.get("notes", "")))
