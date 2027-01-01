# Changelog

## Unreleased

- Added email (SMTP), ntfy, Telegram, Pushover, and generic webhook notifications alongside Discord.
- Discord is now optional; existing configurations keep working unchanged.
- Added `unifi_monitor.py --test` to send a test notification.
- The installer can add or change channels without re-entering the UniFi settings.
- Webhook URLs and tokens are no longer written to the logs when a notification fails.

## 1.0.0 - 2026-09-13

- Initial release.
- UniFi local API polling.
- First-seen MAC detection backed by SQLite.
- Discord webhook alerts.
- Searchable web UI with Forget action.
- Existing-LXC installer.
- Proxmox VE LXC installer.
