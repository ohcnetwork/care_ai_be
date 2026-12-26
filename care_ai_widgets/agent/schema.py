import json
from math import isclose

from jsonschema import Draft202012Validator, SchemaError
from jsonschema.exceptions import best_match


# The validator would fetch the URL of a reference from this server, and a pattern can keep it busy for ever.
UNSAFE_KEYWORDS = ("$ref", "$dynamicRef", "pattern", "patternProperties")


class InvalidResponseSchema(ValueError):
    """Raised when the FE-supplied response_schema is not a valid JSON Schema object."""


def validate_response_schema(schema: dict) -> None:
    try:
        Draft202012Validator.check_schema(schema)
    except SchemaError as exc:
        raise InvalidResponseSchema(str(exc)) from exc
    if schema.get("type") != "object":
        raise InvalidResponseSchema("response_schema must have type=object at the root")
    if used := [keyword for keyword in UNSAFE_KEYWORDS if f'"{keyword}":' in json.dumps(schema)]:
        raise InvalidResponseSchema(f"response_schema must not use {', '.join(used)}")


def find_problem(answer, schema: dict) -> str | None:
    """What keeps the model's answer from matching the schema, in words it can act on."""
    error = best_match(Draft202012Validator(schema).iter_errors(answer))
    return f"{error.json_path}: {error.message[:300]}" if error else _wrong_total(answer)


def _wrong_total(answer: dict) -> str | None:
    """Models score the parts of a score widget well, but add them up wrong now and then."""
    score, components = answer.get("score"), answer.get("components")
    if not isinstance(score, int | float) or not isinstance(components, list):
        return None
    parts = [part.get("contribution") for part in components if isinstance(part, dict)]
    total = sum(part for part in parts if isinstance(part, int | float))
    if not any(parts) or isclose(total, score, abs_tol=0.05):
        return None
    return (
        f"The contributions add up to {total:g}, but the score is {score:g}. Correct the score, and with it the "
        "severity and the interpretation. If they are not meant to be added up, make every contribution 0."
    )
