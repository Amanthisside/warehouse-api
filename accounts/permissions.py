from rest_framework.permissions import BasePermission

from .models import User


def role_permission(*roles, message):
    class HasRole(BasePermission):
        def has_permission(self, request, view):
            user = request.user
            return bool(user and user.is_authenticated and user.role in roles)

    HasRole.message = message
    return HasRole


IsAdmin = role_permission(User.Role.ADMIN, message='Only administrators can manage users.')
CanOperateStock = role_permission(
    User.Role.ADMIN,
    User.Role.TECHNICIAN,
    message='Only technicians and administrators can load or unload pallets.',
)
CanViewDashboard = role_permission(
    User.Role.ADMIN,
    User.Role.AUDITOR,
    message='Only auditors and administrators can view this information.',
)
