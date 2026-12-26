import json
import logging
from collections.abc import Callable
from dataclasses import dataclass
from operator import attrgetter
from uuid import UUID

from django.db import close_old_connections

from care.emr.models.allergy_intolerance import AllergyIntolerance
from care.emr.models.condition import Condition
from care.emr.models.encounter import Encounter
from care.emr.models.medication_administration import MedicationAdministration
from care.emr.models.medication_request import MedicationRequest
from care.emr.models.observation import Observation
from care.emr.models.patient import Patient
from care.emr.models.questionnaire import QuestionnaireResponse
from care.emr.models.service_request import ServiceRequest
from care.emr.resources.allergy_intolerance.spec import AllergyIntoleranceReadSpec
from care.emr.resources.condition.spec import ConditionReadSpec
from care.emr.resources.encounter.spec import EncounterListSpec, EncounterRetrieveSpec
from care.emr.resources.medication.administration.spec import (
    MedicationAdministrationReadSpec,
)
from care.emr.resources.medication.request.spec import MedicationRequestReadSpec
from care.emr.resources.observation.spec import ObservationReadSpec
from care.emr.resources.patient.spec import PatientRetrieveSpec
from care.emr.resources.service_request.spec import ServiceRequestReadSpec
from care.security.authorization import AuthorizationController

from care_ai_widgets.agent.records import in_local_time, now_minus, serialize_list, slim
from care_ai_widgets.settings import plugin_settings

logger = logging.getLogger(__name__)

# CARE keeps a record that was entered by mistake, with this status.
MISTAKE = "entered_in_error"


@dataclass(frozen=True, slots=True)
class PatientContext:
    """Bound at request time. Tools read ids from here; the LLM cannot supply them."""

    user: object
    patient_id: UUID
    encounter_id: UUID
    whole_record: bool

    def patient_records(self, model):
        """The patient's records that this user may see."""
        records = model.objects.filter(patient__external_id=self.patient_id)
        return records if self.whole_record else records.filter(encounter__external_id=self.encounter_id)


@dataclass(frozen=True, slots=True)
class Tool:
    run: Callable[..., dict]
    parameters: dict


TOOLS: dict[str, Tool] = {}


def tool(**parameters: dict):
    """Offer a function to the model by its own name and docstring. All parameters are optional."""

    def register(run):
        TOOLS[run.__name__] = Tool(run, {"type": "object", "properties": parameters})
        return run

    return register


def between(minimum: int, maximum: int) -> dict:
    return {"type": "integer", "minimum": minimum, "maximum": maximum}


def tool_definitions() -> list[dict]:
    return [
        {"name": name, "description": tool.run.__doc__, "parameters": tool.parameters} for name, tool in TOOLS.items()
    ]


def run_tool(name: str, arguments: str, context: PatientContext) -> dict:
    """Carry out a call. A failure is the model's to read, so that it can work around it."""
    if name not in TOOLS:
        return {"error": f"There is no function called {name}"}
    # The model may have taken long enough for the database to drop the connection.
    close_old_connections()
    try:
        # Some models send null for a parameter they mean to leave out.
        given = {key: value for key, value in json.loads(arguments or "{}").items() if value is not None}
        return in_local_time(TOOLS[name].run(context, **given))
    except Exception as exc:
        logger.exception("%s failed", name)
        return {"error": f"{type(exc).__name__}: {exc}"}


@tool()
def get_patient_demographics(context: PatientContext) -> dict:
    """Return basic demographics (age, sex, blood group, identifiers) for the current patient."""
    patient = Patient.objects.get(external_id=context.patient_id)
    return slim(PatientRetrieveSpec.serialize(patient).to_json())


@tool()
def get_current_encounter(context: PatientContext) -> dict:
    """Return details (class, status, period, priority, location, care team) of the current encounter."""
    encounter = Encounter.objects.get(external_id=context.encounter_id)
    return slim(EncounterRetrieveSpec.serialize(encounter).to_json())


@tool()
def get_active_allergies(context: PatientContext) -> dict:
    """List active AllergyIntolerance entries for the patient with criticality."""
    qs = (
        context.patient_records(AllergyIntolerance)
        .filter(clinical_status="active")
        .exclude(verification_status=MISTAKE)
        .order_by("-created_date")
    )
    if context.whole_record:
        # An allergy that is updated at another visit leaves its old version behind as a copy.
        qs = qs.filter(copied_from__isnull=True)
    return serialize_list(AllergyIntoleranceReadSpec, qs, limit=200)


@tool()
def get_active_conditions(context: PatientContext) -> dict:
    """List ongoing Conditions (symptoms + diagnoses) for the patient with severity and onset, relapses included."""
    qs = (
        context.patient_records(Condition)
        .filter(clinical_status__in=["active", "recurrence", "relapse"])
        .exclude(verification_status=MISTAKE)
        .order_by("-created_date")
    )
    return serialize_list(ConditionReadSpec, qs, limit=200)


