# sbkazlib.py
import os
import time
import uuid
import json
import logging
from dataclasses import dataclass
from typing import List, Optional, Dict, Any

import msal
import requests


logger = logging.getLogger(__name__)


@dataclass
class RetryConfig:
    max_attempts: int = 5
    initial_delay_seconds: float = 2.0
    backoff_factor: float = 2.0


class AzureAuthManager:
    """
    Handles authentication against Azure AD using MSAL PublicClientApplication
    with Device Code flow.
    """

    def __init__(
        self,
        client_id: str,
        tenant_name: str,
        token_cache_path: Optional[str] = None,
    ) -> None:
        if not client_id:
            raise ValueError("client_id is required for AzureAuthManager")

        self.client_id = client_id
        self.tenant_name = tenant_name
        self.authority = f"https://login.microsoftonline.com/{tenant_name}"
        self.token_cache_path = token_cache_path

        if token_cache_path:
            self.cache = msal.SerializableTokenCache()
            if os.path.exists(token_cache_path):
                try:
                    with open(token_cache_path, "r") as f:
                        self.cache.deserialize(f.read())
                except Exception:
                    logger.warning("Failed to deserialize token cache, starting fresh")
            self.app = msal.PublicClientApplication(
                client_id=self.client_id,
                authority=self.authority,
                token_cache=self.cache,
            )
        else:
            self.cache = None
            self.app = msal.PublicClientApplication(
                client_id=self.client_id,
                authority=self.authority,
            )

    def _save_cache(self) -> None:
        if self.cache and self.token_cache_path:
            with open(self.token_cache_path, "w") as f:
                f.write(self.cache.serialize())

    def acquire_token(self, scopes: List[str]) -> str:
      """
      Acquire an access token for the given scopes.
      Uses device code flow if necessary.
      """
      scopes = list(scopes)

      # Try to use an existing account from the cache
      account = None
      accounts = self.app.get_accounts()
      if accounts:
          account = accounts[0]

      result = None
      if account:
          result = self.app.acquire_token_silent(scopes, account=account)

      if not result:
          logger.info("No suitable token found in cache, starting device code flow")
          flow = self.app.initiate_device_flow(scopes=scopes)
          if "user_code" not in flow:
              raise RuntimeError(f"Failed to create device flow: {flow}")
          print(flow["message"])
          result = self.app.acquire_token_by_device_flow(flow)

      if "access_token" not in result:
          raise RuntimeError(f"Could not acquire token: {result.get('error_description')}")

      self._save_cache()
      return result["access_token"]


class AzureHttpClient:
    """
    Minimal HTTP client that injects Azure AD bearer tokens into each request.
    """

    def __init__(
        self,
        auth_manager: AzureAuthManager,
        scopes: List[str],
        base_url: str,
        retry_config: Optional[RetryConfig] = None,
        logger_: Optional[logging.Logger] = None,
    ) -> None:
        self.auth_manager = auth_manager
        self.scopes = scopes
        self.base_url = base_url.rstrip("/")
        self.retry_config = retry_config or RetryConfig()
        self.logger = logger_ or logger

    def _request(self, method: str, path: str, **kwargs) -> requests.Response:
        url = self.base_url + path
        headers = kwargs.pop("headers", {}) or {}
        token = self.auth_manager.acquire_token(self.scopes)
        headers["Authorization"] = f"Bearer {token}"
        headers.setdefault("Content-Type", "application/json")

        attempt = 1
        delay = self.retry_config.initial_delay_seconds

        while True:
            try:
                response = requests.request(method, url, headers=headers, **kwargs)
            except requests.RequestException as exc:
                if attempt >= self.retry_config.max_attempts:
                    raise
                self.logger.warning(
                    "HTTP %s %s failed with exception %s, retrying in %.1fs (attempt %s/%s)",
                    method,
                    url,
                    exc,
                    delay,
                    attempt,
                    self.retry_config.max_attempts,
                )
                time.sleep(delay)
                attempt += 1
                delay *= self.retry_config.backoff_factor
                continue

            if response.status_code in {429, 500, 502, 503, 504} and attempt < self.retry_config.max_attempts:
                self.logger.warning(
                    "HTTP %s %s returned %s, retrying in %.1fs (attempt %s/%s)",
                    method,
                    url,
                    response.status_code,
                    delay,
                    attempt,
                    self.retry_config.max_attempts,
                )
                time.sleep(delay)
                attempt += 1
                delay *= self.retry_config.backoff_factor
                continue

            return response

    def get(self, path: str, **kwargs) -> requests.Response:
        return self._request("GET", path, **kwargs)

    def put(self, path: str, **kwargs) -> requests.Response:
        return self._request("PUT", path, **kwargs)

    def post(self, path: str, **kwargs) -> requests.Response:
        return self._request("POST", path, **kwargs)

    def patch(self, path: str, **kwargs) -> requests.Response:
        return self._request("PATCH", path, **kwargs)


