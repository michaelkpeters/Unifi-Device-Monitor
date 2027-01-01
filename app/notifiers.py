"""Notification channels for UniFi New Device Monitor.

A channel is enabled by filling in its settings in config.env. Any number of
channels can be enabled at once.

To add another channel: write a send_xxx(alert) function that raises on
failure, add it to CHANNELS with the settings it requires, and describe its
settings in FORMS so it appears on the web UI's Settings tab.
"""
import os
import smtplib
import ssl
import tempfile
from email.message import EmailMessage

import requests

TIMEOUT = 15


def env(key, default=""):
    return os.getenv(key, "").strip() or default


def clean(value):
    # Device names come from the devices themselves, so collapse newlines and
    # other whitespace before using them in subjects and message bodies.
    return " ".join(str(value).split()) if value else "Unknown"


def build_alert(client):
    return {
        "event": "new_device",
        "title": "New Device Detected",
        "description": "A previously unseen device connected to the network.",
        "device": {
            "name": clean(client.get("name")),
            "connection": clean(client.get("type")),
            "ip": clean(client.get("ipAddress")),
            "mac": clean(client.get("macAddress")),
            "connected_at": clean(client.get("connectedAt")),
        },
    }


def build_test_alert():
    alert = build_alert({
        "name": "Test Device",
        "type": "WIRELESS",
        "ipAddress": "192.0.2.10",
        "macAddress": "00:00:5e:00:53:01",
        "connectedAt": "just now",
    })
    alert["event"] = "test"
    alert["title"] = "Test Notification"
    alert["description"] = "UniFi Monitor can send notifications to this channel."
    return alert


def as_text(alert):
    d = alert["device"]
    return "\n".join([
        alert["description"],
        "",
        f"Device: {d['name']}",
        f"Connection: {d['connection']}",
        f"IP Address: {d['ip']}",
        f"MAC Address: {d['mac']}",
        f"Connected At: {d['connected_at']}",
    ])


def post(url, **kwargs):
    r = requests.post(url, timeout=TIMEOUT, **kwargs)
    r.raise_for_status()


def send_discord(alert):
    d = alert["device"]
    embed = {
        "title": f"⚠️ {alert['title']}",
        "description": alert["description"],
        "fields": [
            {"name": "Device", "value": d["name"], "inline": True},
            {"name": "Connection", "value": d["connection"], "inline": True},
            {"name": "IP Address", "value": d["ip"], "inline": True},
            {"name": "MAC Address", "value": d["mac"], "inline": True},
            {"name": "Connected At", "value": d["connected_at"], "inline": False},
        ],
    }
    post(env("DISCORD_WEBHOOK"), json={"username": "UniFi Monitor", "embeds": [embed]})


def send_email(alert):
    security = env("SMTP_SECURITY", "starttls").lower()
    if security not in ("starttls", "ssl", "none"):
        raise ValueError("SMTP_SECURITY must be starttls, ssl or none")
    host = env("SMTP_HOST")
    port = int(env("SMTP_PORT", "465" if security == "ssl" else "587"))
    username = env("SMTP_USERNAME")

    msg = EmailMessage()
    msg["Subject"] = f"[UniFi Monitor] {alert['title']}: {alert['device']['name']}"
    msg["From"] = env("EMAIL_FROM", username)
    msg["To"] = env("EMAIL_TO")
    msg.set_content(as_text(alert))

    if security == "ssl":
        server = smtplib.SMTP_SSL(host, port, timeout=TIMEOUT, context=ssl.create_default_context())
    else:
        server = smtplib.SMTP(host, port, timeout=TIMEOUT)
    with server:
        if security == "starttls":
            server.starttls(context=ssl.create_default_context())
        if username:
            server.login(username, env("SMTP_PASSWORD"))
        server.send_message(msg)


def send_ntfy(alert):
    # Publishing as JSON goes to the server root, with the topic in the body.
    server, topic = env("NTFY_URL").rstrip("/").rsplit("/", 1)
    token = env("NTFY_TOKEN")
    post(
        server,
        json={"topic": topic, "title": alert["title"], "message": as_text(alert), "tags": ["warning"]},
        headers={"Authorization": f"Bearer {token}"} if token else {},
    )


def send_telegram(alert):
    post(
        f"https://api.telegram.org/bot{env('TELEGRAM_BOT_TOKEN')}/sendMessage",
        json={"chat_id": env("TELEGRAM_CHAT_ID"), "text": f"⚠️ {alert['title']}\n{as_text(alert)}"},
    )


