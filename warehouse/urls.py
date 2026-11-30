"""URL routing for the warehouse REST API."""

from django.urls import path

from warehouse.views import (
    AuditorDashboardView,
    CurrentUserView,
    HealthView,
    LoadPalletView,
    LoginView,
    RefreshTokenView,
    ShuttleStatusView,
    UnloadPalletView,
    UserDetailView,
    UserListCreateView,
    UserPasswordResetView,
    WarehouseStateView,
)

urlpatterns = [
    path("health/", HealthView.as_view(), name="api-health"),
    path("auth/login/", LoginView.as_view(), name="auth-login"),
    path("auth/refresh/", RefreshTokenView.as_view(), name="auth-refresh"),
    path("auth/me/", CurrentUserView.as_view(), name="auth-me"),
    path("warehouse/", WarehouseStateView.as_view(), name="warehouse-state"),
    path("warehouse/load/", LoadPalletView.as_view(), name="warehouse-load"),
    path("warehouse/unload/", UnloadPalletView.as_view(), name="warehouse-unload"),
    path("shuttle/", ShuttleStatusView.as_view(), name="shuttle-status"),
    path("auditor/dashboard/", AuditorDashboardView.as_view(), name="auditor-dashboard"),
    path("users/", UserListCreateView.as_view(), name="user-list-create"),
    path("users/<int:user_id>/", UserDetailView.as_view(), name="user-detail"),
    path(
        "users/<int:user_id>/reset-password/",
        UserPasswordResetView.as_view(),
        name="user-reset-password",
    ),
]
