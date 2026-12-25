"""Scan logic: cooldown check -> fetch targets -> diff -> save snapshots."""
from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from urllib.parse import quote, unquote

import igweb
import report_html
import storage

ROOT = Path(__file__).resolve().parents[1]
LAST_SCAN = ROOT / "data" / ".last_scan"


class ConfigError(Exception):
    """config.json is missing or unreadable; the message says how to fix it."""


def load_config() -> dict:
    path = ROOT / "config.json"
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        raise ConfigError("config.json not found. Copy config.example.json to config.json "
                          "and paste your sessionid into it.") from None
    except json.JSONDecodeError as e:
        raise ConfigError(f"config.json is not valid JSON: {e.msg} at line {e.lineno}, "
                          f"column {e.colno}.") from None


def _read_last() -> float:
    try:
        return float(LAST_SCAN.read_text())
    except Exception:  # noqa: BLE001
        return 0.0


DAY = 86400


def _guard() -> dict:
    """What was sent in the last 24 hours, and whether Instagram asked us to stop.

    Kept on disk so that restarting the program or pressing Refresh again does not
    forget a warning.
    """
    try:
        g = json.loads(LAST_SCAN.with_name(".guard.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        g = {}
    g["sent"] = [x for x in g.get("sent", []) if x[0] > time.time() - DAY]
    return g


def _save_guard(g: dict) -> None:
    path = LAST_SCAN.with_name(".guard.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(g), encoding="utf-8")
    os.replace(tmp, path)


def record(ig) -> None:
    """Add the requests a client has sent to the daily total."""
    if ig.requests:
        g = _guard()
        g["sent"].append([time.time(), ig.requests])
        ig.requests = 0
        _save_guard(g)


def hold(exc: Exception) -> None:
    """Instagram objected: send nothing for a while, longer if it was serious or repeated.

    Instagram publishes no numbers, so 2, 24 and 48 hours are cautious guesses.
    """
    g, now = _guard(), time.time()
    again = now - g.get("warned", 0) < DAY
    hours = 48 if isinstance(exc, igweb.Challenged) else 24 if again else 2
    g.update(warned=now, until=now + hours * 3600, why=str(exc))
    _save_guard(g)


def blocked(cfg: dict) -> dict | None:
    """Why nothing may be sent right now, or None. ``?force=1`` does not skip this."""
    g, now = _guard(), time.time()
    if g.get("until", 0) > now:
        return {"hold": int(g["until"] - now),
                "error": f"Paused until {datetime.fromtimestamp(g['until']):%Y-%m-%d %H:%M} to protect "
                         f"your account. {g.get('why', '')}"}
    limit, left = int(cfg.get("max_requests_per_day", 200)), sum(n for _, n in g["sent"])
    for at, n in g["sent"]:             # oldest first: find when enough of them expire
        if left < limit:
            break
        left, free = left - n, at + DAY
        if left < limit:
            return {"budget": max(1, int(free - now)),
                    "error": f"Daily limit of {limit} requests reached. Scanning opens again at "
                             f"{datetime.fromtimestamp(free):%Y-%m-%d %H:%M}."}
    return None


def waiting(cfg: dict) -> dict | None:
    """Why a normal scan would be refused right now, or None. Sends nothing."""
    stop = blocked(cfg)
    if stop:
        return stop
    # Minimum time between scans, to lower ban risk
    cooldown = float(cfg.get("min_scan_interval_seconds", 21600))
    remain = int(cooldown - (time.time() - _read_last()))
    if remain > 0:
        return {"cooldown": remain,
                "error": f"Cooldown active: try again in {remain // 60 + 1} min "
                         f"(min {int(cooldown) // 60} min between scans, to lower ban risk)."}
    return None


# Instagram names: 1-30 letters, digits, dots and underscores, case-insensitive.
USERNAME = re.compile(r"[a-z0-9._]{1,30}")


def normalize_username(raw: str) -> str | None:
    """Return the canonical form of a typed username, or None if it cannot be one."""
    name = (raw or "").strip().lstrip("@").lower()
    return name if USERNAME.fullmatch(name) else None


def save_config(cfg: dict) -> None:
    """Write config.json atomically. It holds the session cookie, so a half-written
    file would cost the user their login on top of their target list."""
    path = ROOT / "config.json"
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    storage.lock_down(tmp)
    os.replace(tmp, path)


def ensure_config() -> None:
    """First start: create config.json from the example, so nobody has to copy it."""
    if not (ROOT / "config.json").exists():
        cfg = json.loads((Path(__file__).resolve().parents[1] / "config.example.json").read_text(encoding="utf-8"))
        cfg["username"] = ""
        save_config(cfg)


def parse_session(raw: str) -> str | None:
    """Find the sessionid in whatever was pasted, or None if it is not in there.

    People paste the bare value, "sessionid=...", a whole table row or the whole
    Cookie header, encoded or decoded. All of them hold "<account id>:<token>:<n>".
    """
    text = unquote((raw or "").strip())
    named = re.search(r"\bsessionid\b[\"']?\s*[=:]?\s*[\"']?([^\s;,\"']+)", text)
    value = named.group(1) if named else text.strip("\"'")
    return quote(value, safe="") if re.fullmatch(r"\d+:[^\s:;,\"'<>]+:\d+(:[^\s:;,\"'<>]+)?", value) else None


def connect(raw: str) -> dict:
    """Check a pasted session with Instagram once and save it. It is never sent back."""
    session = parse_session(raw)
    if not session:
        return {"ok": False, "code": "format", "error": "That is not a sessionid value."}
    try:
        ensure_config()
        cfg = load_config()
    except ConfigError as e:
        return {"ok": False, "error": str(e)}
    old = parse_session(cfg.get("sessionid", ""))
    if old and unquote(old).split(":")[0] != unquote(session).split(":")[0] and not never_scanned("self"):
        # "self" history belongs to one account; another one would read as everybody leaving
        return {"ok": False, "code": "other", "error": "This session belongs to a different Instagram account."}
    ig = igweb.IGWeb(session)
    try:
        name = None if blocked(cfg) else ig.whoami()
    except igweb.SessionRejected:
        return {"ok": False, "code": "rejected", "error": "Instagram did not accept this session."}
    except igweb.NetworkError as e:
        return {"ok": False, "error": str(e)}
    except igweb.RateLimited as e:
        hold(e)
        name = None                      # says nothing about the session; a later scan will tell
    finally:
        record(ig)
    cfg["sessionid"] = session
    if name:
        cfg["username"] = name
    save_config(cfg)
    report_html.generate()
    return {"ok": True, "username": name}


def add_target(raw: str) -> dict:
    """Start tracking an account. Nothing is fetched here; the next scan reads it."""
    name = normalize_username(raw)
    if not name:
        return {"ok": False, "error": "That is not a valid Instagram username."}
    try:
        cfg = load_config()
    except ConfigError as e:
        return {"ok": False, "error": str(e)}
    targets = list(cfg.get("targets", ["self"]))
    if name in (str(t).lower() for t in targets):
        return {"ok": True, "target": name, "added": False}
    cfg["targets"] = [*targets, name]
    save_config(cfg)
    report_html.generate()            # so the new tab is there on the next page load
    return {"ok": True, "target": name, "added": True}


def session_error(exc: Exception, scanned: list[str]) -> str:
    """Explain a 401 using what the rest of this run already managed to read."""
    if scanned:
        return (f"{exc} The session itself works -- {scanned[0]} was read in this same run -- "
                "so Instagram is refusing this account for now. Wait a while before retrying.")
    return f"{exc} No account could be read, so the sessionid has most likely expired. Refresh it with the key button."


def remove_target(raw: str) -> dict:
    """Stop tracking an account. Its snapshots stay on disk; scans just skip it."""
    name = (raw or "").strip().lstrip("@").lower()
    if name != "self" and not normalize_username(name):
        return {"ok": False, "error": "That is not a valid Instagram username."}
    try:
        cfg = load_config()
    except ConfigError as e:
        return {"ok": False, "error": str(e)}
    targets = list(cfg.get("targets", ["self"]))
    kept = [t for t in targets if str(t).lower() != name]
    if len(kept) == len(targets):
        return {"ok": True, "target": name, "removed": False}
    cfg["targets"] = kept
    save_config(cfg)
    report_html.generate()
    return {"ok": True, "target": name, "removed": True}


def never_scanned(target: str) -> bool:
    return (storage.latest_snapshot(target, "following") is None
            and storage.latest_snapshot(target, "followers") is None)


def empty_problem(target: str, uname: str, profile: dict, lists) -> str | None:
    """Explain a list that came back empty when it clearly should not have.

    Instagram serves an empty list, not an error, for an account it will not show
    this session. Stored, that reads as everyone leaving, and when the account
    becomes visible again everyone reads as new.
    """
    for kind, users in lists:
        if users:
            continue
        expected = profile.get(kind)
        old = storage.latest_snapshot(target, kind)
        before = old.get("count", len(old.get("users", {}))) if old else 0
        if expected or before:
            seen = f"the profile shows {expected}" if expected else f"the last scan had {before}"
            return (f"@{uname}'s {kind} came back empty although {seen}. The account is "
                    "private or hidden from this session; nothing was saved.")
    return None


def run_scan(force: bool = False, only: str | None = None) -> dict:
    try:
        cfg = load_config()
    except ConfigError as e:
        return {"ok": False, "error": str(e)}
    sessionid = cfg.get("sessionid", "").strip()
    if not sessionid:
        return {"ok": False, "error": "No Instagram session yet. Connect one with the key button on the dashboard.", "session": "missing"}

    targets = cfg.get("targets", ["self"])
    if only is not None:
        # One account at a time, e.g. the one just added, so adding an account
        # does not re-read every other list as well.
        name = normalize_username(only)
        if name not in (str(t).lower() for t in targets):
            return {"ok": False, "error": f"@{only} is not one of the tracked accounts."}
        targets = [name]
    # The first read of a single account nobody has scanned yet is allowed through
    # the cooldown: without it, an account added minutes after a scan just sits
    # there empty. Every later scan, of it or of anything else, still waits.
    first_read = only is not None and never_scanned(targets[0])

    stop = blocked(cfg) if force or first_read else waiting(cfg)
    if stop:
        return {"ok": False, **stop}

    delay = float(cfg.get("delay_seconds", 3.0))
    jitter = float(cfg.get("delay_jitter_seconds", 2.5))
    max_passes = int(cfg.get("followers_max_passes", 4))
    me_username = cfg.get("username") or "self"
    known = dict(cfg.get("known_ids", {}))
    new_ids: dict[str, str] = {}

    try:
        ig = igweb.IGWeb(sessionid, known_ids=known, delay=delay, jitter=jitter)
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": f"{type(e).__name__}: {e}"}
    known.setdefault(me_username.lower(), ig.self_id)

    summary = {"ok": True, "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "targets": []}
    scanned: list[str] = []
    rejected = False

    # Least recently read first, so a day that runs out of requests does not
    # leave the same accounts unread every time.
    def last_read(t):
        return (storage.latest_snapshot(t, "followers") or {}).get("captured_at", "")
    for t in sorted(targets, key=last_read):
        stop = blocked(cfg)
        if stop:
            break
        uname = me_username if t == "self" else t
        try:
            profile = {"id": ig.self_id} if t == "self" else ig.resolve_uid(uname)
            if uname.lower() not in known:
                new_ids[uname.lower()] = profile["id"]
            if profile.get("private") and not profile.get("followed") and profile["id"] != ig.self_id:
                summary["targets"].append({"target": t, "error": (
                    f"@{uname} is private and this session does not follow it, so its lists "
                    "cannot be read. Nothing was saved.")})
                continue
            seen = {k: (storage.latest_snapshot(t, k) or {}).get("users") for k in ("following", "followers")}
            fwg = ig.following(profile["id"], max_passes=max_passes, known=seen["following"])
            flw = ig.followers(profile["id"], max_passes=max_passes, known=seen["followers"])
        except igweb.RateLimited as e:
            hold(e)
            stop = blocked(cfg)
            break
        except igweb.SessionRejected as e:
            summary["targets"].append({"target": t, "error": session_error(e, scanned)})
            rejected = True
            continue
        except Exception as e:  # noqa: BLE001
            summary["targets"].append({"target": t, "error": f"{type(e).__name__}: {e}"})
            continue
        finally:
            record(ig)

        problem = empty_problem(t, uname, profile, (("following", fwg), ("followers", flw)))
        if problem:
            summary["targets"].append({"target": t, "error": problem})
            continue

        changes = {}
        for kind, users in (("following", fwg), ("followers", flw)):
            old = storage.latest_snapshot(t, kind)
            d = storage.diff(old, users)
            storage.save_snapshot(t, kind, users)
            changes[kind] = {
                "count": len(users), "baseline": d["is_baseline"],
                "added": sorted(d["added"].values()), "removed": sorted(d["removed"].values()),
            }
        scanned.append(t)
        summary["targets"].append({"target": t, "changes": changes})

    # A run that read nothing spent no real budget and changed no data, so it
    # must not start the cooldown: the usual cause is an expired session, and
    # the user should be able to retry the moment they paste a new one.
    # Remember ids looked up this run, so the rate-limited profile endpoint is
    # hit once per account rather than on every scan.
    if new_ids:
        try:
            fresh = load_config()
            fresh.setdefault("known_ids", {}).update(new_ids)
            save_config(fresh)
        except ConfigError:
            pass
    if stop:                            # keep what was read before it, and say why it ended
        summary.update(stop, ok=bool(scanned))
    elif rejected and not scanned:
        summary["session"] = "expired"
    if scanned:
        LAST_SCAN.parent.mkdir(parents=True, exist_ok=True)
        LAST_SCAN.write_text(str(time.time()))
        report_html.generate()
    return summary


if __name__ == "__main__":
    print(json.dumps(run_scan(), ensure_ascii=False, indent=2))
