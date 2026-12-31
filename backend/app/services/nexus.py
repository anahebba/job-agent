"""
The only file that knows AI Nexus. The app names a job and sends the inputs.
Nexus chooses the prompt and the model, and checks the budget.
"""
import json
import logging
import re

import httpx
from pydantic import BaseModel, ValidationError

from app.config import settings

log = logging.getLogger(__name__)

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(\.[\w-]+)+")
PHONE = re.compile(r"(?<![\w/.-])\+?\d(?:[\s().-]?\d){9,13}(?![\w/-])")


class NexusProblem(Exception):
    """The message is safe to show to the user."""


def enabled() -> bool:
    return bool(settings.nexus_api_key)


def without_contact_details(text: str) -> str:
    """The AI does not need the email or phone number of a resume, so they never leave this app."""
    return PHONE.sub("[phone]", EMAIL.sub("[email]", text))


def execute(use_case: str, inputs: dict[str, str], client: httpx.Client | None = None) -> str:
    own = client is None
    # Nexus itself needs up to 60 seconds when it has to ask its backup
    client = client or httpx.Client(timeout=70)
    try:
        response = client.post(
            f"{settings.nexus_base_url}/v1/use-cases/{use_case}/execute",
            headers={"X-API-Key": settings.nexus_api_key},
            json={"inputs": inputs},
        )
    except httpx.HTTPError as exc:
        raise NexusProblem("AI Nexus does not answer. Is it running?") from exc
    finally:
        if own:
            client.close()

    try:
        data = response.json()
    except ValueError as exc:
        raise NexusProblem(f"AI Nexus answered with status {response.status_code}") from exc
    if response.status_code != 200:
        raise NexusProblem(data.get("message") or f"AI Nexus answered with status {response.status_code}")
    if data.get("truncated") or not data.get("output"):
        raise NexusProblem("The AI answer was not complete")
    return data["output"]


def execute_as[T: BaseModel](use_case: str, inputs: dict[str, str], shape: type[T]) -> T:
    """Asks for JSON and checks it. Text with the wrong shape is refused."""
    output = execute(use_case, inputs)
    # Some models put ```json around the answer
    start, end = output.find("{"), output.rfind("}")
    try:
        return shape.model_validate(json.loads(output[start:end + 1]))
    except (ValueError, ValidationError) as exc:
        log.warning("Nexus answer for %s had the wrong shape", use_case)
        raise NexusProblem("The AI answer could not be used") from exc
