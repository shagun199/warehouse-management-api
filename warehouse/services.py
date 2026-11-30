"""Transactional warehouse operations and occupancy snapshot synchronization."""

from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from warehouse.models import (
    DailyOccupancySnapshot,
    Pallet,
    PalletMovement,
    Shuttle,
    User,
    WarehouseLocation,
)


class WarehouseOperationError(Exception):
    """Domain error mapped cleanly to an HTTP error response."""

    def __init__(self, detail: str, code: str = "operation_error", status_code: int = 400):
        super().__init__(detail)
        self.detail = detail
        self.code = code
        self.status_code = status_code


def ensure_warehouse_floor_initialized() -> None:
    """Create the 5x5 warehouse floor locations and default shuttle if absent."""
    existing_codes = set(WarehouseLocation.objects.values_list("code", flat=True))
    to_create = []
    for row in WarehouseLocation.ROWS:
        for col in WarehouseLocation.COLUMNS:
            code = f"{col}{row}"
            if code not in existing_codes:
                to_create.append(
                    WarehouseLocation(
                        code=code,
                        column=col,
                        row=row,
                        is_transfer_point=(code == WarehouseLocation.TRANSFER_POINT_CODE),
                    )
                )
    if to_create:
        WarehouseLocation.objects.bulk_create(to_create, ignore_conflicts=True)

    if not Shuttle.objects.exists():
        Shuttle.objects.get_or_create(
            identifier="SH-01",
            defaults={"status": "IDLE", "battery_percentage": 88},
        )


def sync_today_snapshot(*, load_delta: int = 0, unload_delta: int = 0) -> DailyOccupancySnapshot:
    """Synchronize today's DailyOccupancySnapshot with the live count of stored pallets."""
    today = timezone.localdate()
    occupied = Pallet.objects.filter(status=Pallet.Status.STORED).count()
    snapshot, created = DailyOccupancySnapshot.objects.get_or_create(
        date=today,
        defaults={
            "occupied_count": occupied,
            "total_capacity": WarehouseLocation.STORAGE_CAPACITY,
            "load_count": max(0, load_delta),
            "unload_count": max(0, unload_delta),
            "is_seeded": False,
        },
    )
    if not created:
        snapshot.occupied_count = occupied
        snapshot.load_count += max(0, load_delta)
        snapshot.unload_count += max(0, unload_delta)
        snapshot.is_seeded = False
        snapshot.save(
            update_fields=["occupied_count", "load_count", "unload_count", "is_seeded", "updated_at"]
        )
    return snapshot


def get_seven_day_history() -> list[dict]:
    """
    Return an ordered 7-day window ending today.
    Today's point always reflects live database occupancy; earlier days use
    stored DailyOccupancySnapshot rows (or carry forward / 0 if absent).
    """
    today = timezone.localdate()
    start_date = today - timedelta(days=6)
    snapshots = {
        snap.date: snap
        for snap in DailyOccupancySnapshot.objects.filter(date__gte=start_date, date__lte=today)
    }
    live_occupied = Pallet.objects.filter(status=Pallet.Status.STORED).count()

    history = []
    for offset in range(7):
        day = start_date + timedelta(days=offset)
        snap = snapshots.get(day)
        is_today = day == today
        if is_today:
            occupied = live_occupied
            capacity = WarehouseLocation.STORAGE_CAPACITY
            loads = snap.load_count if snap else 0
            unloads = snap.unload_count if snap else 0
        elif snap:
            occupied = snap.occupied_count
            capacity = snap.total_capacity
            loads = snap.load_count
            unloads = snap.unload_count
        else:
            occupied = 0
            capacity = WarehouseLocation.STORAGE_CAPACITY
            loads = 0
            unloads = 0

        history.append(
            {
                "date": day.isoformat(),
                "occupied_count": occupied,
                "free_count": max(0, capacity - occupied),
                "total_capacity": capacity,
                "load_count": loads,
                "unload_count": unloads,
                "is_today": is_today,
            }
        )
    return history


