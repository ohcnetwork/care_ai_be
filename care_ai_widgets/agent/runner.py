import json
import time
from dataclasses import dataclass
from typing import Any

from django.utils import timezone

from care_ai_widgets.agent.records import fit, to_text, without
from care_ai_widgets.agent.schema import find_problem
from care_ai_widgets.agent.tools import PatientContext, run_tool, tool_definitions
from care_ai_widgets.medispeak import MedispeakError, MedispeakSession
from care_ai_widgets.settings import plugin_settings

# Medispeak refuses a conversation of more than 400 kB. The rest is for what the model writes.
MAX_CONVERSATION_BYTES = 360_000

ANSWER = "answer"
ANSWER_INSTRUCTIONS = f"""
When you have what you need, call `{ANSWER}` once with the finished result. Never write the result as a message.
Leave out optional fields that you have nothing for.
"""


@dataclass(frozen=True, slots=True)
class AskResult:
    output: Any
    tool_calls: list[dict]
    duration_ms: int


class TooManySteps(Exception):
    """The model kept looking things up and never answered."""


def run_ask(
    *, user, encounter, whole_record: bool, prompt: str, response_schema: dict | None, max_iterations: int
) -> AskResult:
    """Let the model look up the patient's record until it can answer the prompt.

    whole_record: the user may see all of it, and not only what belongs to this encounter.
    With a response_schema the answer comes as the arguments of one more function,
    `answer`, so that every model that can call functions can give it.
    """
    started = time.monotonic()
    deadline = started + plugin_settings.AI_WIDGETS_REQUEST_TIMEOUT_SECONDS
    context = PatientContext(
        user=user,
        patient_id=encounter.patient.external_id,
        encounter_id=encounter.external_id,
        whole_record=whole_record,
    )

    instructions = plugin_settings.AI_WIDGETS_SYSTEM_PROMPT
    instructions += (
        f"\nIt is {timezone.localtime():%A %d %B %Y, %H:%M (UTC%z)}. All times in the record are in this time zone.\n"
    )
    if not whole_record:
        instructions += "The user may only see this encounter's records. Say that others were not looked at.\n"
    tools = tool_definitions()
    if response_schema:
        instructions += ANSWER_INSTRUCTIONS
        tools.append({"name": ANSWER, "description": "Give the finished result.", "parameters": response_schema})

    session = MedispeakSession(timeout=_time_left(deadline))
    items = [_message(prompt)]
    lookups: list[dict] = []

    def finish(output) -> AskResult:
        return AskResult(output=output, tool_calls=lookups, duration_ms=int((time.monotonic() - started) * 1000))

    for _ in range(max_iterations):
        step = session.respond(instructions=instructions, tools=tools, items=items, timeout=_time_left(deadline))
        items += step
        calls = [item for item in step if item["type"] == "function_call"]
        answers = [call for call in calls if call["name"] == ANSWER and response_schema]
        questions = [call for call in calls if call not in answers]

        lookups += [{"name": call["name"], "arguments": call["arguments"]} for call in questions]
        found = [(call, run_tool(call["name"], call["arguments"], context)) for call in questions]
        # Smallest first, so that a long list gets all the room that the others leave.
        found.sort(key=lambda pair: len(to_text(pair[1])))
        for index, (call, result) in enumerate(found):
            room = (MAX_CONVERSATION_BYTES - _size(items)) // (len(found) - index)
            items.append(_result(call, fit(result, room)))

        for call in answers:
            answer, problem = _read_answer(call, response_schema)
            if questions:
                problem = "This was written before the other results came in. Read them, then answer again."
            if not problem:
                return finish(answer)
            items.append(_result(call, problem))

        if not calls:
            text = _text(step)
            if text and not response_schema:
                return finish(text)
            items.append(_message("Give the finished result."))

    raise TooManySteps


def _read_answer(call: dict, schema: dict) -> tuple[Any, str | None]:
    try:
        answer = json.loads(call["arguments"], parse_constant=_refuse_constant)
    except ValueError:
        return None, "The arguments were not valid JSON."
    problem = find_problem(answer, schema)
    if problem:
        # Some models send null for an optional field they mean to leave out.
        answer = without([None], answer)
        problem = find_problem(answer, schema)
    return answer, problem


def _refuse_constant(name: str):
    raise ValueError(f"{name} is not JSON")


def _message(text: str) -> dict:
    return {"type": "message", "role": "user", "content": [{"type": "input_text", "text": text}]}


def _result(call: dict, output: str) -> dict:
    return {"type": "function_call_output", "call_id": call["call_id"], "output": output}


def _text(step: list[dict]) -> str:
    return "\n".join(part["text"] for message in step for part in message["content"])


def _size(items: list[dict]) -> int:
    return len(json.dumps(items, ensure_ascii=False).encode())


def _time_left(deadline: float) -> float:
    left = deadline - time.monotonic()
    if left <= 0:
        raise MedispeakError("timeout", "The answer took too long")
    return left