def send_pushover(alert):
    post(
        "https://api.pushover.net/1/messages.json",
        data={
            "token": env("PUSHOVER_APP_TOKEN"),
            "user": env("PUSHOVER_USER_KEY"),
            "title": alert["title"],
            "message": as_text(alert),
        },
    )


def send_webhook(alert):
    post(env("WEBHOOK_URL"), json={**alert, "message": as_text(alert)})


# name -> (send function, settings that must all be filled in to enable it)
CHANNELS = {
    "discord": (send_discord, ("DISCORD_WEBHOOK",)),
    "email": (send_email, ("SMTP_HOST", "EMAIL_TO")),
    "ntfy": (send_ntfy, ("NTFY_URL",)),
    "telegram": (send_telegram, ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")),
    "pushover": (send_pushover, ("PUSHOVER_APP_TOKEN", "PUSHOVER_USER_KEY")),
    "webhook": (send_webhook, ("WEBHOOK_URL",)),
}


# name -> (label, [(setting, label, kind, hint)]) for the web UI.
# kind is text, secret (never shown again once saved) or a tuple of choices.
FORMS = {
    "discord": ("Discord", [
        ("DISCORD_WEBHOOK", "Webhook URL", "secret", ""),
    ]),
    "email": ("Email (SMTP)", [
        ("SMTP_HOST", "SMTP server", "text", "e.g. smtp.gmail.com"),
        ("SMTP_SECURITY", "Security", ("starttls", "ssl", "none"), ""),
        ("SMTP_PORT", "Port", "text", "blank = 587, or 465 for ssl"),
        ("SMTP_USERNAME", "Username", "text", "blank for no login"),
        ("SMTP_PASSWORD", "Password", "secret", "Gmail needs an app password"),
        ("EMAIL_FROM", "From address", "text", "blank = username"),
        ("EMAIL_TO", "To address", "text", "separate several with commas"),
    ]),
    "ntfy": ("ntfy", [
        ("NTFY_URL", "Topic URL", "text", "e.g. https://ntfy.sh/my-secret-topic"),
        ("NTFY_TOKEN", "Access token", "secret", "only if the topic needs one"),
    ]),
    "telegram": ("Telegram", [
        ("TELEGRAM_BOT_TOKEN", "Bot token", "secret", ""),
        ("TELEGRAM_CHAT_ID", "Chat ID", "text", ""),
    ]),
    "pushover": ("Pushover", [
        ("PUSHOVER_APP_TOKEN", "Application token", "secret", ""),
        ("PUSHOVER_USER_KEY", "User key", "secret", ""),
    ]),
    "webhook": ("Generic webhook", [
        ("WEBHOOK_URL", "URL", "secret", "receives a JSON POST"),
    ]),
}


def read_config(path):
    values = {}
    with open(path, encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key.strip()] = value.strip()
    return values


def load_settings(path):
    """Refresh the notification settings from config.env."""
    values = read_config(path)
    for _, fields in FORMS.values():
        for key, *_ in fields:
            os.environ[key] = values.get(key, "")


def write_settings(path, changes):
    """Update settings in config.env, keeping comments and everything else."""
    if any("\n" in v or "\r" in v or "\0" in v for v in changes.values()):
        raise ValueError("Settings must be a single line")
    remaining = dict(changes)
    lines = []
    with open(path, encoding="utf-8") as f:
        for raw in f:
            key = raw.split("=", 1)[0].strip()
            if key not in changes:
                lines.append(raw.rstrip("\n"))
            elif key in remaining:
                lines.append(f"{key}={remaining.pop(key)}")
    lines += [f"{key}={value}" for key, value in remaining.items()]
    # Replace in one step so the monitor never reads a half-written file.
    # mkstemp creates the file readable by its owner only.
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix="config.env.")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(lines) + "\n")
        os.replace(tmp, path)
    except BaseException:
        os.unlink(tmp)
        raise


def enabled_channels():
    return [name for name, (_, required) in CHANNELS.items() if all(env(k) for k in required)]


def describe_error(exc):
    # requests puts the full URL in its error text, and for Discord, Telegram
    # and webhooks the URL is a credential. Keep it out of the logs.
    if isinstance(exc, requests.RequestException):
        if exc.response is not None:
            return f"HTTP {exc.response.status_code}: {clean(exc.response.text[:200])}"
        return type(exc).__name__
    return f"{type(exc).__name__}: {exc}"


def notify(alert, only=None):
    """Send to every enabled channel, or just one. Returns {channel: error or None}."""
    results = {}
    for name in enabled_channels():
        if only and name != only:
            continue
        try:
            CHANNELS[name][0](alert)
            results[name] = None
        except Exception as exc:
            results[name] = describe_error(exc)
    return results