def load_pallet(
    *,
    pallet_number: str,
    barcode: str,
    item_name: str,
    quantity: int,
    destination_location: str,
    user: User,
) -> tuple[Pallet, PalletMovement]:
    """
    Represent palletization at A1 followed by shuttle transfer to a free storage location.
    Runs inside an atomic transaction with duplicate and occupancy checks.
    """
    ensure_warehouse_floor_initialized()

    loc_code = destination_location.strip().upper()
    clean_pallet_number = pallet_number.strip()
    clean_barcode = barcode.strip()
    clean_item_name = item_name.strip()

    with transaction.atomic():
        try:
            location = WarehouseLocation.objects.select_for_update().get(code=loc_code)
        except WarehouseLocation.DoesNotExist as exc:
            raise WarehouseOperationError(
                f"Location '{loc_code}' does not exist in the 5x5 warehouse grid.",
                code="invalid_location",
                status_code=400,
            ) from exc

        if location.is_transfer_point:
            raise WarehouseOperationError(
                "A1 is the transient transfer point and cannot store pallets.",
                code="transfer_point_not_storable",
                status_code=400,
            )

        if Pallet.objects.filter(location=location, status=Pallet.Status.STORED).exists():
            raise WarehouseOperationError(
                f"Storage location {location.code} is already occupied.",
                code="location_occupied",
                status_code=409,
            )

        if Pallet.objects.filter(
            pallet_number__iexact=clean_pallet_number, status=Pallet.Status.STORED
        ).exists():
            raise WarehouseOperationError(
                f"Pallet number '{clean_pallet_number}' is already stored in the warehouse.",
                code="duplicate_pallet_number",
                status_code=409,
            )

        if Pallet.objects.filter(
            barcode__iexact=clean_barcode, status=Pallet.Status.STORED
        ).exists():
            raise WarehouseOperationError(
                f"Barcode '{clean_barcode}' is already assigned to a stored pallet.",
                code="duplicate_barcode",
                status_code=409,
            )

        try:
            pallet = Pallet.objects.create(
                pallet_number=clean_pallet_number,
                barcode=clean_barcode,
                item_name=clean_item_name,
                quantity=quantity,
                location=location,
                status=Pallet.Status.STORED,
                loaded_by=user,
            )
        except IntegrityError as exc:
            raise WarehouseOperationError(
                "Could not load pallet due to a concurrent occupancy or duplicate conflict.",
                code="conflict",
                status_code=409,
            ) from exc

        movement = PalletMovement.objects.create(
            pallet=pallet,
            action=PalletMovement.Action.LOAD,
            location_code=location.code,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
            performed_by=user,
            performed_by_username=user.username,
        )
        sync_today_snapshot(load_delta=1)
        return pallet, movement


def unload_pallet(*, location_code: str, user: User) -> tuple[Pallet, PalletMovement]:
    """
    Return the stored pallet at location_code to A1 and remove it from warehouse stock.
    """
    ensure_warehouse_floor_initialized()
    loc_code = location_code.strip().upper()

    with transaction.atomic():
        try:
            location = WarehouseLocation.objects.select_for_update().get(code=loc_code)
        except WarehouseLocation.DoesNotExist as exc:
            raise WarehouseOperationError(
                f"Location '{loc_code}' does not exist in the 5x5 warehouse grid.",
                code="invalid_location",
                status_code=400,
            ) from exc

        if location.is_transfer_point:
            raise WarehouseOperationError(
                "A1 is the transient transfer point and holds no stored pallet to unload.",
                code="transfer_point_cannot_unload",
                status_code=400,
            )

        pallet = (
            Pallet.objects.select_for_update()
            .filter(location=location, status=Pallet.Status.STORED)
            .first()
        )
        if not pallet:
            raise WarehouseOperationError(
                f"Storage location {location.code} is already free.",
                code="location_empty",
                status_code=409,
            )

        pallet.status = Pallet.Status.UNLOADED
        pallet.location = None
        pallet.unloaded_at = timezone.now()
        pallet.unloaded_by = user
        pallet.save(update_fields=["status", "location", "unloaded_at", "unloaded_by"])

        movement = PalletMovement.objects.create(
            pallet=pallet,
            action=PalletMovement.Action.UNLOAD,
            location_code=location.code,
            pallet_number=pallet.pallet_number,
            barcode=pallet.barcode,
            item_name=pallet.item_name,
            quantity=pallet.quantity,
            performed_by=user,
            performed_by_username=user.username,
        )
        sync_today_snapshot(unload_delta=1)
        return pallet, movement
