#!/usr/bin/env python3
from flask import Flask, abort, flash, redirect, render_template_string, request, url_for
import secrets
import sqlite3

import notifiers

DB_FILE = "/opt/unifi-monitor/devices.db"
CONFIG_FILE = "/opt/unifi-monitor/config.env"
app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

# Every form carries this token, so another website open in the same browser
# cannot submit changes here. It is renewed when the service restarts.
CSRF_TOKEN = secrets.token_urlsafe(32)


@app.before_request
def check_csrf():
    if request.method == "POST":
        sent = request.form.get("csrf", "")
        if not secrets.compare_digest(sent.encode(), CSRF_TOKEN.encode()):
            abort(400, "This page is out of date. Go back, reload it and try again.")


@app.context_processor
def template_globals():
    return {"css": CSS, "csrf": CSRF_TOKEN}


def get_db():
    conn = sqlite3.connect(DB_FILE, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


CSS = '''body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;margin:0;background:#111827;color:#e5e7eb}.container{width:95%;max-width:1400px;margin:30px auto}h1{margin-bottom:5px}.subtitle{color:#9ca3af;margin-bottom:25px}.stats{background:#1f2937;padding:15px 20px;border-radius:8px;margin-bottom:20px;display:inline-block}.search{margin-bottom:20px}input[type=text]{width:320px;max-width:75%;padding:10px;border-radius:5px;border:1px solid #4b5563;background:#1f2937;color:#fff}button,.button{padding:9px 15px;border:0;border-radius:5px;cursor:pointer;text-decoration:none}.search-button{background:#2563eb;color:#fff}.clear-button{background:#4b5563;color:#fff}.delete-button{background:#dc2626;color:#fff}table{width:100%;border-collapse:collapse;background:#1f2937;border-radius:8px;overflow:hidden}th{background:#374151;text-align:left;padding:12px}td{padding:12px;border-top:1px solid #374151}tr:hover{background:#263244}a{color:#60a5fa}.mac{font-family:ui-monospace,SFMono-Regular,Menlo,monospace}.wired{color:#34d399}.wireless{color:#60a5fa}@media(max-width:850px){table{font-size:12px}th,td{padding:7px}}
nav{margin-bottom:25px;border-bottom:1px solid #374151}nav a{display:inline-block;padding:10px 18px;color:#9ca3af;text-decoration:none;border-bottom:2px solid transparent}nav a.active{color:#fff;border-color:#2563eb}
.card{background:#1f2937;border-radius:8px;padding:18px 20px;margin-bottom:14px;max-width:760px}.card h2{font-size:18px;margin:0 0 4px}.card form{display:inline}.badge{font-size:12px;font-weight:normal;padding:2px 9px;border-radius:10px;margin-left:8px;background:#374151;color:#9ca3af}.badge.on{background:#065f46;color:#a7f3d0}
dl{display:grid;grid-template-columns:160px 1fr;gap:6px;margin:12px 0}dt,.hint{color:#9ca3af}dd{margin:0;overflow-wrap:anywhere}details{margin-top:12px}summary{cursor:pointer;color:#60a5fa}.field{margin:12px 0}.field label{display:block;margin-bottom:4px}.hint{font-size:13px}input[type=password],select{width:320px;max-width:75%;padding:10px;border-radius:5px;border:1px solid #4b5563;background:#111827;color:#fff;box-sizing:border-box}.card input[type=text]{background:#111827;box-sizing:border-box}
.message{padding:12px 16px;border-radius:6px;margin-bottom:14px;max-width:768px;overflow-wrap:anywhere}.message.ok{background:#065f46}.message.error{background:#7f1d1d}'''

HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>UniFi Device Monitor</title>
<style>{{ css|safe }}</style></head><body><div class="container">
<h1>UniFi Device Monitor</h1><div class="subtitle">Devices remembered by the new-device detection service</div>
<nav><a class="active" href="/">Devices</a><a href="/settings">Settings</a></nav>
<div class="stats">Known Devices: <strong>{{ count }}</strong></div>
<div class="search"><form method="get"><input type="text" name="search" placeholder="Search name, MAC or IP..." value="{{ search }}"> <button class="search-button" type="submit">Search</button> <a class="button clear-button" href="/">Clear</a></form></div>
<table><thead><tr><th><a href="?sort=name&search={{ search }}">Name</a></th><th>MAC Address</th><th>IP Address</th><th>Type</th><th><a href="?sort=first_seen&search={{ search }}">First Seen</a></th><th><a href="?sort=last_seen&search={{ search }}">Last Seen</a></th><th>Action</th></tr></thead><tbody>
{% for d in devices %}<tr><td>{{ d['name'] or 'Unknown' }}</td><td class="mac">{{ d['mac'] }}</td><td>{{ d['ip'] or 'Unknown' }}</td><td>{% if d['connection_type']=='WIRELESS' %}<span class="wireless">Wi-Fi</span>{% elif d['connection_type']=='WIRED' %}<span class="wired">Wired</span>{% else %}{{ d['connection_type'] }}{% endif %}</td><td>{{ d['first_seen'] }}</td><td>{{ d['last_seen'] }}</td><td><form method="post" action="/delete/{{ d['mac'] }}" data-confirm="Forget {{ d['name'] or d['mac'] }}?&#10;&#10;The next time this device is detected, it will generate a NEW DEVICE alert." onsubmit="return confirm(this.dataset.confirm);"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="delete-button">Forget</button></form></td></tr>{% endfor %}
</tbody></table></div></body></html>'''


SETTINGS_HTML = r'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Settings - UniFi Device Monitor</title>
<style>{{ css|safe }}</style></head><body><div class="container">
<h1>UniFi Device Monitor</h1><div class="subtitle">Where new-device alerts are sent</div>
<nav><a href="/">Devices</a><a class="active" href="/settings">Settings</a></nav>
{% for category, text in get_flashed_messages(with_categories=true) %}<div class="message {{ category }}" role="status">{{ text }}</div>{% endfor %}
{% for c in channels %}
<div class="card" id="{{ c.name }}">
<h2>{{ c.label }}<span class="badge {{ 'on' if c.enabled }}">{{ 'On' if c.enabled else 'Incomplete' if c.saved else 'Off' }}</span></h2>
{% if c.saved %}
<dl>{% for f in c.fields if f.is_set %}<dt>{{ f.label }}</dt><dd>{{ '•••••••• (saved)' if f.kind == 'secret' else f.value }}</dd>{% endfor %}</dl>
{% if c.enabled %}<form method="post" action="/settings/{{ c.name }}/test"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="clear-button">Send test</button></form>{% endif %}
<form method="post" action="/settings/{{ c.name }}/delete" data-confirm="Delete the {{ c.label }} settings?" onsubmit="return confirm(this.dataset.confirm);"><input type="hidden" name="csrf" value="{{ csrf }}"><button class="delete-button">Delete</button></form>
{% endif %}
<details {{ 'open' if c.open }}><summary>{{ 'Edit' if c.saved else 'Set up' }}</summary>
<form method="post" action="/settings/{{ c.name }}" autocomplete="off"><input type="hidden" name="csrf" value="{{ csrf }}">
{% for f in c.fields %}<div class="field"><label for="{{ f.key }}">{{ f.label }}{% if f.hint %} <span class="hint">({{ f.hint }})</span>{% endif %}</label>
{% if f.kind == 'secret' %}<input type="password" id="{{ f.key }}" name="{{ f.key }}" autocomplete="new-password" placeholder="{{ 'Leave blank to keep saved value' if f.is_set }}">
{% elif f.kind == 'text' %}<input type="text" id="{{ f.key }}" name="{{ f.key }}" value="{{ f.input }}">
{% else %}<select id="{{ f.key }}" name="{{ f.key }}">{% for o in f.kind %}<option {{ 'selected' if o == f.input }}>{{ o }}</option>{% endfor %}</select>{% endif %}</div>{% endfor %}
<button class="search-button">Save</button></form></details>
</div>{% endfor %}
<p class="hint">Changes apply from the next poll. No restart is needed.</p>
</div></body></html>'''


@app.route("/")
def index():
    search = request.args.get("search", "").strip()
    sort = request.args.get("sort", "last_seen")
    allowed = {"name":"name COLLATE NOCASE ASC", "first_seen":"first_seen DESC", "last_seen":"last_seen DESC"}
    order = allowed.get(sort, allowed["last_seen"])
    conn = get_db()
    if search:
        wildcard = f"%{search}%"
        devices = conn.execute(f"SELECT * FROM devices WHERE name LIKE ? OR mac LIKE ? OR ip LIKE ? ORDER BY {order}", (wildcard,wildcard,wildcard)).fetchall()
    else:
        devices = conn.execute(f"SELECT * FROM devices ORDER BY {order}").fetchall()
    count = conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0]
    conn.close()
    return render_template_string(HTML, devices=devices, count=count, search=search)


