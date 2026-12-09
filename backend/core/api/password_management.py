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
