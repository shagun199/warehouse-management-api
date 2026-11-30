"""DRF serializers for warehouse floor, operations, shuttle, auditor, and users."""

from rest_framework import serializers

from warehouse.models import (
    Pallet,
    PalletMovement,
    Shuttle,
    User,
    WarehouseLocation,
)


class PalletSerializer(serializers.ModelSerializer):
    location_code = serializers.SerializerMethodField()
    loaded_by_username = serializers.SerializerMethodField()

    class Meta:
        model = Pallet
        fields = (
            "id",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "location_code",
            "status",
            "loaded_at",
            "loaded_by_username",
        )

    def get_location_code(self, obj: Pallet) -> str | None:
        return obj.location.code if obj.location else None

    def get_loaded_by_username(self, obj: Pallet) -> str | None:
        return obj.loaded_by.username if obj.loaded_by else None


class WarehouseLocationSerializer(serializers.ModelSerializer):
    state = serializers.SerializerMethodField()
    pallet = serializers.SerializerMethodField()

    class Meta:
        model = WarehouseLocation
        fields = ("code", "column", "row", "is_transfer_point", "state", "pallet")

    def get_state(self, obj: WarehouseLocation) -> str:
        if obj.is_transfer_point:
            return "TRANSFER"
        stored = self._get_stored_pallet(obj)
        return "OCCUPIED" if stored else "FREE"

    def get_pallet(self, obj: WarehouseLocation):
        if obj.is_transfer_point:
            return None
        stored = self._get_stored_pallet(obj)
        if not stored:
            return None
        return PalletSerializer(stored).data

    @staticmethod
    def _get_stored_pallet(obj: WarehouseLocation):
        pallet = getattr(obj, "current_pallet", None)
        if pallet and pallet.status == Pallet.Status.STORED:
            return pallet
        return None


class LoadPalletSerializer(serializers.Serializer):
    pallet_number = serializers.CharField(max_length=64, trim_whitespace=True)
    barcode = serializers.CharField(max_length=64, trim_whitespace=True)
    item_name = serializers.CharField(max_length=120, trim_whitespace=True)
    quantity = serializers.IntegerField(min_value=1, max_value=1_000_000)
    destination_location = serializers.CharField(max_length=4, trim_whitespace=True)

    def validate_pallet_number(self, value: str) -> str:
        if not value:
            raise serializers.ValidationError("Pallet number is required.")
        return value

    def validate_barcode(self, value: str) -> str:
        if not value:
            raise serializers.ValidationError("Barcode is required.")
        return value

    def validate_item_name(self, value: str) -> str:
        if not value:
            raise serializers.ValidationError("Item/product name is required.")
        return value

    def validate_destination_location(self, value: str) -> str:
        code = value.strip().upper()
        if not code:
            raise serializers.ValidationError("Destination storage location is required.")
        return code


class UnloadPalletSerializer(serializers.Serializer):
    location_code = serializers.CharField(max_length=4, trim_whitespace=True)

    def validate_location_code(self, value: str) -> str:
        code = value.strip().upper()
        if not code:
            raise serializers.ValidationError("Location code is required.")
        return code


class ShuttleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Shuttle
        fields = ("identifier", "status", "battery_percentage", "updated_at")


class PalletMovementSerializer(serializers.ModelSerializer):
    class Meta:
        model = PalletMovement
        fields = (
            "id",
            "action",
            "location_code",
            "pallet_number",
            "barcode",
            "item_name",
            "quantity",
            "performed_by_username",
            "created_at",
        )


class UserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ("id", "username", "role", "is_active", "date_joined", "last_login")


class UserCreateSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150, trim_whitespace=True)
    password = serializers.CharField(min_length=8, max_length=128, write_only=True)
    role = serializers.ChoiceField(choices=User.Role.choices)

    def validate_username(self, value: str) -> str:
        if not value or " " in value:
            raise serializers.ValidationError("Username must be non-empty without spaces.")
        if User.objects.filter(username__iexact=value).exists():
            raise serializers.ValidationError("A user with this username already exists.")
        return value

    def validate_password(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Password cannot be blank.")
        return value


class UserUpdateSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=User.Role.choices, required=False)
    is_active = serializers.BooleanField(required=False)


class UserPasswordResetSerializer(serializers.Serializer):
    password = serializers.CharField(min_length=8, max_length=128, write_only=True)

    def validate_password(self, value: str) -> str:
        if not value.strip():
            raise serializers.ValidationError("Password cannot be blank.")
        return value