@app.route("/delete/<mac>", methods=["POST"])
def delete_device(mac):
    conn = get_db()
    conn.execute("DELETE FROM devices WHERE mac=?", (mac.lower(),))
    conn.commit(); conn.close()
    return redirect(url_for("index"))


def render_settings(edited=None, form=None):
    """Show every channel. After a rejected save, keep what the user typed."""
    notifiers.load_settings(CONFIG_FILE)
    enabled = notifiers.enabled_channels()
    channels = []
    for name, (label, fields) in notifiers.FORMS.items():
        rows = []
        for key, field_label, kind, hint in fields:
            # Secrets never reach the template, only whether one is saved.
            value = "" if kind == "secret" else notifiers.env(key)
            rows.append({
                "key": key, "label": field_label, "kind": kind, "hint": hint,
                "is_set": bool(notifiers.env(key)), "value": value,
                "input": form.get(key, "") if name == edited and kind != "secret" else value,
            })
        # A leftover default such as SMTP_PORT=587 does not count as set up.
        saved = any(notifiers.env(k) for k in notifiers.CHANNELS[name][1])
        channels.append({"name": name, "label": label, "fields": rows, "saved": saved,
                         "enabled": name in enabled, "open": name == edited})
    return render_template_string(SETTINGS_HTML, channels=channels)