class ManagementGroupManager:
    """
    Creates and manages Azure management groups in an idempotent way.
    """

    API_VERSION = "2021-04-01"

    def __init__(self, mgmt_client: AzureHttpClient, logger_: Optional[logging.Logger] = None) -> None:
        self.client = mgmt_client
        self.logger = logger_ or logger

    def get_management_group(self, group_id: str) -> Optional[Dict[str, Any]]:
        path = f"/providers/Microsoft.Management/managementGroups/{group_id}"
        resp = self.client.get(path, params={"api-version": self.API_VERSION})
        if resp.status_code == 404:
            return None
        resp.raise_for_status()
        return resp.json()

    def ensure_management_group(
        self,
        group_id: str,
        display_name: str,
        parent_group_id: Optional[str] = None,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        existing = self.get_management_group(group_id)
        if existing:
            self.logger.info("Management group '%s' already exists, skipping creation", group_id)
            return existing

        self.logger.info("Management group '%s' does not exist, creating it", group_id)

        if dry_run:
            self.logger.info(
                "[DRY-RUN] Would create management group '%s' with displayName '%s' under parent '%s'",
                group_id,
                display_name,
                parent_group_id,
            )
            return {
                "name": group_id,
                "displayName": display_name,
                "id": f"/providers/Microsoft.Management/managementGroups/{group_id}",
            }

        body: Dict[str, Any] = {
            "name": group_id,
            "properties": {
                "displayName": display_name,
            },
        }
        if parent_group_id:
            body["properties"]["details"] = {
                "parent": {
                    "id": f"/providers/Microsoft.Management/managementGroups/{parent_group_id}"
                }
            }

        path = f"/providers/Microsoft.Management/managementGroups/{group_id}"
        resp = self.client.put(path, params={"api-version": self.API_VERSION}, data=json.dumps(body))
        if resp.status_code not in (200, 201, 202):
            resp.raise_for_status()

        # Wait for eventual consistency / propagation
        retry_delay = 5
        max_attempts = 10
        for attempt in range(1, max_attempts + 1):
            mg = self.get_management_group(group_id)
            if mg:
                return mg
            self.logger.info(
                "Management group '%s' not visible yet, waiting %ss (attempt %s/%s)",
                group_id,
                retry_delay,
                attempt,
                max_attempts,
            )
            time.sleep(retry_delay)

        raise RuntimeError(f"Management group '{group_id}' was not visible after creation attempts")

    def ensure_customer_hierarchy(
        self,
        customer_short_name: str,
        root_parent_group_id: str = "sbk-customers-mg",
        dry_run: bool = False,
    ) -> Dict[str, Dict[str, Any]]:
        """
        Ensure the following hierarchy exists under the given root parent:

        root_parent_group_id
          |_ sbk-{customer_short_name}-mg
             |_ sbk-{customer_short_name}-nprd-mg (displayName 'nprd')
             |_ sbk-{customer_short_name}-prd-mg  (displayName 'prd')
             |_ sbk-{customer_short_name}-mgmt-mg (displayName 'mgmt')

        Returns a mapping with created/existing management groups.
        """
        groups: Dict[str, Dict[str, Any]] = {}

        customer_group_id = f"sbk-{customer_short_name}-mg"
        groups["customer_root"] = self.ensure_management_group(
            customer_group_id,
            display_name=customer_group_id,
            parent_group_id=root_parent_group_id,
            dry_run=dry_run,
        )

        for suffix, display_name in (("nprd", "nprd"), ("prd", "prd"), ("mgmt", "mgmt")):
            child_group_id = f"sbk-{customer_short_name}-{suffix}-mg"
            key = f"{suffix}_group"
            groups[key] = self.ensure_management_group(
                child_group_id,
                display_name=display_name,
                parent_group_id=customer_group_id,
                dry_run=dry_run,
            )

        return groups


class EntraIdManager:
    """
    Manages Entra ID (Azure AD) groups, users and role assignments.
    """

    ROLE_API_VERSION = "2018-01-01-preview"

    def __init__(
        self,
        graph_client: AzureHttpClient,
        mgmt_client: AzureHttpClient,
        logger_: Optional[logging.Logger] = None,
    ) -> None:
        self.graph = graph_client
        self.mgmt = mgmt_client
        self.logger = logger_ or logger

    # -------- Groups --------

    def get_group_by_display_name(self, display_name: str) -> Optional[Dict[str, Any]]:
        # Filter by displayName; assumes unique name for this scenario.
        params = {"$filter": f"displayName eq '{display_name}'"}
        resp = self.graph.get("/groups", params=params)
        resp.raise_for_status()
        data = resp.json()
        values = data.get("value", [])
        return values[0] if values else None

    def ensure_group(
        self,
        display_name: str,
        description: str = "",
        security_enabled: bool = True,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        existing = self.get_group_by_display_name(display_name)
        if existing:
            self.logger.info("Group '%s' already exists, skipping creation", display_name)
            return existing

        if dry_run:
            self.logger.info("[DRY-RUN] Would create Entra ID group '%s'", display_name)
            return {
                "id": str(uuid.uuid4()),
                "displayName": display_name,
                "description": description,
            }

        body = {
            "displayName": display_name,
            "mailEnabled": False,
            "mailNickname": display_name.replace(" ", "_"),
            "securityEnabled": security_enabled,
            "description": description,
        }
        resp = self.graph.post("/groups", data=json.dumps(body))
        resp.raise_for_status()
        return resp.json()

    # -------- Role assignments --------

    def _get_role_definition_id_by_name(self, role_name: str, scope: str) -> str:
        """
        Look up a role definition ID by its role name at the given scope.
        """
        path = f"{scope}/providers/Microsoft.Authorization/roleDefinitions"
        params = {
            "api-version": self.ROLE_API_VERSION,
            "$filter": f"roleName eq '{role_name}'",
        }
        resp = self.mgmt.get(path, params=params)
        resp.raise_for_status()
        data = resp.json()
        values = data.get("value", [])
        if not values:
            raise RuntimeError(f"Role '{role_name}' not found at scope '{scope}'")
        return values[0]["id"]

    def ensure_role_assignment(
        self,
        principal_object_id: str,
        role_name: str,
        scope: str,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Ensure that the given principal has the given role at the specified scope.
        Idempotent: if the role assignment already exists, it will not create a duplicate.
        """
        role_definition_id = self._get_role_definition_id_by_name(role_name, scope)
        assignment_id = str(uuid.uuid4())
        path = f"{scope}/providers/Microsoft.Authorization/roleAssignments/{assignment_id}"

        if dry_run:
            self.logger.info(
                "[DRY-RUN] Would assign role '%s' (%s) to principal '%s' on scope '%s'",
                role_name,
                role_definition_id,
                principal_object_id,
                scope,
            )
            return {
                "name": assignment_id,
                "properties": {
                    "roleDefinitionId": role_definition_id,
                    "principalId": principal_object_id,
                    "scope": scope,
                },
            }

        body = {
            "properties": {
                "roleDefinitionId": role_definition_id,
                "principalId": principal_object_id,
                "principalType": "Group",
            }
        }

        params = {"api-version": self.ROLE_API_VERSION}

        # Retry because of propagation (group may not be visible immediately)
        retry_delay = 5
        max_attempts = 10
        for attempt in range(1, max_attempts + 1):
            resp = self.mgmt.put(path, params=params, data=json.dumps(body))
            if resp.status_code in (200, 201):
                self.logger.info(
                    "Role '%s' successfully assigned to principal '%s' at scope '%s'",
                    role_name,
                    principal_object_id,
                    scope,
                )
                return resp.json()
            if resp.status_code == 409:
                # Conflict usually means role assignment already exists for this principal/role/scope
                self.logger.info(
                    "Role assignment for '%s' on '%s' already exists (HTTP 409), treating as success",
                    role_name,
                    scope,
                )
                return resp.json() if resp.text else {
                    "name": assignment_id,
                    "properties": {
                        "roleDefinitionId": role_definition_id,
                        "principalId": principal_object_id,
                        "scope": scope,
                    },
                }

            # For 400/404 we retry as they may be caused by propagation delays
            if resp.status_code in (400, 404) and attempt < max_attempts:
                self.logger.warning(
                    "Role assignment failed with status %s, retrying in %ss (attempt %s/%s). "
                    "Response: %s",
                    resp.status_code,
                    retry_delay,
                    attempt,
                    max_attempts,
                    resp.text,
                )
                time.sleep(retry_delay)
                retry_delay *= 2
                continue

            resp.raise_for_status()

        raise RuntimeError(
            f"Failed to assign role '{role_name}' to principal '{principal_object_id}' after {max_attempts} attempts"
        )

    def ensure_log_analytics_readers_group_for_customer(
        self,
        customer_short_name: str,
        subscription_id_mgmt: str,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        """
        Ensure the AD group 'sbk-azrbac-{customer_short_name}-mgmt-readers-grp' exists
        and has the roles 'Log Analytics Data Reader' and 'Log Analytics Reader'
        on the management subscription.
        """
        group_name = f"sbk-azrbac-{customer_short_name}-mgmt-readers-grp"
        group = self.ensure_group(display_name=group_name, dry_run=dry_run)
        group_id = group["id"]

        scope = f"/subscriptions/{subscription_id_mgmt}"
        for role_name in ("Log Analytics Data Reader", "Log Analytics Reader"):
            self.ensure_role_assignment(
                principal_object_id=group_id,
                role_name=role_name,
                scope=scope,
                dry_run=dry_run,
            )

        return group

    # -------- Users --------

    def get_user_by_upn(self, user_principal_name: str) -> Optional[Dict[str, Any]]:
        # Try direct lookup
        path = f"/users/{user_principal_name}"
        resp = self.graph.get(path)
        if resp.status_code == 404:
            return None
        if resp.status_code >= 400:
            resp.raise_for_status()
        return resp.json()

    def create_user(
        self,
        first_name: str,
        last_name: str,
        tenant_name: str,
        password: str,
        dry_run: bool = False,
    ) -> Dict[str, Any]:
        upn = f"{first_name}.{last_name}@{tenant_name}"

        existing = self.get_user_by_upn(upn)
        if existing:
            self.logger.info("User '%s' already exists, skipping creation", upn)
            return existing

        mail_nickname = f"{first_name}.{last_name}".replace(" ", "").lower()
        display_name = f"{first_name} {last_name}"

        if dry_run:
            self.logger.info(
                "[DRY-RUN] Would create Entra ID user '%s' with displayName '%s'",
                upn,
                display_name,
            )
            return {
                "id": str(uuid.uuid4()),
                "userPrincipalName": upn,
                "displayName": display_name,
                "mailNickname": mail_nickname,
            }

        body = {
            "accountEnabled": True,
            "displayName": display_name,
            "mailNickname": mail_nickname,
            "userPrincipalName": upn,
            "passwordProfile": {
                "password": password,
                "forceChangePasswordNextSignIn": True,
                "forceChangePasswordNextSignInWithMfa": True,
            },
        }

        resp = self.graph.post("/users", data=json.dumps(body))
        resp.raise_for_status()
        return resp.json()
