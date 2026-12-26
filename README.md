# care_ai_be

The backend of the [CARE AI Widgets](https://github.com/ohcnetwork/care_ai_widgets_fe) plugin for
[CARE](https://github.com/ohcnetwork/care).

`POST /api/care_ai_widgets/encounter/<encounter_external_id>/ask/` lets an AI model look things up in the
patient's record until it can answer the prompt. The model can only read, and only this patient.

- With `can_view_clinical_data` on the patient, it can read the patient's allergies, conditions, medications,
  readings and earlier visits, and the orders, given doses and forms of this encounter.
- With only `can_read_encounter_clinical_data`, it can read what belongs to this encounter.
- Without either, the answer is 403.
- Orders (service requests) also need `can_read_service_request`.

The model comes from [Medispeak](https://github.com/medispeak/backend), over its Responses API. It is the one
set for the `structuring` function of your Medispeak account, it must be able to call functions, and Medispeak
does the metering. This plugin holds no key of an AI provider.

```json
{ "prompt": "Compute the BMI", "response_schema": { "type": "object", "properties": {} } }
```

```json
{ "output": {}, "tool_calls": [{ "name": "get_recent_observations", "arguments": "{}" }], "duration_ms": 3700 }
```

With a `response_schema`, `output` matches it. Without one, `output` is text. When no answer
comes, the response is `{ "error": "<code>", "detail": "<reason>" }` with status 429, 502 or 504.

## Configuration

Required, and the same two settings as [care_filly](https://github.com/ohcnetwork/care_filly):

- `MEDISPEAK_BASE_URL` — Medispeak's v2 API root, e.g. `https://api.medispeak.example/api/v2`
- `MEDISPEAK_API_KEY` — a token of your Medispeak account

Optional:

- `AI_WIDGETS_MAX_TOOL_ITERATIONS` (default: `10`)
- `AI_WIDGETS_REQUEST_TIMEOUT_SECONDS` (default: `60`), for the whole answer
- `AI_WIDGETS_SYSTEM_PROMPT` (overrides the default clinical prompt)
- `AI_WIDGETS_OBSERVATION_ROW_LIMIT` (default: `200`)
- `AI_WIDGETS_ENCOUNTER_ROW_LIMIT` (default: `50`)
- `AI_WIDGETS_PROMPT_MAX_CHARS` (default: `8000`)

One widget takes three to five requests to Medispeak. They count towards the account's rate limit (120 a minute
by default) together with everything else that uses the account, so raise `rpm` there if many people run widgets.

## Installation

Register it in CARE's `plug_config.py`:

```python
Plug(
    name="care_ai_widgets",
    package_name="git+https://github.com/ohcnetwork/care_ai_be.git",
    version="@main",
    configs={
        "MEDISPEAK_BASE_URL": "https://api.medispeak.example/api/v2",
        "MEDISPEAK_API_KEY": "...",
    },
)
```

A request keeps a web worker busy until the answer is there. Give the workers a longer timeout than
`AI_WIDGETS_REQUEST_TIMEOUT_SECONDS`, e.g. gunicorn `--timeout 90`.

### Moving from `care_ai`

Before version 0.1.0 this plugin was called `care_ai` and used an OpenAI key of its own.

- Rename it to `care_ai_widgets` in `plug_config.py`. The address changes with it, so update
  `care_ai_widgets_fe` at the same time.
- Replace `CARE_AI_OPENAI_API_KEY` with the two Medispeak settings. `CARE_AI_DEFAULT_MODEL` and
  `CARE_AI_ALLOWED_MODELS` are gone, and the other settings now start with `AI_WIDGETS_`.
