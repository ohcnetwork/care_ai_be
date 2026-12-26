"""Client of Medispeak's Responses API.

Medispeak picks the model, holds the AI provider's key and does the metering.
Nothing of the conversation is stored there.
"""

import requests

from care_ai_widgets.settings import plugin_settings


class MedispeakError(Exception):
    """Medispeak gave no answer. `code` names the reason; neither quotes the conversation."""

    def __init__(self, code: str, message: str):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message


class MedispeakSession:
    def __init__(self, timeout: float):
        self._path = f"/scribe_sessions/{_post('/scribe_sessions', {'mode': 'responses'}, 'id', timeout)}/responses"

    def respond(self, *, instructions: str, tools: list[dict], items: list[dict], timeout: float) -> list[dict]:
        """The model's next step: function calls to carry out, or a message."""
        body = {"instructions": instructions, "tools": tools, "items": items}
        return _post(self._path, body, "output", timeout)


def _post(path: str, body: dict, field: str, timeout: float):
    """The one field of the answer that is of use."""
    try:
        response = requests.post(
            plugin_settings.MEDISPEAK_BASE_URL.rstrip("/") + path,
            json=body,
            headers={"Authorization": f"Bearer {plugin_settings.MEDISPEAK_API_KEY}"},
            timeout=timeout,
        )
    except requests.Timeout as exc:
        raise MedispeakError("timeout", "Medispeak took too long to answer") from exc
    except requests.RequestException as exc:
        raise MedispeakError("unreachable", "Medispeak could not be reached") from exc
    try:
        if response.ok:
            return response.json()[field]
        error = response.json()["error"]
        code, message = error["code"], error["message"]
    except (ValueError, KeyError, TypeError):
        code, message = "unexpected", f"Medispeak answered with status {response.status_code}"
    raise MedispeakError(code, message)