@tool()
def get_active_medications(context: PatientContext) -> dict:
    """List active medication requests for the patient."""
    qs = context.patient_records(MedicationRequest).filter(status="active").order_by("-created_date")
    return serialize_list(MedicationRequestReadSpec, qs, limit=200)


@tool(hours=between(1, 720))
def get_recent_observations(
    context: PatientContext,
    hours: int = 24,
) -> dict:
    """List Observations (vitals, labs) recorded within the last `hours` (1-720, default 24).

    `latest` has the newest value of everything ever measured, such as a height or a lab
    result from long ago. Mind its date: it may say nothing about the patient today.
    """
    hours = max(1, min(720, hours))
    observations = context.patient_records(Observation).filter(effective_datetime__isnull=False).exclude(status=MISTAKE)
    recent = observations.filter(effective_datetime__gte=now_minus(hours=hours)).order_by("-effective_datetime")
    result = serialize_list(
        ObservationReadSpec,
        recent,
        limit=plugin_settings.AI_WIDGETS_OBSERVATION_ROW_LIMIT,
    )
    latest = (
        observations.filter(main_code__code__isnull=False)
        .order_by("main_code__code", "-effective_datetime")
        .distinct("main_code__code")
    )
    newest_first = sorted(latest, key=attrgetter("effective_datetime"), reverse=True)
    return {**result, "latest": serialize_list(ObservationReadSpec, newest_first, limit=100)}


@tool()
def get_service_requests(context: PatientContext) -> dict:
    """List ServiceRequests on the current encounter."""
    encounter = Encounter.objects.get(external_id=context.encounter_id)
    if not AuthorizationController.call("can_view_service_request_for_encounter", context.user, encounter):
        return {"error": "This user may not see the service requests of this encounter"}
    qs = ServiceRequest.objects.filter(encounter=encounter).exclude(status=MISTAKE).order_by("-created_date")
    return serialize_list(ServiceRequestReadSpec, qs, limit=200)


@tool(months=between(1, 60))
def get_prior_encounters(
    context: PatientContext,
    months: int = 12,
) -> dict:
    """List the patient's prior encounters within the last `months` (1-60, default 12), excluding the current one."""
    if not context.whole_record:
        return {"error": "This user may not see the patient's other encounters"}
    months = max(1, min(60, months))
    qs = (
        Encounter.objects.filter(
            patient__external_id=context.patient_id,
            created_date__gte=now_minus(days=30 * months),
        )
        .exclude(external_id=context.encounter_id)
        .exclude(status=MISTAKE)
        .order_by("-created_date")
    )
    return serialize_list(
        EncounterListSpec,
        qs,
        limit=plugin_settings.AI_WIDGETS_ENCOUNTER_ROW_LIMIT,
    )


@tool(hours=between(1, 8760))
def get_medication_administrations(
    context: PatientContext,
    hours: int = 72,
) -> dict:
    """List MedicationAdministration records (actual doses given) on the current encounter within the last `hours` (1-8760, default 72).

    Distinct from get_active_medications, which lists prescriptions/orders.
    Useful for confirming what was actually administered, when, and by whom.
    `status` says whether a dose was really given. `older` counts the records from before
    that. Ask with more hours to read them.
    """
    hours = max(1, min(8760, hours))
    since = now_minus(hours=hours)
    records = MedicationAdministration.objects.filter(encounter__external_id=context.encounter_id).exclude(
        status=MISTAKE
    )
    recent = records.filter(created_date__gte=since).order_by("-created_date")
    result = serialize_list(MedicationAdministrationReadSpec, recent, limit=200)
    return {**result, "older": records.filter(created_date__lt=since).count()}


@tool(limit=between(1, 200))
def get_form_responses(
    context: PatientContext,
    limit: int = 50,
) -> dict:
    """List submitted QuestionnaireResponse entries (forms) for the current encounter.

    Each item includes the questionnaire title/slug, status, who submitted it,
    when, and a list of question/answer pairs from `render_responses()`. Useful
    for computing scores (NEWS2, GCS, qSOFA, MEWS, pain scales) or pulling
    specific values out of structured forms.
    """
    limit = max(1, min(200, limit))
    qs = (
        QuestionnaireResponse.objects.select_related("questionnaire", "created_by")
        .filter(encounter__external_id=context.encounter_id)
        .exclude(status=MISTAKE)
        .order_by("-created_date")
    )
    rows = list(qs[: limit + 1])
    truncated = len(rows) > limit
    rows = rows[:limit]

    items = []
    for r in rows:
        q = r.questionnaire
        items.append(
            {
                "id": str(r.external_id),
                "questionnaire": {
                    "id": str(q.external_id) if q else None,
                    "slug": q.slug if q else None,
                    "title": q.title if q else None,
                },
                "status": r.status,
                "submitted_at": (r.created_date.isoformat() if r.created_date else None),
                "submitted_by": (r.created_by.username if r.created_by_id else None),
                "responses": r.render_responses(),
            }
        )
    return {"items": items, "count": len(items), "truncated": truncated}
