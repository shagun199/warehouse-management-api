"""Automated test suite for warehouse RBAC, workflows, validation, and seeding."""

import os
from unittest.mock import patch

from django.core.management import call_command
from django.test import TestCase
from rest_framework import status
from rest_framework.test import APIClient

from warehouse.models import (
    DailyOccupancySnapshot,
    Pallet,
    PalletMovement,
    Shuttle,
    User,
    WarehouseLocation,
)


class WarehouseAPITests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.admin = User.objects.create_user(
            username="admin_user",
            password="AdminPassword123",
            role=User.Role.ADMIN,
            is_staff=True,
        )
        self.auditor = User.objects.create_user(
            username="auditor_user",
            password="AuditorPassword123",
            role=User.Role.AUDITOR,
        )
        self.tech = User.objects.create_user(
            username="tech_user",
            password="TechPassword123",
            role=User.Role.TECHNICIAN,
        )

    def _login(self, username: str, password: str) -> dict:
        res = self.client.post(
            "/api/auth/login/",
            {"username": username, "password": password},
            format="json",
        )
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        return res.json()

    def _auth_as(self, username: str, password: str) -> dict:
        tokens = self._login(username, password)
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {tokens['access']}")
        return tokens

    def test_health_endpoints_are_public(self):
        self.assertEqual(self.client.get("/").status_code, status.HTTP_200_OK)
        res = self.client.get("/api/health/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        self.assertEqual(res.json()["status"], "ok")

    def test_unauthenticated_requests_are_rejected(self):
        self.assertEqual(self.client.get("/api/warehouse/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(self.client.get("/api/shuttle/").status_code, status.HTTP_401_UNAUTHORIZED)
        self.assertEqual(
            self.client.get("/api/auditor/dashboard/").status_code, status.HTTP_401_UNAUTHORIZED
        )
        self.assertEqual(self.client.get("/api/users/").status_code, status.HTTP_401_UNAUTHORIZED)

    def test_rbac_enforcement_across_roles(self):
        # Auditor: read-only + auditor dashboard; blocked from load, unload, users
        self._auth_as("auditor_user", "AuditorPassword123")
        self.assertEqual(self.client.get("/api/warehouse/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/shuttle/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/auditor/dashboard/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.post(
                "/api/warehouse/load/",
                {
                    "pallet_number": "P-1",
                    "barcode": "B-1",
                    "item_name": "Bolts",
                    "quantity": 10,
                    "destination_location": "B2",
                },
                format="json",
            ).status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(
            self.client.post("/api/warehouse/unload/", {"location_code": "B2"}, format="json").status_code,
            status.HTTP_403_FORBIDDEN,
        )
        self.assertEqual(self.client.get("/api/users/").status_code, status.HTTP_403_FORBIDDEN)

        # Technician: warehouse + shuttle + load/unload; blocked from auditor dashboard + users
        self._auth_as("tech_user", "TechPassword123")
        self.assertEqual(self.client.get("/api/warehouse/").status_code, status.HTTP_200_OK)
        self.assertEqual(self.client.get("/api/shuttle/").status_code, status.HTTP_200_OK)
        self.assertEqual(
            self.client.get("/api/auditor/dashboard/").status_code, status.HTTP_403_FORBIDDEN
        )
        self.assertEqual(self.client.get("/api/users/").status_code, status.HTTP_403_FORBIDDEN)

    def test_load_and_unload_workflow_and_validations(self):
        self._auth_as("tech_user", "TechPassword123")

        # Initial grid has 25 cells (A1 transfer + 24 free storage)
        grid_res = self.client.get("/api/warehouse/")
        self.assertEqual(grid_res.status_code, status.HTTP_200_OK)
        payload = grid_res.json()
        self.assertEqual(len(payload["grid"]), 25)
        self.assertEqual(payload["summary"]["total_storage"], 24)
        self.assertEqual(payload["summary"]["occupied_count"], 0)
        self.assertEqual(payload["summary"]["free_count"], 24)

        # Cannot load into transfer point A1
        res_a1 = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "P-A1",
                "barcode": "BC-A1",
                "item_name": "Test",
                "quantity": 5,
                "destination_location": "A1",
            },
            format="json",
        )
        self.assertEqual(res_a1.status_code, status.HTTP_400_BAD_REQUEST)

        # Cannot load into invalid location
        res_bad_loc = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "P-BAD",
                "barcode": "BC-BAD",
                "item_name": "Test",
                "quantity": 5,
                "destination_location": "Z9",
            },
            format="json",
        )
        self.assertEqual(res_bad_loc.status_code, status.HTTP_400_BAD_REQUEST)

        # Load into E5 succeeds
        res_load = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-500",
                "barcode": "BC-500",
                "item_name": "Copper Coils",
                "quantity": 12,
                "destination_location": "e5",
            },
            format="json",
        )
        self.assertEqual(res_load.status_code, status.HTTP_201_CREATED)
        self.assertEqual(res_load.json()["pallet"]["location_code"], "E5")

        # Duplicate location fails with 409
        res_occ = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-501",
                "barcode": "BC-501",
                "item_name": "Wires",
                "quantity": 4,
                "destination_location": "E5",
            },
            format="json",
        )
        self.assertEqual(res_occ.status_code, status.HTTP_409_CONFLICT)

        # Duplicate active pallet number fails with 409
        res_dup_num = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-500",
                "barcode": "BC-999",
                "item_name": "Wires",
                "quantity": 4,
                "destination_location": "E4",
            },
            format="json",
        )
        self.assertEqual(res_dup_num.status_code, status.HTTP_409_CONFLICT)

        # Duplicate active barcode fails with 409
        res_dup_bc = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-999",
                "barcode": "BC-500",
                "item_name": "Wires",
                "quantity": 4,
                "destination_location": "E4",
            },
            format="json",
        )
        self.assertEqual(res_dup_bc.status_code, status.HTTP_409_CONFLICT)

        # Unload A1 rejected
        self.assertEqual(
            self.client.post("/api/warehouse/unload/", {"location_code": "A1"}, format="json").status_code,
            status.HTTP_400_BAD_REQUEST,
        )

        # Unload empty slot rejected
        self.assertEqual(
            self.client.post("/api/warehouse/unload/", {"location_code": "B2"}, format="json").status_code,
            status.HTTP_409_CONFLICT,
        )

        # Unload E5 succeeds and frees slot
        res_unload = self.client.post(
            "/api/warehouse/unload/", {"location_code": "E5"}, format="json"
        )
        self.assertEqual(res_unload.status_code, status.HTTP_200_OK)
        self.assertEqual(Pallet.objects.filter(status=Pallet.Status.STORED).count(), 0)
        self.assertEqual(PalletMovement.objects.count(), 2)

        # Reuse of pallet number after unloading succeeds
        res_reload = self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-500",
                "barcode": "BC-500",
                "item_name": "Copper Coils",
                "quantity": 12,
                "destination_location": "E5",
            },
            format="json",
        )
        self.assertEqual(res_reload.status_code, status.HTTP_201_CREATED)

    def test_admin_user_management_and_token_invalidation(self):
        self._auth_as("admin_user", "AdminPassword123")

        # Create technician
        create_res = self.client.post(
            "/api/users/",
            {
                "username": "new_worker",
                "password": "WorkerPassword123",
                "role": User.Role.TECHNICIAN,
            },
            format="json",
        )
        self.assertEqual(create_res.status_code, status.HTTP_201_CREATED)
        worker_id = create_res.json()["id"]

        # Worker logs in
        worker_tokens = self._login("new_worker", "WorkerPassword123")

        # Admin resets worker password -> invalidates prior JWT
        self._auth_as("admin_user", "AdminPassword123")
        reset_res = self.client.post(
            f"/api/users/{worker_id}/reset-password/",
            {"password": "NewWorkerPassword456"},
            format="json",
        )
        self.assertEqual(reset_res.status_code, status.HTTP_200_OK)

        # Old worker access token is now rejected
        worker_client = APIClient()
        worker_client.credentials(HTTP_AUTHORIZATION=f"Bearer {worker_tokens['access']}")
        self.assertEqual(worker_client.get("/api/auth/me/").status_code, status.HTTP_401_UNAUTHORIZED)

        # New password works
        new_tokens = self._login("new_worker", "NewWorkerPassword456")
        worker_client.credentials(HTTP_AUTHORIZATION=f"Bearer {new_tokens['access']}")
        self.assertEqual(worker_client.get("/api/auth/me/").status_code, status.HTTP_200_OK)

        # Admin assigns AUDITOR role
        self._auth_as("admin_user", "AdminPassword123")
        patch_res = self.client.patch(
            f"/api/users/{worker_id}/",
            {"role": User.Role.AUDITOR},
            format="json",
        )
        self.assertEqual(patch_res.status_code, status.HTTP_200_OK)
        self.assertEqual(patch_res.json()["role"], User.Role.AUDITOR)

        # Admin cannot delete self
        self_delete = self.client.delete(f"/api/users/{self.admin.id}/")
        self.assertEqual(self_delete.status_code, status.HTTP_400_BAD_REQUEST)

        # Admin removes worker access
        del_res = self.client.delete(f"/api/users/{worker_id}/")
        self.assertEqual(del_res.status_code, status.HTTP_200_OK)
        self.assertFalse(User.objects.filter(pk=worker_id).exists())

    def test_auditor_dashboard_returns_7_days_and_live_today(self):
        self._auth_as("tech_user", "TechPassword123")
        self.client.post(
            "/api/warehouse/load/",
            {
                "pallet_number": "PLT-77",
                "barcode": "BC-77",
                "item_name": "Sensors",
                "quantity": 20,
                "destination_location": "C3",
            },
            format="json",
        )

        self._auth_as("auditor_user", "AuditorPassword123")
        res = self.client.get("/api/auditor/dashboard/")
        self.assertEqual(res.status_code, status.HTTP_200_OK)
        data = res.json()
        self.assertEqual(data["summary"]["occupied_count"], 1)
        self.assertEqual(data["summary"]["free_count"], 23)
        self.assertEqual(len(data["history"]), 7)
        self.assertTrue(data["history"][-1]["is_today"])
        self.assertEqual(data["history"][-1]["occupied_count"], 1)
        self.assertEqual(len(data["active_pallets"]), 1)
        self.assertEqual(len(data["recent_movements"]), 1)