def validate(name, form):
    """Return the values to save, or raise ValueError with a message to show."""
    fields = notifiers.FORMS[name][1]
    new = {key: form.get(key, "").strip() for key, *_ in fields}
    if any(not v.isprintable() for v in new.values()):
        raise ValueError("Settings cannot contain line breaks or control characters.")

    # A blank secret means "keep the saved one", unless its destination changed:
    # with no login on this page, anyone on the LAN could otherwise have a saved
    # password sent to a server of their own.
    destination = {"email": ("SMTP_HOST", "SMTP_PORT", "SMTP_SECURITY"), "ntfy": ("NTFY_URL",)}.get(name, ())
    moved = any(new[key] != notifiers.env(key) for key in destination)
    for key, label, kind, _ in fields:
        if kind == "secret" and not new[key] and notifiers.env(key):
            if name == "email" and not new["SMTP_USERNAME"]:
                continue  # login turned off, so drop the password
            if moved:
                raise ValueError(f"{label}: enter it again, because the server settings changed.")
            new[key] = notifiers.env(key)

    labels = {key: label for key, label, *_ in fields}
    for key in notifiers.CHANNELS[name][1]:
        if not new[key]:
            raise ValueError(f"{labels[key]} is required.")
    for key in ("DISCORD_WEBHOOK", "NTFY_URL", "WEBHOOK_URL"):
        if key in new and not new[key].startswith(("http://", "https://")):
            raise ValueError(f"{labels[key]} must start with http:// or https://")
    if name == "ntfy" and new["NTFY_URL"].rstrip("/").count("/") < 3:
        raise ValueError("Topic URL must include the topic, e.g. https://ntfy.sh/my-topic")
    if name == "email":
        if new["SMTP_SECURITY"] not in ("starttls", "ssl", "none"):
            raise ValueError("Security must be starttls, ssl or none.")
        port = new["SMTP_PORT"]
        if port and not (port.isascii() and port.isdigit() and 0 < int(port) < 65536):
            raise ValueError("Port must be a number from 1 to 65535.")
        if not new["EMAIL_FROM"] and not new["SMTP_USERNAME"]:
            raise ValueError("From address is required when there is no username.")
    return new


def require_channel(name):
    if name not in notifiers.FORMS:
        abort(404)
    notifiers.load_settings(CONFIG_FILE)
    return notifiers.FORMS[name][0]


@app.route("/settings")
def settings():
    return render_settings()


@app.route("/settings/<name>", methods=["POST"])
def save_channel(name):
    label = require_channel(name)
    try:
        notifiers.write_settings(CONFIG_FILE, validate(name, request.form))
    except ValueError as exc:
        flash(f"{label} was not saved. {exc}", "error")
        return render_settings(name, request.form), 400
    flash(f"{label} saved. Use Send test to check it.", "ok")
    return redirect(url_for("settings"))


@app.route("/settings/<name>/delete", methods=["POST"])
def delete_channel(name):
    label = require_channel(name)
    notifiers.write_settings(CONFIG_FILE, {key: "" for key, *_ in notifiers.FORMS[name][1]})
    flash(f"{label} deleted.", "ok")
    return redirect(url_for("settings"))


@app.route("/settings/<name>/test", methods=["POST"])
def test_channel(name):
    label = require_channel(name)
    results = notifiers.notify(notifiers.build_test_alert(), only=name)
    if name not in results:
        flash(f"{label} is not set up.", "error")
    elif results[name]:
        flash(f"{label} test failed. {results[name]}", "error")
    else:
        flash(f"{label} test sent.", "ok")
    return redirect(url_for("settings"))


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=8080, debug=False)
