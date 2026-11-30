"""API views for health, auth, warehouse operations, shuttle, auditor, and admin users."""

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView, TokenRefreshView

from warehouse.authentication import (
    WarehouseTokenObtainPairSerializer,
    WarehouseTokenRefreshSerializer,
)
from warehouse.models import (
    Pallet,
    PalletMovement,
    Shuttle,
    User,
    WarehouseLocation,
)
from warehouse.permissions import IsAdminRole, IsAuditorOrAdmin, IsTechnicianOrAdmin
from warehouse.serializers import (
    LoadPalletSerializer,
    PalletMovementSerializer,
    PalletSerializer,
    ShuttleSerializer,
    UnloadPalletSerializer,
    UserCreateSerializer,
    UserPasswordResetSerializer,
    UserSerializer,
    UserUpdateSerializer,
    WarehouseLocationSerializer,
)
from warehouse.services import (
    WarehouseOperationError,
    ensure_warehouse_floor_initialized,
    get_seven_day_history,
    load_pallet,
    unload_pallet,
)


class HealthView(APIView):
    """Unauthenticated readiness check for evaluation and hosting health probes."""

    permission_classes = (AllowAny,)
    authentication_classes = ()

    def get(self, request):
        return Response({"status": "ok", "service": "warehouse-management-api"})


