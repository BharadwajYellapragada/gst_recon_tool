"""
Phone notifications through ntfy (https://ntfy.sh): the tool posts a short
message to a topic, and the free ntfy phone app subscribed to that topic
shows it.

Anyone who knows a topic name on the public ntfy.sh server can read its
messages, so topics are long random strings, and messages carry client names
and counts only -- never amounts or supplier names.
"""
import json
import secrets
import urllib.error
import urllib.request

DEFAULT_SERVER = "https://ntfy.sh"
TIMEOUT_SECONDS = 10


class NotifyError(Exception):
    pass


def new_topic():
    return "gstrecon-" + secrets.token_urlsafe(18).replace("_", "x").replace("-", "y")


def send(server, topic, message, title=None, priority=3, tags=None, click=None):
    """Posts one notification. JSON publishing (POST to the server root) is
    used so Telugu/Unicode titles work -- HTTP headers can't carry them."""
    server = (server or DEFAULT_SERVER).strip().rstrip("/")
    topic = (topic or "").strip()
    if not topic:
        raise NotifyError("No ntfy topic set.")
    payload = {"topic": topic, "message": message, "priority": int(priority)}
    if title:
        payload["title"] = title
    if tags:
        payload["tags"] = list(tags)
    if click:
        payload["click"] = click
    req = urllib.request.Request(
        server, data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_SECONDS) as resp:
            if resp.status >= 300:
                raise NotifyError(f"ntfy answered with status {resp.status}.")
    except urllib.error.HTTPError as e:
        raise NotifyError(f"ntfy refused the message (status {e.code}).") from e
    except (urllib.error.URLError, OSError) as e:
        raise NotifyError(f"Couldn't reach {server} -- is the internet on? ({e})") from e
