import logging
from dataclasses import asdict

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils.decorators import method_decorator
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from care.emr.models import Encounter

from care_ai_widgets.agent.runner import TooManySteps, run_ask
from care_ai_widgets.medispeak import MedispeakError
from care_ai_widgets.permissions import authorize_clinical_read
from care_ai_widgets.serializers import AskRequestSerializer

logger = logging.getLogger(__name__)

ERROR_STATUS = {
    "timeout": status.HTTP_504_GATEWAY_TIMEOUT,
    "rate_limited": status.HTTP_429_TOO_MANY_REQUESTS,
}


# It only reads. Otherwise a transaction would stay open while the model thinks.
@method_decorator(transaction.non_atomic_requests, name="dispatch")
class AskAPIView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request, encounter_external_id):
        serializer = AskRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        body = serializer.validated_data

        encounter = get_object_or_404(
            Encounter.objects.select_related("patient"),
            external_id=encounter_external_id,
        )
        whole_record = authorize_clinical_read(request.user, encounter)

        try:
            result = run_ask(
                user=request.user,
                encounter=encounter,
                whole_record=whole_record,
                prompt=body["prompt"],
                response_schema=body["response_schema"],
                max_iterations=body["max_tool_iterations"],
            )
        except MedispeakError as exc:
            logger.error("Medispeak could not answer: %s", exc)
            return _failure(exc.code, exc.message, ERROR_STATUS.get(exc.code, status.HTTP_502_BAD_GATEWAY))
        except TooManySteps:
            logger.error("The model did not answer in %s steps", body["max_tool_iterations"])
            return _failure("too_many_steps", "The model did not finish", status.HTTP_504_GATEWAY_TIMEOUT)

        return Response(asdict(result))


def _failure(code: str, detail: str, status_code: int) -> Response:
    return Response({"error": code, "detail": detail}, status=status_code)