class SeedDemoCommandTests(TestCase):
    def test_seed_demo_is_idempotent_and_uses_eval_env(self):
        env_vars = {
            "EVAL_ADMIN_USERNAME": "eval_admin",
            "EVAL_ADMIN_PASSWORD": "EvalAdminPassword123!",
            "EVAL_AUDITOR_USERNAME": "eval_auditor",
            "EVAL_AUDITOR_PASSWORD": "EvalAuditorPassword123!",
            "EVAL_TECHNICIAN_USERNAME": "eval_tech",
            "EVAL_TECHNICIAN_PASSWORD": "EvalTechPassword123!",
        }
        with patch.dict(os.environ, env_vars):
            call_command("seed_demo")

        self.assertEqual(WarehouseLocation.objects.count(), 25)
        self.assertEqual(Shuttle.objects.count(), 1)
        self.assertEqual(Pallet.objects.filter(status=Pallet.Status.STORED).count(), 8)
        self.assertEqual(DailyOccupancySnapshot.objects.count(), 7)
        self.assertEqual(User.objects.get(username="eval_admin").role, User.Role.ADMIN)
        self.assertEqual(User.objects.get(username="eval_auditor").role, User.Role.AUDITOR)
        self.assertEqual(User.objects.get(username="eval_tech").role, User.Role.TECHNICIAN)

        # Add a non-demo pallet, then re-run seed_demo -> must not duplicate or wipe
        loc = WarehouseLocation.objects.get(code="E5")
        Pallet.objects.create(
            pallet_number="CUSTOM-1",
            barcode="BC-CUSTOM-1",
            item_name="Custom Item",
            quantity=5,
            location=loc,
            status=Pallet.Status.STORED,
        )

        with patch.dict(os.environ, env_vars):
            call_command("seed_demo")

        self.assertEqual(User.objects.filter(username="eval_admin").count(), 1)
        self.assertEqual(Pallet.objects.filter(status=Pallet.Status.STORED).count(), 9)
        self.assertTrue(Pallet.objects.filter(pallet_number="CUSTOM-1", status=Pallet.Status.STORED).exists())
