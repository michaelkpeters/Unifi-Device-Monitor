"""Notification channels for UniFi New Device Monitor.

A channel is enabled by filling in its settings in config.env. Any number of
channels can be enabled at once.

To add another channel: write a send_xxx(alert) function that raises on
failure, then add it to CHANNELS with the settings it requires.
"""
import os
import smtplib
import ssl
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


def notify(alert):
    """Send to every enabled channel. Returns {channel: error or None}."""
    results = {}
    for name in enabled_channels():
        try:
            CHANNELS[name][0](alert)
            results[name] = None
        except Exception as exc:
            results[name] = describe_error(exc)
    return results
