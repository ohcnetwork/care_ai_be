from django.apps import AppConfig
from django.utils.translation import gettext_lazy as _

PLUGIN_NAME = "care_ai_widgets"


class CareAIWidgetsConfig(AppConfig):
    name = PLUGIN_NAME
    verbose_name = _("Care AI Widgets")
