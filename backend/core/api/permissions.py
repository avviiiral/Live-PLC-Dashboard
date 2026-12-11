from django.contrib.auth.models import PermissionsMixin
from rest_framework.permissions import BasePermission


class IsSuperuser(BasePermission):
    message = "Only a superuser can manage PLC configuration."

    def has_permission(self, request, view):
        user = request.user
        # is_superuser comes from PermissionsMixin, not from the AbstractBaseUser user contract.
        return bool(user and user.is_authenticated and isinstance(user, PermissionsMixin) and user.is_superuser)
