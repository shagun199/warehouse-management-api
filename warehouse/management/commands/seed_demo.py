"""Idempotent management command to seed demo accounts, floor, shuttle, and sample history."""

from datetime import timedelta
import os

from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from warehouse.models import (
    DailyOccupancySnapshot,
    Pallet,
    PalletMovement,
    User,
    WarehouseLocation,
)
from warehouse.services import ensure_warehouse_floor_initialized, sync_today_snapshot

DEMO_ACCOUNT_ENV_SPECS = (
    ("EVAL_ADMIN_USERNAME", "EVAL_ADMIN_PASSWORD", User.Role.ADMIN),
    ("EVAL_AUDITOR_USERNAME", "EVAL_AUDITOR_PASSWORD", User.Role.AUDITOR),
    ("EVAL_TECHNICIAN_USERNAME", "EVAL_TECHNICIAN_PASSWORD", User.Role.TECHNICIAN),
)

SAMPLE_PALLETS = (
    ("A2", "PLT-1001", "BC-89001", "Industrial Servo Motors", 24),
    ("B1", "PLT-1002", "BC-89002", "Aluminum Extrusion Rails", 40),
    ("B3", "PLT-1003", "BC-89003", "Hydraulic Valve Assemblies", 15),
    ("C2", "PLT-1004", "BC-89004", "PLC Control Modules", 30),
    ("C4", "PLT-1005", "BC-89005", "Optical Barcode Scanners", 18),
    ("D1", "PLT-1006", "BC-89006", "Heavy Duty Roller Bearings", 60),
    ("D5", "PLT-1007", "BC-89007", "Lithium Battery Packs", 12),
    ("E3", "PLT-1008", "BC-89008", "Steel Packaging Straps", 50),
)

# Deterministic 6-day historical snapshots ending yesterday (today - 6 .. today - 1).
# Tuple format: (days_ago, occupied_count, load_count, unload_count)
HISTORICAL_SNAPSHOTS = (
    (6, 5, 2, 1),
    (5, 7, 3, 1),
    (4, 6, 1, 2),
    (3, 9, 4, 1),
    (2, 11, 3, 1),
    (1, 10, 1, 2),
)


class Command(BaseCommand):
    help = "Idempotently seed warehouse floor, shuttle, demo accounts, and initial sample history."

    @transaction.atomic
    def handle(self, *args, **options):
        ensure_warehouse_floor_initialized()

        seeded_users: dict[str, User] = {}
        for user_env, pass_env, role in DEMO_ACCOUNT_ENV_SPECS:
            username = (os.environ.get(user_env) or "").strip()
            password = os.environ.get(pass_env) or ""
            if not username or not password:
                self.stdout.write(
                    self.style.WARNING(
                        f"Skipping {role} demo account: {user_env}/{pass_env} not both set."
                    )
                )
                continue

            user = User.objects.filter(username=username).first()
            is_admin = role == User.Role.ADMIN
            if user is None:
                user = User.objects.create_user(
                    username=username,
                    password=password,
                    role=role,
                    is_active=True,
                    is_staff=is_admin,
                )
                self.stdout.write(f"Created {role} demo user '{username}'.")
            else:
                user.role = role
                user.is_active = True
                user.is_staff = is_admin
                user.set_password(password)
                user.bump_token_version()
                user.save()
                self.stdout.write(f"Updated {role} demo user '{username}'.")
            seeded_users[role] = user

        # Only populate sample pallets and 7-day history on a fresh database so
        # re-running seed_demo preserves existing inventory and user changes.
        if Pallet.objects.exists() or DailyOccupancySnapshot.objects.exists():
            sync_today_snapshot()
            self.stdout.write(
                "Warehouse inventory/history already exists; skipped sample pallet seeding."
            )
            return

        actor = seeded_users.get(User.Role.TECHNICIAN) or seeded_users.get(User.Role.ADMIN)
        actor_name = actor.username if actor else "system_seed"

        locations = {loc.code: loc for loc in WarehouseLocation.objects.all()}
        for loc_code, pallet_number, barcode, item_name, quantity in SAMPLE_PALLETS:
            location = locations[loc_code]
            pallet = Pallet.objects.create(
                pallet_number=pallet_number,
                barcode=barcode,
                item_name=item_name,
                quantity=quantity,
                location=location,
                status=Pallet.Status.STORED,
                loaded_by=actor,
            )
            PalletMovement.objects.create(
                pallet=pallet,
                action=PalletMovement.Action.LOAD,
                location_code=loc_code,
                pallet_number=pallet_number,
                barcode=barcode,
                item_name=item_name,
                quantity=quantity,
                performed_by=actor,
                performed_by_username=actor_name,
            )

        today = timezone.localdate()
        for days_ago, occupied_count, load_count, unload_count in HISTORICAL_SNAPSHOTS:
            DailyOccupancySnapshot.objects.get_or_create(
                date=today - timedelta(days=days_ago),
                defaults={
                    "occupied_count": occupied_count,
                    "total_capacity": WarehouseLocation.STORAGE_CAPACITY,
                    "load_count": load_count,
                    "unload_count": unload_count,
                    "is_seeded": True,
                },
            )

        sync_today_snapshot(load_delta=len(SAMPLE_PALLETS))
        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded {len(SAMPLE_PALLETS)} sample pallets and 7-day occupancy history."
            )
        )