class LoginView(TokenObtainPairView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    serializer_class = WarehouseTokenObtainPairSerializer


class RefreshTokenView(TokenRefreshView):
    permission_classes = (AllowAny,)
    authentication_classes = ()
    serializer_class = WarehouseTokenRefreshSerializer


class CurrentUserView(APIView):
    permission_classes = (IsAuthenticated,)

    def get(self, request):
        return Response(UserSerializer(request.user).data)


class WarehouseStateView(APIView):
    """Return the full 5x5 grid, live occupancy summary, and shuttle snapshot."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        ensure_warehouse_floor_initialized()
        locations = list(
            WarehouseLocation.objects.select_related("current_pallet", "current_pallet__loaded_by")
            .all()
            .order_by("row", "column")
        )
        occupied = sum(
            1
            for loc in locations
            if not loc.is_transfer_point
            and getattr(loc, "current_pallet", None) is not None
            and loc.current_pallet.status == Pallet.Status.STORED
        )
        total_storage = WarehouseLocation.STORAGE_CAPACITY
        shuttle = Shuttle.objects.order_by("identifier").first()

        return Response(
            {
                "grid": WarehouseLocationSerializer(locations, many=True).data,
                "summary": {
                    "total_storage": total_storage,
                    "occupied_count": occupied,
                    "free_count": max(0, total_storage - occupied),
                    "transfer_point": WarehouseLocation.TRANSFER_POINT_CODE,
                },
                "shuttle": ShuttleSerializer(shuttle).data if shuttle else None,
                "server_time": timezone.now().isoformat(),
            }
        )


class LoadPalletView(APIView):
    """Palletize at A1 and transfer into a free storage location (Technician or Admin)."""

    permission_classes = (IsTechnicianOrAdmin,)

    def post(self, request):
        serializer = LoadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        try:
            pallet, movement = load_pallet(
                pallet_number=data["pallet_number"],
                barcode=data["barcode"],
                item_name=data["item_name"],
                quantity=data["quantity"],
                destination_location=data["destination_location"],
                user=request.user,
            )
        except WarehouseOperationError as exc:
            return Response(
                {"detail": exc.detail, "code": exc.code},
                status=exc.status_code,
            )

        return Response(
            {
                "message": (
                    f"Pallet {pallet.pallet_number} palletized at A1 and transferred to "
                    f"{pallet.location.code}."
                ),
                "pallet": PalletSerializer(pallet).data,
                "movement": PalletMovementSerializer(movement).data,
            },
            status=status.HTTP_201_CREATED,
        )


class UnloadPalletView(APIView):
    """Return a stored pallet to A1 and remove it from stock (Technician or Admin)."""

    permission_classes = (IsTechnicianOrAdmin,)

    def post(self, request):
        serializer = UnloadPalletSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        try:
            pallet, movement = unload_pallet(
                location_code=serializer.validated_data["location_code"],
                user=request.user,
            )
        except WarehouseOperationError as exc:
            return Response(
                {"detail": exc.detail, "code": exc.code},
                status=exc.status_code,
            )

        return Response(
            {
                "message": (
                    f"Pallet {pallet.pallet_number} returned from {movement.location_code} "
                    f"to A1 and removed from warehouse stock."
                ),
                "unloaded_pallet": PalletSerializer(pallet).data,
                "movement": PalletMovementSerializer(movement).data,
            },
            status=status.HTTP_200_OK,
        )


class ShuttleStatusView(APIView):
    """Read-only database-backed shuttle status available to all authenticated roles."""

    permission_classes = (IsAuthenticated,)

    def get(self, request):
        ensure_warehouse_floor_initialized()
        shuttle = Shuttle.objects.order_by("identifier").first()
        return Response(ShuttleSerializer(shuttle).data)


class AuditorDashboardView(APIView):
    """Occupancy summary, 7-day history, active pallets, and recent audit log."""

    permission_classes = (IsAuditorOrAdmin,)

    def get(self, request):
        ensure_warehouse_floor_initialized()
        stored_pallets = (
            Pallet.objects.select_related("location", "loaded_by")
            .filter(status=Pallet.Status.STORED)
            .order_by("location__row", "location__column")
        )
        occupied = stored_pallets.count()
        total_storage = WarehouseLocation.STORAGE_CAPACITY
        free_count = max(0, total_storage - occupied)
        occupancy_pct = round((occupied / total_storage) * 100, 1) if total_storage else 0.0
        recent_movements = PalletMovement.objects.order_by("-created_at")[:50]

        return Response(
            {
                "summary": {
                    "total_storage": total_storage,
                    "occupied_count": occupied,
                    "free_count": free_count,
                    "occupancy_percentage": occupancy_pct,
                },
                "history": get_seven_day_history(),
                "active_pallets": PalletSerializer(stored_pallets, many=True).data,
                "recent_movements": PalletMovementSerializer(recent_movements, many=True).data,
            }
        )


class UserListCreateView(APIView):
    """Admin-only user listing and creation."""

    permission_classes = (IsAdminRole,)

    def get(self, request):
        users = User.objects.order_by("id")
        return Response(UserSerializer(users, many=True).data)

    def post(self, request):
        serializer = UserCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            user = User.objects.create_user(
                username=data["username"],
                password=data["password"],
                role=data["role"],
                is_active=True,
                is_staff=(data["role"] == User.Role.ADMIN),
            )
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


class UserDetailView(APIView):
    """Admin-only role assignment, access toggling, and user removal."""

    permission_classes = (IsAdminRole,)

    def patch(self, request, user_id: int):
        target = get_object_or_404(User, pk=user_id)
        serializer = UserUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        if target.id == request.user.id:
            if data.get("is_active") is False:
                return Response(
                    {"detail": "You cannot deactivate your own active admin account."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if "role" in data and data["role"] != User.Role.ADMIN:
                return Response(
                    {"detail": "You cannot remove your own admin role."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

        changed = False
        if "role" in data and data["role"] != target.role:
            target.role = data["role"]
            target.is_staff = data["role"] == User.Role.ADMIN
            changed = True
        if "is_active" in data and data["is_active"] != target.is_active:
            target.is_active = data["is_active"]
            changed = True

        if changed:
            target.bump_token_version()
            target.save(update_fields=["role", "is_staff", "is_active", "token_version"])

        return Response(UserSerializer(target).data)

    def delete(self, request, user_id: int):
        target = get_object_or_404(User, pk=user_id)
        if target.id == request.user.id:
            return Response(
                {"detail": "You cannot remove your own active admin account."},
                status=status.HTTP_400_BAD_REQUEST,
            )
        username = target.username
        target.delete()
        return Response(
            {"detail": f"Removed access for user '{username}'."},
            status=status.HTTP_200_OK,
        )


class UserPasswordResetView(APIView):
    """Admin-only password reset that invalidates existing sessions for that user."""

    permission_classes = (IsAdminRole,)

    def post(self, request, user_id: int):
        target = get_object_or_404(User, pk=user_id)
        serializer = UserPasswordResetSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        target.set_password(serializer.validated_data["password"])
        target.bump_token_version()
        target.save(update_fields=["password", "token_version"])

        return Response(
            {"detail": f"Password updated for user '{target.username}'."},
            status=status.HTTP_200_OK,
        )
