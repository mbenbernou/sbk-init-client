# sbkclientinit.py
#!/usr/bin/env python3
"""
Main script to initialize SBK client resources in Azure and Entra ID.

This script is idempotent:
- Management groups are only created if they do not already exist.
- The Entra ID readers group is only created if it does not already exist.
- Role assignments handle conflicts and will not create duplicates.
- The Entra ID user is only created if it does not already exist.

It can also retry operations that may be affected by propagation delays,
and supports a dry-run mode to test the workflow without changing anything.
"""

import argparse
import logging
import os
import secrets
import string
from typing import Tuple

from sbkazlib import (
    AzureAuthManager,
    AzureHttpClient,
    RetryConfig,
    ManagementGroupManager,
    EntraIdManager,
)
from sbkportlib import SBKPortDbClient


# Default tenant name (can be overridden by CLI argument)
TENANT_NAME = "benbernougmail.onmicrosoft.com"


def configure_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(asctime)s [%(levelname)s] %(name)s - %(message)s",
    )


def generate_password(length: int = 17) -> str:
    """
    Generates a random password of the requested length.
    Includes upper/lowercase letters, digits and a limited set of symbols
    to keep it compatible with most password policies.
    """
    alphabet = (
        string.ascii_lowercase
        + string.ascii_uppercase
        + string.digits
        + "!@#$%^&*()-_=+"
    )
    return "".join(secrets.choice(alphabet) for _ in range(length))


def get_sbk_user_data_for_client(
    db_client: SBKPortDbClient, enterprise_code: str
) -> Tuple[int, str, str, str]:
    """
    Fetches the requester user associated with a client and returns:
    (user_id, first_name, last_name, email)

    Raises RuntimeError if the client or user cannot be found.
    """
    client_row = db_client.get_client_requester_user(enterprise_code)
    if client_row is None:
        raise RuntimeError(f"No client found in SBK DB with enterprise_code '{enterprise_code}'")

    user_id, billing_profile = client_row
    # billing_profile is currently not used here but may be useful later.

    user_data = db_client.get_user_by_id(user_id)
    if user_data is None:
        raise RuntimeError(f"No user found in SBK DB with id '{user_id}'")

    first_name = user_data.get("first_name")
    last_name = user_data.get("last_name")
    email = user_data.get("email")

    if not all([first_name, last_name, email]):
        raise RuntimeError(f"User record {user_id} is missing required fields")

    return user_id, first_name, last_name, email


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize SBK client Azure resources")
    parser.add_argument(
        "--company-name",
        required=True,
        help="Short name of the customer / enterprise_code (e.g. 'novak')",
    )
    parser.add_argument(
        "--tenant-name",
        default=TENANT_NAME,
        help=f"Azure AD tenant name (default: {TENANT_NAME})",
    )
    parser.add_argument(
        "--subscription-id-mgmt",
        required=True,
        help="Azure subscription ID for the 'mgmt' subscription (e.g. for 'sbk-cust-<client>-mgmt')",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="If set, do not make any changes in Azure or Entra ID (read-only where possible)",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Enable verbose / debug logging",
    )
    parser.add_argument(
        "--token-cache-file",
        default=os.path.expanduser("~/.sbk_msal_cache.bin"),
        help="Path to the MSAL token cache file",
    )

    args = parser.parse_args()

    configure_logging(verbose=args.verbose)
    log = logging.getLogger("sbkclientinit")

    company_name = args.company_name
    tenant_name = args.tenant_name
    subscription_id_mgmt = args.subscription_id_mgmt
    dry_run = args.dry_run

    log.info("Starting SBK client initialization for company '%s' (dry-run=%s)", company_name, dry_run)

    # Azure AD application (public client) ID must be provided in the environment
    client_id = os.getenv("AZURE_CLIENT_ID")
    if not client_id:
        raise RuntimeError("AZURE_CLIENT_ID environment variable is not set")

    # Initialize authentication and HTTP clients
    auth_manager = AzureAuthManager(
        client_id=client_id,
        tenant_name=tenant_name,
        token_cache_path=args.token_cache_file,
    )

    retry_config = RetryConfig()

    mgmt_client = AzureHttpClient(
        auth_manager=auth_manager,
        scopes=["https://management.azure.com/.default"],
        base_url="https://management.azure.com",
        retry_config=retry_config,
    )

    graph_client = AzureHttpClient(
        auth_manager=auth_manager,
        scopes=["https://graph.microsoft.com/.default"],
        base_url="https://graph.microsoft.com/v1.0",
        retry_config=retry_config,
    )

    mgmt_group_mgr = ManagementGroupManager(mgmt_client)
    entra_mgr = EntraIdManager(graph_client, mgmt_client)

    # --- Step 1: Create management group hierarchy ---

    log.info("Ensuring management group hierarchy exists")
    mg_hierarchy = mgmt_group_mgr.ensure_customer_hierarchy(
        customer_short_name=company_name,
        root_parent_group_id="sbk-customers-mg",
        dry_run=dry_run,
    )
    log.debug("Management group hierarchy: %s", mg_hierarchy)

    # --- Step 2: Create Entra ID group and role assignments ---

    log.info("Ensuring Entra ID readers group and role assignments for management subscription")
    readers_group = entra_mgr.ensure_log_analytics_readers_group_for_customer(
        customer_short_name=company_name,
        subscription_id_mgmt=subscription_id_mgmt,
        dry_run=dry_run,
    )
    log.debug("Readers group: %s", readers_group)

    # --- Step 3: Create Entra ID user from SBK portal DB ---

    log.info("Connecting to SBK portal PostgreSQL database")
    db_client = SBKPortDbClient()

    log.info("Fetching requester user for SBK client '%s'", company_name)
    user_id, first_name, last_name, email = get_sbk_user_data_for_client(
        db_client=db_client,
        enterprise_code=company_name,
    )
    log.info(
        "SBK requester user: id=%s, first_name=%s, last_name=%s, email=%s",
        user_id,
        first_name,
        last_name,
        email,
    )

    password = generate_password(length=17)
    log.info("Generated random password for new Entra ID user (not logged for security reasons)")

    log.info("Ensuring Entra ID user exists in tenant '%s'", tenant_name)
    user = entra_mgr.create_user(
        first_name=first_name,
        last_name=last_name,
        tenant_name=tenant_name,
        password=password,
        dry_run=dry_run,
    )
    log.debug("User result: %s", user)

    db_client.close()

    log.info("SBK client initialization workflow for '%s' completed (dry-run=%s)", company_name, dry_run)


if __name__ == "__main__":
    main()
