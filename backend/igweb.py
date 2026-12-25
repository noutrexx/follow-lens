"""Minimal Instagram web client backed by a session cookie (no password, no 2FA).

The client talks to the same private web endpoints the browser uses. To keep the
request volume conservative it skips ``web_profile_info`` for accounts whose id is
already known, spaces requests with a randomized delay, caps the number of
follower union passes, and stops at the first sign that Instagram wants it to:
a 429 or a warning is never retried here. A page that fails aborts the walk, so an incomplete list is never mistaken for a complete one.
"""
from __future__ import annotations

import random
import time
from urllib.parse import unquote

import requests

APP_ID = "936619743392459"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)


class NetworkError(Exception):
    """Instagram could not be reached at all, so nothing was read or saved."""


class SessionRejected(PermissionError):
    """Raised when Instagram answers 401.

    This is not proof of an expired cookie: the same session is routinely
    accepted for one account and refused for another, so the caller decides
    what to tell the user based on what else the run managed to read.
    """


class FetchError(Exception):
    """Raised when a friendship page comes back with an unexpected status.

    Pagination must fail loudly: a page that is silently skipped truncates the
    list, and a truncated list looks exactly like a batch of accounts that
    unfollowed.
    """


class RateLimited(FetchError):
    """Instagram asked this session to slow down. Nothing more may be sent for now."""


class Challenged(RateLimited):
    """Instagram flagged the session as automated, or wants the owner to confirm it."""


def _raise_on_warning(resp) -> None:
    """Raise if a response is a warning. They come as a 429, 400, 401 or even a 200."""
    if "/challenge/" in (getattr(resp, "url", "") or ""):
        raise Challenged("Instagram wants you to confirm it is you. Open the Instagram app first.")
    try:
        body = resp.json()
    except ValueError:
        body = None
    if isinstance(body, dict) and (body.get("status") == "fail" or resp.status_code >= 400):
        message = str(body.get("message") or "")
        if message in ("feedback_required", "checkpoint_required", "challenge_required"):
            raise Challenged(f"Instagram flagged this session ({message}). Open the Instagram app first.")
        if "wait a few minutes" in message.lower():
            raise RateLimited(f"Instagram said: {message}")
    if resp.status_code == 429:
        raise RateLimited("Instagram returned 429 (too many requests).")


def _sleep(base: float, jitter: float) -> None:
    time.sleep(max(0.0, base + random.uniform(0, jitter)))


