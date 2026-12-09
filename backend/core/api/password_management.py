from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView


class ChangePasswordView(APIView):
    """Allow an authenticated user to change only their own password."""

    permission_classes = [IsAuthenticated]

    def post(self, request):
        current_password = str(request.data.get("current_password") or "")
        new_password = str(request.data.get("new_password") or "")
        confirm_password = str(request.data.get("confirm_password") or "")

        if not current_password or not new_password or not confirm_password:
            return Response({"detail": "Current password, new password and confirmation are required."}, status=400)

        user = request.user
        if not user.check_password(current_password):
            return Response({"detail": "Current password is incorrect."}, status=400)
        if new_password != confirm_password:
            return Response({"detail": "New password and confirmation do not match."}, status=400)
        if user.check_password(new_password):
            return Response({"detail": "Choose a new password different from your current password."}, status=400)

        try:
            validate_password(new_password, user=user)
        except ValidationError as exc:
            return Response({"detail": " ".join(exc.messages)}, status=400)

        user.set_password(new_password)
        user.save(update_fields=["password"])
        update_session_auth_hash(request, user)
        return Response({"detail": "Your password has been changed successfully."})


class ResetManagedUserPasswordView(APIView):
    """Allow Super Users or an ancestor in the reporting tree to reset a user's password."""

    permission_classes = [IsAuthenticated]

    def post(self, request, user_id):
        from django.contrib.auth import get_user_model
        from core.api.access import profile_for
        from core.models import UserProfile

        new_password = str(request.data.get("new_password") or "")
        confirm_password = str(request.data.get("confirm_password") or "")
        if not new_password or not confirm_password:
            return Response({"detail": "New password and confirmation are required."}, status=400)
        if new_password != confirm_password:
            return Response({"detail": "New password and confirmation do not match."}, status=400)

        User = get_user_model()
        try:
            target_user = User.objects.get(pk=user_id)
        except User.DoesNotExist:
            return Response({"detail": "User not found."}, status=404)

        if not request.user.is_superuser:
            manager_profile = profile_for(request.user)
            if not manager_profile:
                return Response({"detail": "Your account has no management role assigned."}, status=403)
            try:
                target_profile = UserProfile.objects.select_related("manager").get(user=target_user)
            except UserProfile.DoesNotExist:
                return Response({"detail": "You can reset passwords only for users in your reporting hierarchy."}, status=403)

            ancestor = target_profile.manager
            is_descendant = False
            visited = set()
            while ancestor and ancestor.pk not in visited:
                if ancestor.pk == manager_profile.pk:
                    is_descendant = True
                    break
                visited.add(ancestor.pk)
                ancestor = ancestor.manager
            if not is_descendant:
                return Response({"detail": "You can reset passwords only for users below your position in the hierarchy."}, status=403)

        if target_user.check_password(new_password):
            return Response({"detail": "Choose a password different from the account's current password."}, status=400)

        try:
            validate_password(new_password, user=target_user)
        except ValidationError as exc:
            return Response(
                {
                    "detail": "The password does not meet the configured security requirements.",
                    "errors": list(exc.messages),
                },
                status=400,
            )

        target_user.set_password(new_password)
        target_user.save(update_fields=["password"])
        return Response({"detail": f"Password reset successfully for {target_user.get_username()}."})
