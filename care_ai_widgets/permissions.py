from rest_framework.exceptions import PermissionDenied

from care.security.authorization import AuthorizationController


def authorize_clinical_read(user, encounter) -> bool:
    """Raise PermissionDenied unless the user may read clinical data here.

    True means the patient's whole record, False only what belongs to this encounter.
    """
    if AuthorizationController.call("can_view_clinical_data", user, encounter.patient):
        return True
    if AuthorizationController.call("can_view_encounter_clinical_data", user, encounter):
        return False
    raise PermissionDenied("You do not have permission to view the clinical data of this encounter")
