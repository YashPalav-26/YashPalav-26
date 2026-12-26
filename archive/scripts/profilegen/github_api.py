"""Minimal GitHub REST + GraphQL client built on the standard library.

Handles the things a scheduled generator actually runs into:

* GraphQL error payloads (HTTP 200 with an ``errors`` array)
* HTTP 202 from ``/stats/contributors`` while GitHub computes the statistics
* primary and secondary rate limits (``Retry-After`` / ``X-RateLimit-Reset``)
* transient 5xx responses
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request

API_ROOT = "https://api.github.com"


def _snippet(body: str, limit: int = 300) -> str:
    """Collapse an error body to one readable line."""
    return " ".join(str(body).split())[:limit]


class GitHubError(RuntimeError):
    """The GitHub API could not satisfy a request."""


class RateLimitError(GitHubError):
    """The rate limit is exhausted and does not reset soon enough to wait."""


class GitHubClient:
    def __init__(self, token: str, *, timeout: float = 30.0, log=None):
        if not token:
            raise GitHubError(
                "A GitHub token is required for online mode. "
                "Set GITHUB_TOKEN (or GH_TOKEN), or run with --offline to re-render cached data."
            )
        self.token = token
        self.timeout = timeout
        self.log = log or (lambda *_: None)

    # ------------------------------------------------------------------ HTTP
    def _request(self, method: str, url: str, payload: dict | None = None):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": f"bearer {self.token}",
            "User-Agent": "YashPalav-26-profile-generator",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.status, dict(response.headers), response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")
            return error.code, dict(error.headers), body
        except (urllib.error.URLError, TimeoutError, OSError) as error:
            reason = getattr(error, "reason", error)
            raise GitHubError(f"network error for {url}: {reason}") from error

    def _respect_rate_limit(self, status: int, headers: dict, body: str, *, max_wait: int = 75) -> None:
        """Sleep through a short rate-limit window, or raise if it is too far away."""
        retry_after = headers.get("Retry-After")
        remaining = headers.get("X-RateLimit-Remaining")
        reset = headers.get("X-RateLimit-Reset")
        wait: int | None = None
        if retry_after and str(retry_after).strip().isdigit():
            wait = int(str(retry_after).strip())
        elif remaining == "0" and reset and str(reset).strip().isdigit():
            wait = max(0, int(str(reset).strip()) - int(time.time())) + 1
        if wait is not None and wait <= max_wait:
            self.log(f"  rate limited (HTTP {status}); waiting {wait}s")
            time.sleep(wait)
            return
        raise RateLimitError(
            f"GitHub rate limit exhausted (HTTP {status}, retry in {wait}s). {_snippet(body, 200)}"
        )

    # --------------------------------------------------------------- GraphQL
    def graphql(self, query: str, variables: dict | None = None) -> dict:
        """Run a GraphQL query and return its ``data`` object."""
        attempts = 0
        while True:
            attempts += 1
            status, headers, body = self._request(
                "POST", f"{API_ROOT}/graphql", {"query": query, "variables": variables or {}}
            )
            if status == 200:
                try:
                    payload = json.loads(body)
                except json.JSONDecodeError as error:
                    raise GitHubError(f"GraphQL returned invalid JSON: {_snippet(body, 200)}") from error
                if payload.get("errors"):
                    messages = "; ".join(str(item.get("message", item)) for item in payload["errors"])
                    raise GitHubError(f"GraphQL error: {messages}")
                return payload.get("data") or {}
            if status in (403, 429) and attempts <= 2:
                self._respect_rate_limit(status, headers, body)
                continue
            if status >= 500 and attempts <= 2:
                time.sleep(2 * attempts)
                continue
            raise GitHubError(f"GraphQL request failed with HTTP {status}: {_snippet(body)}")

    # ------------------------------------------------------------------ REST
    def rest_get(self, path: str, *, pending_polls: int = 6, pending_delay: float = 2.0):
        """GET ``path`` (e.g. ``/repos/o/r/stats/contributors``).

        Returns the decoded JSON body, or ``None`` for HTTP 204 (empty body).
        HTTP 202 means GitHub is still computing the statistics: poll with
        backoff until the data is ready.
        """
        url = path if path.startswith("http") else API_ROOT + path
        polls = 0
        delay = pending_delay
        errors = 0
        while True:
            status, headers, body = self._request("GET", url)
            if status == 200:
                try:
                    return json.loads(body)
                except json.JSONDecodeError as error:
                    raise GitHubError(f"GET {path} returned invalid JSON") from error
            if status == 204:
                return None
            if status == 202:
                polls += 1
                if polls > pending_polls:
                    raise GitHubError(f"GET {path} still pending after {pending_polls} polls (HTTP 202)")
                retry_after = headers.get("Retry-After")
                wait = float(retry_after) if retry_after and str(retry_after).replace(".", "", 1).isdigit() else delay
                time.sleep(min(wait, 15.0))
                delay = min(delay * 1.5, 15.0)
                continue
            if status in (403, 429) and errors < 2:
                errors += 1
                self._respect_rate_limit(status, headers, body)
                continue
            if status >= 500 and errors < 2:
                errors += 1
                time.sleep(2 * errors)
                continue
            if status == 404:
                raise GitHubError(f"GET {path} not found (HTTP 404)")
            raise GitHubError(f"GET {path} failed with HTTP {status}: {_snippet(body)}")
