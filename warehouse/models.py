"""Domain models for users, warehouse floor, pallets, shuttle, and occupancy history."""

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q


class User(AbstractUser):
    """Application user with an explicit warehouse RBAC role and token version."""

    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Admin"
        AUDITOR = "AUDITOR", "Auditor"
        TECHNICIAN = "TECHNICIAN", "Technician"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.TECHNICIAN,
    )
    token_version = models.PositiveIntegerField(default=1)

    def bump_token_version(self) -> None:
        """Invalidate previously issued JWT tokens for this user."""
        self.token_version += 1

    def __str__(self) -> str:
        return f"{self.username} ({self.role})"


class WarehouseLocation(models.Model):
    """Single cell in the 5x5 warehouse floor (A1 transfer point + 24 storage slots)."""

    COLUMNS = ("A", "B", "C", "D", "E")
    ROWS = (1, 2, 3, 4, 5)
    TRANSFER_POINT_CODE = "A1"
    STORAGE_CAPACITY = 24

    code = models.CharField(max_length=4, unique=True)
    column = models.CharField(max_length=1)
    row = models.PositiveSmallIntegerField()
    is_transfer_point = models.BooleanField(default=False)

    class Meta:
        ordering = ["row", "column"]

    def __str__(self) -> str:
        kind = "Transfer" if self.is_transfer_point else "Storage"
        return f"{self.code} ({kind})"


class Pallet(models.Model):
    """Pallet stored at a warehouse location or previously unloaded via A1."""

    class Status(models.TextChoices):
        STORED = "STORED", "Stored"
        UNLOADED = "UNLOADED", "Unloaded"

    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    location = models.OneToOneField(
        WarehouseLocation,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="current_pallet",
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.STORED,
    )
    loaded_at = models.DateTimeField(auto_now_add=True)
    loaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="loaded_pallets",
    )
    unloaded_at = models.DateTimeField(null=True, blank=True)
    unloaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="unloaded_pallets",
    )

    class Meta:
        ordering = ["-loaded_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["pallet_number"],
                condition=Q(status="STORED"),
                name="uniq_stored_pallet_number",
            ),
            models.UniqueConstraint(
                fields=["barcode"],
                condition=Q(status="STORED"),
                name="uniq_stored_barcode",
            ),
        ]

    def __str__(self) -> str:
        loc = self.location.code if self.location else "UNLOADED"
        return f"{self.pallet_number} [{self.item_name}] @ {loc}"


class Shuttle(models.Model):
    """Database-backed status record for the warehouse pallet shuttle."""

    identifier = models.CharField(max_length=32, unique=True)
    status = models.CharField(max_length=32, default="IDLE")
    battery_percentage = models.PositiveSmallIntegerField(
        default=100,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["identifier"]

    def __str__(self) -> str:
        return f"{self.identifier}: {self.status} ({self.battery_percentage}%)"


class PalletMovement(models.Model):
    """Immutable audit trail entry for each Load and Unload transfer."""

    class Action(models.TextChoices):
        LOAD = "LOAD", "Load"
        UNLOAD = "UNLOAD", "Unload"

    pallet = models.ForeignKey(
        Pallet,
        on_delete=models.CASCADE,
        related_name="movements",
    )
    action = models.CharField(max_length=10, choices=Action.choices)
    location_code = models.CharField(max_length=4)
    pallet_number = models.CharField(max_length=64)
    barcode = models.CharField(max_length=64)
    item_name = models.CharField(max_length=120)
    quantity = models.PositiveIntegerField()
    performed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="pallet_movements",
    )
    performed_by_username = models.CharField(max_length=150, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self) -> str:
        return f"{self.action} {self.pallet_number} @ {self.location_code}"


class DailyOccupancySnapshot(models.Model):
    """
    Daily occupancy snapshot across the 24 storage locations.
    Historical days store seeded end-of-day snapshots; today's record stays
    synchronized with live warehouse occupancy on every Load/Unload.
    """

    date = models.DateField(unique=True)
    occupied_count = models.PositiveSmallIntegerField(
        validators=[MinValueValidator(0), MaxValueValidator(24)]
    )
    total_capacity = models.PositiveSmallIntegerField(default=24)
    load_count = models.PositiveIntegerField(default=0)
    unload_count = models.PositiveIntegerField(default=0)
    is_seeded = models.BooleanField(default=False)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["date"]

    @property
    def free_count(self) -> int:
        return max(0, self.total_capacity - self.occupied_count)

    def __str__(self) -> str:
        return f"{self.date}: {self.occupied_count}/{self.total_capacity} occupied"
