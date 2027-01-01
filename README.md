# UniFi New Device Monitor

A lightweight self-hosted service that watches the official local UniFi Network API and sends a notification **only when a previously unseen MAC address appears**.

It also provides a small LAN-only web UI for viewing the learned-device database and forgetting old devices. Forgetting a device causes it to be treated as new the next time the monitor sees it.

## Features

- Alerts only for devices not previously recorded by the monitor
- Notifications by Discord, email, ntfy, Telegram, Pushover, or generic webhook, in any combination
- Uses the official local UniFi Network API
- SQLite device history with no automatic expiration
- Simple dark-mode web UI on TCP/8080
- Search by device name, IP address, or MAC address
- **Settings** tab to view, add, edit, test, and delete notification channels
- Optional password login for the web UI
- One-click **Forget** action for old devices
- Initial baseline prevents alert storms during first installation
- Runs as two systemd services
- Designed for a tiny Debian LXC
- Existing database is preserved when the installer is re-run

## How it works

```text
UniFi Network
     |
     | Local API
     v
UniFi Monitor ---------> Discord / email / ntfy / ...
     |
     v
 devices.db
     ^
     |
 Web UI :8080
```

On the first run, every currently connected UniFi client is inserted into `devices.db` as the trusted baseline. No notifications are sent for that initial import.

Afterward, the monitor polls UniFi at the configured interval. If a connected client's MAC address does not exist in SQLite, the service sends one alert to each configured channel and records the device.

Rows do not expire automatically. A known device can therefore disappear for months and return without being reported as new.

## Requirements

- UniFi Network with Local Application API / Integrations support
- A UniFi API key
- An account or server for at least one notification channel
- Debian/Ubuntu-based LXC or VM
- Network access from the monitor to the UniFi gateway

Ubiquiti exposes version-specific local Network API documentation from **UniFi Network > Integrations**. The monitor uses the site and client endpoints exposed by that API.

## Option 1: Proxmox one-line installation

Run this **on the Proxmox VE host**:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/michaelkpeters/Unifi-Device-Monitor/main/proxmox-install.sh)"
```

The installer will:

1. Pick the next available container ID by default.
2. Ask for hostname, RAM, disk, bridge, and storage.
3. Download a Debian 12 LXC template if necessary.
4. Create an unprivileged LXC with DHCP networking.
5. Run the application installer inside the new container.
6. Prompt for the UniFi API key and notification channels.
7. Automatically discover the UniFi Site ID.
8. Start the monitor and web UI.

Default LXC resources are intentionally small:

- 1 vCPU
- 512 MB RAM
- 256 MB swap
- 8 GB disk
- DHCP
- Unprivileged container

## Option 2: Existing Debian LXC

Run this as root inside an existing Debian/Ubuntu-based LXC or VM:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/michaelkpeters/Unifi-Device-Monitor/main/install.sh)"
```

The installer prompts for:

- UniFi gateway URL
- UniFi API key
- Polling interval
- Notification channels

It automatically calls `/v1/sites` to discover the site ID. If more than one site is returned, it asks which site to monitor.

## UniFi API key

Generate an API key from the Network application's **Integrations** area. Keep the key private.

The default gateway URL is:

```text
https://192.168.0.1
```

For UniFi OS gateways, the application uses the Network proxy path:

```text
/proxy/network/integration/v1/...
```

## Notifications

A channel is on when its settings are filled in `config.env`, and off when they are blank. Use as many as you like.

| Channel | Required settings | Optional settings |
| --- | --- | --- |
| Discord | `DISCORD_WEBHOOK` | |
| Email (SMTP) | `SMTP_HOST`, `EMAIL_TO` | `SMTP_SECURITY`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `EMAIL_FROM` |
| ntfy | `NTFY_URL` (full topic URL) | `NTFY_TOKEN` |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | |
| Pushover | `PUSHOVER_APP_TOKEN`, `PUSHOVER_USER_KEY` | |
| Webhook | `WEBHOOK_URL` | |

Notes:

- **Email:** `SMTP_SECURITY` is `starttls` (default, port 587), `ssl` (port 465), or `none`. `EMAIL_FROM` defaults to `SMTP_USERNAME`. Gmail requires an [app password](https://support.google.com/accounts/answer/185833), not your normal password.
- **ntfy:** anyone who knows a topic name on the public ntfy.sh server can read it, so pick one that is hard to guess.
- **Webhook:** sends a JSON `POST` with `event`, `title`, `description`, `message`, and a `device` object containing `name`, `connection`, `ip`, `mac`, and `connected_at`. Works with Home Assistant, n8n, Node-RED, and similar tools.

The easiest way to manage channels is the web UI's **Settings** tab. Changes there apply from the next poll, with no restart.

Send a test to every configured channel:

```bash
python3 /opt/unifi-monitor/unifi_monitor.py --test
```

If some channels fail, the others still deliver, the failure is logged, and the device is recorded. If every channel fails, the alert is retried on the next poll.

A new device produces an alert similar to:

```text
⚠️ New Device Detected

Device:       Example Phone
Connection:   WIRELESS
IP Address:   192.168.1.123
MAC Address:  aa:bb:cc:dd:ee:ff
Connected At: 2026-09-13T14:22:00Z
```

## Web UI

After installation:

```text
http://LXC-IP:8080
```

The web UI displays:

- Name
- MAC address
- IP address
- Wired/Wi-Fi type
- First seen by this monitor
- Last seen by this monitor
- Forget button

### Settings

The **Settings** tab lists every notification channel, with buttons to set up, edit, test, and delete each one. It writes to `config.env`.

Saved passwords, tokens, and webhook URLs are never shown. Leave one blank when editing to keep it. If you change the mail server or ntfy URL, you must enter its password or token again.

### Forgetting a device

Clicking **Forget** removes its row from SQLite.

If that device is currently online, it may be rediscovered on the next polling cycle and immediately produce a new-device alert. If it is offline, it will alert the next time it appears.

This is useful when retiring an old phone, laptop, IoT device, etc.

## Service management

Monitor status:

```bash
systemctl status unifi-monitor
```

Web UI status:

```bash
systemctl status unifi-monitor-web
```

Live monitor logs:

```bash
journalctl -u unifi-monitor -f
```

Restart both services:

```bash
systemctl restart unifi-monitor unifi-monitor-web
```

## Database

SQLite database:

```text
/opt/unifi-monitor/devices.db
```

List devices manually:

```bash
sqlite3 /opt/unifi-monitor/devices.db \
  'SELECT mac,name,ip,first_seen,last_seen FROM devices ORDER BY last_seen DESC;'
```

The database is intentionally retained indefinitely and is not removed or overwritten by the installer.

## Configuration

Configuration file:

```text
/opt/unifi-monitor/config.env
```

Example:

```ini
UNIFI_URL=https://192.168.0.1
UNIFI_SITE_ID=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
UNIFI_API_KEY=...
POLL_INTERVAL=60
VERIFY_TLS=false
DISCORD_WEBHOOK=https://discord.com/api/webhooks/...
```

See `config.env.example` for every notification setting. Write values as-is, without quotes.

The installer sets permissions to `0600` because this file contains credentials.

Notification changes are picked up on the next poll. After editing any other setting, restart the monitor:

```bash
systemctl restart unifi-monitor
```

## Updating

Re-run the existing-LXC installer:

```bash
bash -c "$(curl -fsSL https://raw.githubusercontent.com/michaelkpeters/Unifi-Device-Monitor/main/install.sh)"
```

When an existing configuration is detected, choose to keep it. You can then add or change notification channels. Application files and systemd units will be refreshed while `devices.db` remains untouched.

## Security notes

The web UI has an **optional login, which is off by default**. Until you set a password, anyone who can reach the page can change or delete notification channels. Set one under **Settings > Web UI login**.

- Only a hash of the password is stored, as `WEBUI_PASSWORD_HASH` in `config.env`.
- Five wrong passwords in a row block that address for a minute.
- Changing the password logs out other browsers, and so does restarting the web UI.
- **Forgot the password?** Blank `WEBUI_PASSWORD_HASH` in `config.env` and reload the page.
- The page is served over plain HTTP, so the password is not encrypted on the network. Put it behind an HTTPS reverse proxy if that matters to you.

Do not expose TCP/8080 directly to the Internet. If remote access is required, use a VPN or place the service behind an authenticated reverse proxy.

The installer currently uses `VERIFY_TLS=false` by default because many local UniFi gateways use certificates that are not trusted by the LXC. If your gateway presents a certificate trusted by the container, set:

```ini
VERIFY_TLS=true
```

## Project layout

```text
.
├── app/
│   ├── notifiers.py
│   ├── unifi_monitor.py
│   └── webui.py
├── systemd/
│   ├── unifi-monitor.service
│   └── unifi-monitor-web.service
├── tests/
│   ├── test_notifications.py
│   └── test_webui.py
├── config.env.example
├── install.sh
├── proxmox-install.sh
├── LICENSE
└── README.md
```

## License

MIT License. See `LICENSE`.

## Disclaimer

This is a community project and is not affiliated with or endorsed by Ubiquiti Inc. UniFi is a trademark of its respective owner.

This project was vibe-cobed via ChatGPT.