class IGWeb:
    """Authenticated client for the Instagram web API.

    Args:
        sessionid: The ``sessionid`` cookie value from a logged-in browser.
        known_ids: Optional ``username -> id`` map to avoid profile lookups.
        delay: Base delay between paginated requests, in seconds.
        jitter: Extra random delay added on top of ``delay``.
    """

    def __init__(self, sessionid: str, known_ids: dict | None = None,
                 delay: float = 3.0, jitter: float = 2.5):
        if not sessionid:
            raise ValueError("sessionid is empty -- add your session key to config.json.")
        self.known_ids = {k.lower(): str(v) for k, v in (known_ids or {}).items()}
        self.self_id = unquote(sessionid).split(":")[0]
        self.delay, self.jitter = delay, jitter
        self.requests = 0            # sent so far; the scanner adds these up per day
        self.session = requests.Session()
        self.session.headers.update({
            "x-ig-app-id": APP_ID,
            "x-asbd-id": "129477",
            "x-ig-www-claim": "0",
            "user-agent": USER_AGENT,
            "x-requested-with": "XMLHttpRequest",
            "accept": "*/*",
            "accept-language": "en-US,en;q=0.9",
            "referer": "https://www.instagram.com/",
        })
        self.session.cookies.set("sessionid", sessionid, domain=".instagram.com")
        self.session.cookies.set("ds_user_id", self.self_id, domain=".instagram.com")

    def _get(self, url: str, params: dict | None = None) -> requests.Response:
        """GET once. A warning from Instagram raises instead of being retried."""
        self.requests += 1
        try:
            resp = self.session.get(url, params=params, timeout=30)
        # requests describes these with a full urllib3 repr (pool, url, object
        # address); the user only needs to know the network was the problem.
        except requests.Timeout:
            raise NetworkError("Instagram did not answer within 30 seconds. "
                               "Check the connection and try again.") from None
        except requests.ConnectionError:
            raise NetworkError("Could not reach Instagram. "
                               "Check the internet connection and try again.") from None
        _raise_on_warning(resp)
        if resp.status_code == 401:
            raise SessionRejected("Instagram refused this request (401).")
        return resp

    def whoami(self) -> str | None:
        """Username behind the session, or None when Instagram gives no clear answer."""
        resp = self._get(f"https://www.instagram.com/api/v1/users/{self.self_id}/info/")
        if "/accounts/login" in (resp.url or ""):
            raise SessionRejected("Instagram asked for a login.")
        try:
            return resp.json()["user"]["username"]
        except (ValueError, KeyError, TypeError):
            return None

    def resolve_uid(self, username: str) -> dict:
        """Return ``{"id": ...}`` for a username, using the cache when possible.

        A fresh lookup also returns ``private``, ``followed`` and the profile's
        ``followers``/``following`` counts.
        """
        key = username.lower()
        if key in self.known_ids:
            return {"id": self.known_ids[key]}
        resp = self._get(
            "https://www.instagram.com/api/v1/users/web_profile_info/",
            {"username": username},
        )
        # An unknown name comes back either as a 404 or as a 200 with no user in it.
        missing = LookupError(f"No Instagram account is called @{username}. "
                              "Check the spelling in the targets list of config.json.")
        if resp.status_code == 404:
            raise missing
        resp.raise_for_status()
        user = (resp.json().get("data") or {}).get("user")
        if not user:
            raise missing
        # The profile also says whether the lists are visible to this session and
        # how long they should be, which lets the scanner tell a hidden list from
        # a genuinely empty one.
        def count(key):
            return (user.get(key) or {}).get("count")
        return {"id": str(user["id"]), "private": bool(user.get("is_private")),
                "followed": bool(user.get("followed_by_viewer")),
                "followers": count("edge_followed_by"), "following": count("edge_follow")}

    def _page(self, uid: str, kind: str, max_id, count: int):
        """Fetch one page of a friendship list. Returns ``(items, next_max_id)``."""
        url = f"https://www.instagram.com/api/v1/friendships/{uid}/{kind}/"
        params = {"count": str(count)}
        if max_id:
            params["max_id"] = max_id
        resp = self._get(url, params)
        if resp.status_code != 200:
            raise FetchError(
                f"{kind} page for {uid} returned HTTP {resp.status_code}; "
                "aborting so a partial list is not stored as a full one."
            )
        # A 200 is not proof of a page. Instagram also answers 200 with a login page
        # (HTML) or with {"status": "fail", "message": "Please wait a few minutes"},
        # and reading either as an empty page would end the walk early and store a
        # partial list as complete - every missing account reported as an unfollow.
        try:
            body = resp.json()
        except ValueError:
            raise FetchError(
                f"{kind} page for {uid} was not JSON (Instagram usually serves a login page "
                "here when the session is no longer accepted); aborting."
            ) from None
        if body.get("status") == "fail" or "users" not in body:
            reason = body.get("message") or "the response carried no user list"
            raise FetchError(f"{kind} page for {uid} was refused: {reason}; aborting so a partial "
                             "list is not stored as a full one.")
        items = [(str(u["pk"]), u["username"]) for u in body["users"]]
        return items, body.get("next_max_id")

    def _walk(self, uid: str, kind: str, count: int) -> dict[str, str]:
        """Page through a friendship list once. Returns ``{user_id: username}``."""
        out: dict[str, str] = {}
        next_max_id = None
        for _ in range(40):
            users, next_max_id = self._page(uid, kind, next_max_id, count)
            for pk, username in users:
                out[pk] = username
            if not next_max_id:
                break
            _sleep(self.delay, self.jitter)
        return out

    def _collect(self, uid: str, kind: str, count: int, max_passes: int, known) -> dict[str, str]:
        """Union repeated full passes over a friendship list.

        Both friendship endpoints paginate inconsistently: a pass can return HTTP
        200 and still omit accounts, which then read as unfollows. Repeating the
        walk and unioning the results recovers those, and the loop stops as soon
        as a pass adds nothing new so a stable list costs one extra pass.

        ``known`` is the previous snapshot's ids. Once everyone in it has been seen
        again nobody can be misread as gone, so an unchanged list costs one pass.
        """
        out: dict[str, str] = {}
        prev = -1
        for _ in range(max(1, max_passes)):
            out.update(self._walk(uid, kind, count))
            if len(out) == prev or (known and set(known) <= out.keys()):
                break
            prev = len(out)
            _sleep(self.delay, self.jitter)
        return out

    def following(self, uid: str, max_passes: int = 4, known=None) -> dict[str, str]:
        """Return the full following list as ``{user_id: username}``."""
        return self._collect(uid, "following", 200, max_passes, known)

    def followers(self, uid: str, max_passes: int = 4, known=None) -> dict[str, str]:
        """Return the full followers list as ``{user_id: username}``."""
        return self._collect(uid, "followers", 100, max_passes, known)
