"""Public page API of the demo (re-exports grouped page modules)."""
from __future__ import annotations

from pages_app import app_detail
from pages_common import DEMO_USERS, demo_accounts
from pages_home import (
    apps_list, dashboard, landing, new_app_page, notifications_page, search_page, sign_page,
    signing_queue_page,
)
from pages_staff import audit_events, audit_page, integration_page, tenants_page
from pages_support import support_list, support_new, ticket_page
from pages_verify import verify_page

__all__ = [
    "DEMO_USERS", "app_detail", "apps_list", "audit_events", "audit_page", "dashboard",
    "demo_accounts", "integration_page", "landing", "new_app_page", "notifications_page",
    "search_page", "sign_page", "signing_queue_page", "support_list", "support_new",
    "tenants_page", "ticket_page", "verify_page",
]
