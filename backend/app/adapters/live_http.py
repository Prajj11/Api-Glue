"""Native HTTPX provider adapters for optional live test mode."""

from __future__ import annotations

import httpx

from app.adapters.base import (
    AdapterAmbiguousTimeout,
    AdapterKnownFailure,
    ProviderWriteResult,
)
from app.models import TransportType


class LiveLinearAdapter:
    """Native Linear GraphQL HTTPX adapter with read-back query."""

    transport: TransportType = "native_http"

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key
        self._endpoint = "https://api.linear.app/graphql"

    def create_and_verify_issue(
        self,
        *,
        team_id: str,
        title: str,
        description: str,
        idempotency_key: str,
    ) -> ProviderWriteResult:
        headers = {"Authorization": self._api_key, "Content-Type": "application/json"}
        mutation = """
        mutation IssueCreate($teamId: String!, $title: String!, $description: String!) {
          issueCreate(input: { teamId: $teamId, title: $title, description: $description }) {
            success
            issue { id identifier url title }
          }
        }
        """
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    self._endpoint,
                    headers=headers,
                    json={"query": mutation, "variables": {"teamId": team_id, "title": title, "description": description}},
                )
        except httpx.TimeoutException as exc:
            raise AdapterAmbiguousTimeout(f"Linear GraphQL request timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise AdapterKnownFailure(f"Linear HTTP error before response: {exc}") from exc

        if resp.status_code >= 400:
            raise AdapterKnownFailure(f"Linear HTTP {resp.status_code}: {resp.text[:200]}")

        data = resp.json()
        if data.get("errors"):
            raise AdapterKnownFailure(f"Linear GraphQL errors: {data['errors']}")

        issue = data["data"]["issueCreate"]["issue"]
        issue_id = issue["id"]
        identifier = issue["identifier"]
        url = issue["url"]

        # Read-back verification
        read_query = """
        query IssueRead($id: String!) {
          issue(id: $id) { id identifier title url }
        }
        """
        verified = False
        with httpx.Client(timeout=10.0) as client:
            r_resp = client.post(
                self._endpoint,
                headers=headers,
                json={"query": read_query, "variables": {"id": issue_id}},
            )
            if r_resp.status_code == 200:
                r_issue = r_resp.json().get("data", {}).get("issue")
                verified = bool(r_issue and r_issue.get("identifier") == identifier)

        return ProviderWriteResult(
            external_id=identifier,
            external_url=url,
            transport=self.transport,
            read_back_verified=verified,
            raw_summary={"id": issue_id, "identifier": identifier, "team_id": team_id},
        )


class LiveDiscordAdapter:
    """Native Discord REST v10 HTTPX adapter with read-back GET verification."""

    transport: TransportType = "native_http"

    def __init__(self, bot_token: str) -> None:
        self._bot_token = bot_token
        self._base = "https://discord.com/api/v10"

    def send_and_verify_message(
        self,
        *,
        channel_id: str,
        content: str,
        idempotency_key: str,
        simulate_mode: str | None = None,
    ) -> ProviderWriteResult:
        if simulate_mode == "fail":
            raise AdapterKnownFailure("Simulated Discord failure before live send")
        if simulate_mode == "timeout":
            raise AdapterAmbiguousTimeout("Simulated timeout before live send")

        headers = {
            "Authorization": f"Bot {self._bot_token}",
            "Content-Type": "application/json",
        }
        try:
            with httpx.Client(timeout=10.0) as client:
                resp = client.post(
                    f"{self._base}/channels/{channel_id}/messages",
                    headers=headers,
                    json={"content": content},
                )
        except httpx.TimeoutException as exc:
            raise AdapterAmbiguousTimeout(f"Discord POST timed out: {exc}") from exc
        except httpx.HTTPError as exc:
            raise AdapterKnownFailure(f"Discord HTTP error: {exc}") from exc

        if resp.status_code >= 400:
            raise AdapterKnownFailure(f"Discord HTTP {resp.status_code}: {resp.text[:200]}")

        msg = resp.json()
        msg_id = msg["id"]
        guild_id = msg.get("guild_id", "@me")
        url = f"https://discord.com/channels/{guild_id}/{channel_id}/{msg_id}"

        # Read-back verification
        verified = False
        with httpx.Client(timeout=10.0) as client:
            r_resp = client.get(
                f"{self._base}/channels/{channel_id}/messages/{msg_id}",
                headers=headers,
            )
            if r_resp.status_code == 200:
                verified = r_resp.json().get("id") == msg_id

        return ProviderWriteResult(
            external_id=msg_id,
            external_url=url,
            transport=self.transport,
            read_back_verified=verified,
            raw_summary={"id": msg_id, "channel_id": channel_id},
        )
