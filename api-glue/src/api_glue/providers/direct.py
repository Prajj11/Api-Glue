"""Native HTTP provider adapters (Linear GraphQL, Discord webhook REST, GitHub REST)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from typing import Any

import httpx

from api_glue.config import Settings
from api_glue.core.models import Operation, ProviderReceipt, Transport
from api_glue.providers.base import (
    AmbiguousOutcome,
    AuthBlocked,
    DiscordAdapter,
    GitHubAdapter,
    KnownRejection,
    LinearAdapter,
    ProviderError,
    RateLimited,
    VerificationFailed,
)

LINEAR_GRAPHQL_URL = "https://api.linear.app/graphql"
DISCORD_API_BASE = "https://discord.com/api/v10"
GITHUB_API_BASE = "https://api.github.com"

LINEAR_CREATE_MUTATION = """
mutation IssueCreate($teamId: String!, $title: String!, $description: String) {
  issueCreate(input: {teamId: $teamId, title: $title, description: $description}) {
    success
    issue { id identifier title description url team { id name } }
  }
}
"""
LINEAR_GET_QUERY = """
query Issue($id: String!) {
  issue(id: $id) { id identifier title description url team { id name } }
}
"""
LINEAR_VIEWER_QUERY = "query Viewer { viewer { id name } }"


def _timeout() -> httpx.Timeout:
    return httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)


def _safe_body_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    message = payload.get("message") if isinstance(payload, dict) else None
    if isinstance(message, str):
        cleaned = re.sub(r"https?://\S+", "[redacted-url]", message)
        return f"HTTP {response.status_code}: {cleaned[:160]}"
    return f"HTTP {response.status_code}"


def _retry_after(response: httpx.Response) -> float:
    header = response.headers.get("Retry-After")
    if header:
        try:
            return float(header)
        except ValueError:
            pass
    try:
        payload = response.json()
        if isinstance(payload, dict) and isinstance(payload.get("retry_after"), (int, float)):
            return float(payload["retry_after"])
    except ValueError:
        pass
    return 1.0


class DirectLinearAdapter(LinearAdapter):
    """Direct Linear GraphQL adapter; API-Glue wraps every response in typed receipts."""

    transport = Transport.DIRECT

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._client = client

    def _post_graphql(self, query: str, variables: dict[str, Any], *, write: bool) -> dict[str, Any]:
        if not (self.settings.linear_api_key and self.settings.linear_api_key.get_secret_value()):
            raise AuthBlocked("LINEAR_API_KEY is not configured")
        if not self.settings.linear_team_id:
            raise AuthBlocked("LINEAR_TEAM_ID is not configured")
        headers = {
            "Authorization": self.settings.linear_api_key.get_secret_value(),
            "Content-Type": "application/json",
        }
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=_timeout(), follow_redirects=False)
        try:
            response = client.post(
                LINEAR_GRAPHQL_URL,
                headers=headers,
                json={"query": query, "variables": variables},
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if write:
                raise AmbiguousOutcome(
                    "Linear write response was lost; outcome unknown and reconciliation is required",
                    code="linear_response_lost",
                ) from exc
            raise ProviderError("Linear read failed due to a network error", code="linear_read_failed") from exc
        finally:
            if owns_client:
                client.close()

        if response.status_code in {401, 403}:
            raise AuthBlocked(f"Linear denied access ({_safe_body_message(response)})")
        if response.status_code == 429:
            raise RateLimited(_retry_after(response), "Linear rate limit reached")
        if response.status_code >= 500:
            if write:
                raise AmbiguousOutcome(
                    f"Linear returned {response.status_code} during a write; outcome unknown",
                    code="linear_server_uncertain",
                )
            raise ProviderError(f"Linear read failed ({_safe_body_message(response)})", code="linear_read_failed")
        if response.status_code >= 400:
            if write:
                raise KnownRejection(f"Linear rejected the request ({_safe_body_message(response)})")
            raise ProviderError(f"Linear read failed ({_safe_body_message(response)})", code="linear_read_failed")
        try:
            payload = response.json()
        except ValueError as exc:
            if write:
                raise AmbiguousOutcome(
                    "Linear returned a non-JSON body during a write; outcome unknown",
                    code="linear_invalid_response",
                ) from exc
            raise ProviderError("Linear returned a non-JSON body", code="linear_read_failed") from exc
        if not isinstance(payload, dict):
            raise ProviderError("Linear returned an unexpected response shape", code="linear_read_failed")
        errors = payload.get("errors")
        data = payload.get("data")
        if errors:
            message = "Linear GraphQL error"
            if isinstance(errors, list) and errors and isinstance(errors[0], dict):
                message = str(errors[0].get("message") or message)[:180]
            if write:
                if isinstance(data, dict) and any(value is not None for value in data.values()):
                    raise AmbiguousOutcome(
                        f"Linear returned a partial GraphQL result with errors: {message}",
                        code="linear_partial_graphql",
                    )
                raise KnownRejection(f"Linear rejected the mutation: {message}", code="linear_graphql_error")
            raise ProviderError(f"Linear GraphQL read error: {message}", code="linear_read_failed")
        if not isinstance(data, dict):
            raise ProviderError("Linear response missing data", code="linear_read_failed")
        return data

    def create_issue(
        self,
        *,
        effect_key: str,
        team_alias: str,
        title: str,
        description: str,
        marker: str,
        run_id: str,
        step_id: str,
    ) -> ProviderReceipt:
        del effect_key, run_id, step_id
        data = self._post_graphql(
            LINEAR_CREATE_MUTATION,
            {"teamId": self.settings.linear_team_id, "title": title, "description": description},
            write=True,
        )
        result = data.get("issueCreate")
        if not isinstance(result, dict):
            raise AmbiguousOutcome("Linear mutation response missing issueCreate", code="linear_partial_graphql")
        if result.get("success") is not True:
            raise KnownRejection("Linear issueCreate returned success=false", code="linear_create_rejected")
        issue = result.get("issue")
        if not isinstance(issue, dict) or not issue.get("id") or not issue.get("url"):
            raise AmbiguousOutcome(
                "Linear issueCreate succeeded without a usable ID/URL; outcome requires reconciliation",
                code="linear_partial_graphql",
            )
        provider_id = str(issue["id"])
        identifier = str(issue.get("identifier") or provider_id)
        raw_team = issue.get("team")
        team: dict[str, Any] = raw_team if isinstance(raw_team, dict) else {}
        return ProviderReceipt(
            operation=Operation.LINEAR_CREATE,
            transport=Transport.DIRECT,
            provider_id=provider_id,
            provider_url=str(issue["url"]),
            raw_response={
                "id": provider_id,
                "identifier": identifier,
                "title": str(issue.get("title") or title),
                "description_marker_present": marker in str(issue.get("description") or ""),
                "team_id": team.get("id"),
                "team_name": team.get("name"),
                "team_alias": team_alias,
                "marker": marker,
                "url": str(issue["url"]),
                "http_status": 200,
            },
            verified_at=datetime.now(UTC),
        )

    def get_issue(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_team_alias: str,
        expected_title: str | None = None,
    ) -> ProviderReceipt:
        data = self._post_graphql(LINEAR_GET_QUERY, {"id": provider_id}, write=False)
        issue = data.get("issue")
        if not isinstance(issue, dict):
            raise VerificationFailed("Linear issue was not found by ID", code="linear_not_found")
        description = str(issue.get("description") or "")
        if expected_marker not in description:
            raise VerificationFailed("Linear issue description does not contain the approved source marker")
        raw_team = issue.get("team")
        team: dict[str, Any] = raw_team if isinstance(raw_team, dict) else {}
        if str(team.get("id") or "") != self.settings.linear_team_id:
            raise VerificationFailed("Linear issue team does not match the approved team")
        if expected_title is not None and str(issue.get("title") or "") != expected_title:
            raise VerificationFailed("Linear issue title does not match the approved title")
        if not issue.get("id") or not issue.get("url"):
            raise VerificationFailed("Linear issue is missing required ID or URL", code="linear_missing_fields")
        return ProviderReceipt(
            operation=Operation.LINEAR_CREATE,
            transport=Transport.DIRECT,
            provider_id=str(issue["id"]),
            provider_url=str(issue["url"]),
            raw_response={
                "id": str(issue["id"]),
                "identifier": str(issue.get("identifier") or issue["id"]),
                "title": issue.get("title"),
                "team_id": team.get("id"),
                "team_name": team.get("name"),
                "team_alias": expected_team_alias,
                "marker": expected_marker,
                "url": str(issue["url"]),
                "read_back_verified": True,
                "http_status": 200,
            },
            verified_at=datetime.now(UTC),
        )

    def probe(self) -> dict[str, Any]:
        data = self._post_graphql(LINEAR_VIEWER_QUERY, {}, write=False)
        raw_viewer = data.get("viewer")
        viewer: dict[str, Any] = raw_viewer if isinstance(raw_viewer, dict) else {}
        return {"ok": bool(viewer.get("id")), "response_class": "200", "account_alias": viewer.get("name") or "linear"}


class DirectDiscordAdapter(DiscordAdapter):
    """Direct Discord incoming-webhook adapter with wait=true and read-back."""

    transport = Transport.DIRECT

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._client = client

    def _webhook_url(self) -> str:
        parts = self.settings.discord_webhook_parts()
        if parts is None:
            raise AuthBlocked("DISCORD_WEBHOOK_URL is not configured with a valid webhook ID and token")
        webhook_id, token = parts
        return f"{DISCORD_API_BASE}/webhooks/{webhook_id}/{token}"

    def _request(
        self,
        method: str,
        url: str,
        *,
        write: bool,
        json_body: dict[str, Any] | None = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=_timeout(), follow_redirects=False)
        try:
            response = client.request(method, url, json=json_body, params=params)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            if write:
                raise AmbiguousOutcome(
                    "Discord write response was lost; outcome unknown and reconciliation is required",
                    code="discord_response_lost",
                ) from exc
            raise ProviderError("Discord read failed due to a network error", code="discord_read_failed") from exc
        finally:
            if owns_client:
                client.close()
        if response.status_code in {401, 403}:
            raise AuthBlocked(f"Discord denied the webhook request ({_safe_body_message(response)})")
        if response.status_code == 429:
            raise RateLimited(_retry_after(response), "Discord rate limit reached")
        if response.status_code >= 500:
            if write:
                raise AmbiguousOutcome(
                    f"Discord returned {response.status_code} during a write; outcome unknown",
                    code="discord_server_uncertain",
                )
            raise ProviderError(f"Discord read failed ({_safe_body_message(response)})", code="discord_read_failed")
        if response.status_code >= 400:
            if write:
                code = "discord_webhook_not_found" if response.status_code == 404 else "discord_content_rejected"
                raise KnownRejection(
                    f"Discord rejected the message ({_safe_body_message(response)})", code=code
                )
            raise ProviderError(f"Discord read failed ({_safe_body_message(response)})", code="discord_read_failed")
        return response

    def send_message(
        self,
        *,
        effect_key: str,
        channel_alias: str,
        content: str,
        marker: str,
        task_url: str,
        run_id: str,
        step_id: str,
        fault: str | None = None,
    ) -> ProviderReceipt:
        del effect_key, run_id, step_id, fault
        if len(content) > 2000:
            raise KnownRejection(
                "Discord content exceeds the 2000-character limit before dispatch",
                code="discord_content_rejected",
            )
        base_url = self._webhook_url()
        response = self._request(
            "POST",
            base_url,
            write=True,
            json_body={"content": content, "allowed_mentions": {"parse": []}},
            params={"wait": "true"},
        )
        try:
            payload = response.json()
        except ValueError as exc:
            raise AmbiguousOutcome(
                "Discord returned a non-JSON response to a committed write; outcome unknown",
                code="discord_invalid_response",
            ) from exc
        if not isinstance(payload, dict) or not payload.get("id"):
            raise AmbiguousOutcome(
                "Discord response did not include a message ID; reconciliation is required",
                code="discord_missing_message_id",
            )
        provider_id = str(payload["id"])
        channel_id = str(payload.get("channel_id") or "")
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.DIRECT,
            provider_id=provider_id,
            provider_url=None,
            raw_response={
                "id": provider_id,
                "channel_id": channel_id,
                "channel_alias": channel_alias,
                "content": str(payload.get("content") or content),
                "marker": marker,
                "task_url": task_url,
                "http_status": response.status_code,
            },
            verified_at=datetime.now(UTC),
        )

    def probe(self) -> dict[str, Any]:
        """Safely read incoming-webhook metadata without sending a message."""
        base_url = self._webhook_url()
        response = self._request("GET", base_url, write=False)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Discord returned a non-JSON webhook probe body", code="discord_read_failed") from exc
        if not isinstance(payload, dict):
            raise ProviderError("Discord returned an unexpected webhook probe shape", code="discord_read_failed")
        return {
            "ok": True,
            "response_class": "200",
            "channel_id": str(payload.get("channel_id") or ""),
            "guild_id": str(payload.get("guild_id") or ""),
            "name": str(payload.get("name") or "discord-webhook"),
            "account_alias": str(payload.get("name") or "discord-webhook"),
        }

    def get_message(
        self,
        provider_id: str,
        *,
        expected_marker: str,
        expected_task_url: str,
        expected_channel_alias: str,
    ) -> ProviderReceipt:
        del expected_channel_alias
        base_url = self._webhook_url()
        response = self._request("GET", f"{base_url}/messages/{provider_id}", write=False)
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Discord returned a non-JSON message body", code="discord_read_failed") from exc
        if not isinstance(payload, dict) or not payload.get("id"):
            raise VerificationFailed("Discord message was not found by ID", code="discord_message_not_found")
        content = str(payload.get("content") or "")
        if expected_marker not in content:
            raise VerificationFailed("Discord message marker does not match the expected run marker")
        if expected_task_url not in content:
            raise VerificationFailed("Discord message does not contain the verified Linear link")
        return ProviderReceipt(
            operation=Operation.DISCORD_SEND,
            transport=Transport.DIRECT,
            provider_id=str(payload["id"]),
            provider_url=None,
            raw_response={
                "id": str(payload["id"]),
                "channel_id": str(payload.get("channel_id") or ""),
                "channel_alias": self.settings.channel_alias,
                "content": content,
                "marker": expected_marker,
                "task_url": expected_task_url,
                "read_back_verified": True,
                "http_status": response.status_code,
            },
            verified_at=datetime.now(UTC),
        )


class DirectGitHubAdapter(GitHubAdapter):
    """Read-only GitHub REST adapter for probes and optional source checks."""

    transport = Transport.DIRECT

    def __init__(self, settings: Settings, client: httpx.Client | None = None) -> None:
        self.settings = settings
        self._client = client

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.settings.github_read_token and self.settings.github_read_token.get_secret_value():
            headers["Authorization"] = "Bearer " + self.settings.github_read_token.get_secret_value()
        return headers

    def _get(self, path: str) -> tuple[httpx.Response, dict[str, Any]]:
        owns_client = self._client is None
        client = self._client or httpx.Client(timeout=_timeout(), follow_redirects=False)
        try:
            response = client.get(GITHUB_API_BASE + path, headers=self._headers())
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            raise ProviderError("GitHub read failed due to a network error", code="github_read_failed") from exc
        finally:
            if owns_client:
                client.close()
        if response.status_code in {401, 403}:
            raise AuthBlocked(f"GitHub denied the read ({_safe_body_message(response)})")
        if response.status_code == 429:
            raise RateLimited(_retry_after(response), "GitHub rate limit reached")
        if response.status_code >= 400:
            raise ProviderError(f"GitHub read failed ({_safe_body_message(response)})", code="github_read_failed")
        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("GitHub returned non-JSON data", code="github_read_failed") from exc
        if not isinstance(payload, dict):
            raise ProviderError("GitHub returned an unexpected response shape", code="github_read_failed")
        return response, payload

    def get_issue(self, repo_alias: str, issue_number: int) -> dict[str, object]:
        del repo_alias
        repo = self.settings.github_owner_repo()
        if repo is None:
            raise AuthBlocked("GITHUB_REPOSITORY must be configured as owner/repo")
        owner, name = repo
        _, payload = self._get(f"/repos/{owner}/{name}/issues/{issue_number}")
        raw_user = payload.get("user")
        user: dict[str, Any] = raw_user if isinstance(raw_user, dict) else {}
        return {
            "repository_id": payload.get("repository_id"),
            "issue_id": payload.get("id"),
            "issue_number": payload.get("number"),
            "title": payload.get("title", ""),
            "body": payload.get("body") or "",
            "state": payload.get("state"),
            "html_url": payload.get("html_url"),
            "author_login": user.get("login", "unknown"),
            "created_at": payload.get("created_at"),
            "is_pull_request": "pull_request" in payload,
            "transport": "direct",
        }

    def probe(self) -> dict[str, object]:
        repo = self.settings.github_owner_repo()
        if repo is None:
            raise AuthBlocked("GITHUB_REPOSITORY must be configured as owner/repo")
        owner, name = repo
        _, payload = self._get(f"/repos/{owner}/{name}")
        return {
            "ok": True,
            "response_class": "200",
            "repository_id": payload.get("id"),
            "full_name": payload.get("full_name"),
            "account_alias": f"{owner}/{name}",
        }
