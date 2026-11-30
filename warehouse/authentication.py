"""Custom JWT authentication that enforces active users and token_version checks."""

from rest_framework import serializers
from rest_framework_simplejwt.authentication import JWTAuthentication
from rest_framework_simplejwt.exceptions import AuthenticationFailed, InvalidToken
from rest_framework_simplejwt.serializers import (
    TokenObtainPairSerializer,
    TokenRefreshSerializer,
)
from rest_framework_simplejwt.tokens import RefreshToken

from warehouse.models import User


class VersionedJWTAuthentication(JWTAuthentication):
    """Reject tokens whose user is inactive or whose token_version is stale."""

    def get_user(self, validated_token):
        user = super().get_user(validated_token)
        token_version = validated_token.get("token_version")
        if token_version is None or token_version != user.token_version:
            raise InvalidToken("Session has been invalidated. Please log in again.")
        return user


class WarehouseTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Include role, username, and token_version in JWTs and login response."""

    @classmethod
    def get_token(cls, user: User):
        token = super().get_token(user)
        token["username"] = user.username
        token["role"] = user.role
        token["token_version"] = user.token_version
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        data["user"] = {
            "id": self.user.id,
            "username": self.user.username,
            "role": self.user.role,
            "is_active": self.user.is_active,
        }
        return data


class WarehouseTokenRefreshSerializer(TokenRefreshSerializer):
    """Verify user is active and token_version matches before issuing a new access token."""

    def validate(self, attrs):
        refresh = RefreshToken(attrs["refresh"])
        user_id = refresh.get("user_id")
        token_version = refresh.get("token_version")

        try:
            user = User.objects.get(pk=user_id, is_active=True)
        except User.DoesNotExist as exc:
            raise AuthenticationFailed("User account is inactive or no longer exists.") from exc

        if token_version is None or token_version != user.token_version:
            raise InvalidToken("Refresh token is no longer valid. Please log in again.")

        data = super().validate(attrs)
        return data


class LogoutSerializer(serializers.Serializer):
    """Optional client-side logout ack payload."""

    detail = serializers.CharField(read_only=True)
