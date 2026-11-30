"""Role-based DRF permission classes."""

from rest_framework.permissions import BasePermission

from warehouse.models import User


class IsAdminRole(BasePermission):
    message = "Only administrators can access this resource."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == User.Role.ADMIN
        )


class IsAuditorOrAdmin(BasePermission):
    message = "Only auditors and administrators can access the auditor dashboard."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in (User.Role.AUDITOR, User.Role.ADMIN)
        )


class IsTechnicianOrAdmin(BasePermission):
    message = "Only technicians and administrators can perform stock operations."

    def has_permission(self, request, view) -> bool:
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role in (User.Role.TECHNICIAN, User.Role.ADMIN)
        )
