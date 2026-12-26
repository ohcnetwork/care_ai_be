from django.http import JsonResponse
from django.urls import path

from care_ai_widgets.apps import PLUGIN_NAME
from care_ai_widgets.views import AskAPIView


def ping(request):
    return JsonResponse({"status": "OK", "plugin": PLUGIN_NAME})


urlpatterns = [
    path("ping/", ping, name="care-ai-widgets-ping"),
    path(
        "encounter/<uuid:encounter_external_id>/ask/",
        AskAPIView.as_view(),
        name="care-ai-widgets-ask",
    ),
]
