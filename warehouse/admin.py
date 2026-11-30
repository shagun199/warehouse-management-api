"""Django admin registrations for inspection and debugging."""

from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from warehouse.models import (
    DailyOccupancySnapshot,
    Pallet,
    PalletMovement,
    Shuttle,
    User,
    WarehouseLocation,
)


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ("username", "role", "is_active", "is_staff", "last_login")
    list_filter = ("role", "is_active")
    fieldsets = BaseUserAdmin.fieldsets + (
        ("Warehouse Role", {"fields": ("role", "token_version")}),
    )


@admin.register(WarehouseLocation)
class WarehouseLocationAdmin(admin.ModelAdmin):
    list_display = ("code", "column", "row", "is_transfer_point")
    list_filter = ("is_transfer_point", "column")


@admin.register(Pallet)
class PalletAdmin(admin.ModelAdmin):
    list_display = ("pallet_number", "barcode", "item_name", "quantity", "status", "location", "loaded_at")
    list_filter = ("status",)
    search_fields = ("pallet_number", "barcode", "item_name")


@admin.register(Shuttle)
class ShuttleAdmin(admin.ModelAdmin):
    list_display = ("identifier", "status", "battery_percentage", "updated_at")


@admin.register(PalletMovement)
class PalletMovementAdmin(admin.ModelAdmin):
    list_display = ("action", "pallet_number", "location_code", "quantity", "performed_by_username", "created_at")
    list_filter = ("action",)


@admin.register(DailyOccupancySnapshot)
class DailyOccupancySnapshotAdmin(admin.ModelAdmin):
    list_display = ("date", "occupied_count", "total_capacity", "load_count", "unload_count", "is_seeded")
