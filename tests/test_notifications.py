"""Run with: python3 -m unittest discover tests

Uses throwaway HTTP and SMTP servers on localhost; nothing leaves the machine.
"""
import importlib
import json
import os
import socketserver
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import notifiers

CLIENT = {"name": "Evil\r\nBcc: x@example.com", "type": "WIRELESS", "ipAddress": None,
          "macAddress": "AA:BB:CC:DD:EE:FF", "connectedAt": "2027-01-01T00:00:00Z"}


class HTTPHandler(BaseHTTPRequestHandler):
    def do_POST(self):
        body = self.rfile.read(int(self.headers["Content-Length"])).decode()
        self.server.seen.append((self.path, dict(self.headers), body))
        self.send_response(500 if "fail" in self.path else 200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


class SMTPHandler(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 test\r\n")
        while line := self.rfile.readline().decode().strip():
            self.server.seen.append(line)
            if line.upper() == "DATA":
                self.wfile.write(b"354 go\r\n")
                while (row := self.rfile.readline().decode().rstrip("\r\n")) != ".":
                    self.server.seen.append(row)
            self.wfile.write(b"221 bye\r\n" if line.upper() == "QUIT" else b"250 ok\r\n")


class NotificationTests(unittest.TestCase):
    def serve(self, cls, handler):
        server = cls(("127.0.0.1", 0), handler)
        server.seen = []
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def setUp(self):
        self.http = self.serve(HTTPServer, HTTPHandler)
        self.url = f"http://127.0.0.1:{self.http.server_port}"
        patcher = mock.patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for _, keys in notifiers.CHANNELS.values():
            for key in keys:
                os.environ.pop(key, None)
        self.alert = notifiers.build_alert(CLIENT)

    def test_channels_enabled_only_when_complete(self):
        self.assertEqual(notifiers.enabled_channels(), [])
        os.environ.update(TELEGRAM_BOT_TOKEN="t", DISCORD_WEBHOOK=self.url, SMTP_HOST="")
        self.assertEqual(notifiers.enabled_channels(), ["discord"])

    def test_discord(self):
        os.environ["DISCORD_WEBHOOK"] = self.url + "/hook"
        self.assertEqual(notifiers.notify(self.alert), {"discord": None})
        fields = json.loads(self.http.seen[0][2])["embeds"][0]["fields"]
        self.assertEqual(fields[2]["value"], "Unknown")

    def test_ntfy(self):
        os.environ.update(NTFY_URL=self.url + "/my-topic/", NTFY_TOKEN="tk")
        self.assertEqual(notifiers.notify(self.alert), {"ntfy": None})
        path, headers, body = self.http.seen[0]
        self.assertEqual((path, json.loads(body)["topic"]), ("/", "my-topic"))
        self.assertEqual(headers["Authorization"], "Bearer tk")

    def test_telegram_and_pushover(self):
        os.environ.update(TELEGRAM_BOT_TOKEN="tok", TELEGRAM_CHAT_ID="42",
                          PUSHOVER_APP_TOKEN="app", PUSHOVER_USER_KEY="usr")
        with mock.patch.object(notifiers.requests, "post") as post:
            self.assertEqual(notifiers.notify(self.alert), {"telegram": None, "pushover": None})
        telegram, pushover = post.call_args_list
        self.assertTrue(telegram.args[0].endswith("/bottok/sendMessage"))
        self.assertEqual(telegram.kwargs["json"]["chat_id"], "42")
        self.assertEqual(pushover.kwargs["data"]["user"], "usr")

    def test_email_headers_cannot_be_injected(self):
        smtp = self.serve(socketserver.TCPServer, SMTPHandler)
        os.environ.update(SMTP_HOST="127.0.0.1", SMTP_PORT=str(smtp.server_address[1]), SMTP_SECURITY="none",
                          SMTP_USERNAME="", EMAIL_FROM="a@example.com", EMAIL_TO="b@example.com, c@example.com")
        self.assertEqual(notifiers.notify(self.alert), {"email": None})
        recipients = [s for s in smtp.seen if s.lower().startswith("rcpt")]
        self.assertEqual(len(recipients), 2)
        self.assertFalse([s for s in smtp.seen if s.startswith("Bcc:")])
        self.assertIn("MAC Address: AA:BB:CC:DD:EE:FF", smtp.seen)

    def test_one_failure_does_not_stop_others_or_leak_url(self):
        os.environ.update(DISCORD_WEBHOOK=self.url + "/fail-SECRET", WEBHOOK_URL=self.url + "/ok")
        results = notifiers.notify(self.alert)
        self.assertIsNone(results["webhook"])
        self.assertIn("HTTP 500", results["discord"])
        self.assertNotIn("SECRET", results["discord"])
        self.assertEqual(json.loads(self.http.seen[1][2])["device"]["mac"], "AA:BB:CC:DD:EE:FF")

    def test_monitor_retries_only_when_every_channel_failed(self):
        class Stop(BaseException):
            pass

        with tempfile.TemporaryDirectory() as tmp:
            config = os.path.join(tmp, "config.env")
            with open(config, "w") as f:
                f.write("UNIFI_URL=x\nUNIFI_SITE_ID=x\nUNIFI_API_KEY=x\nSMTP_PASSWORD=a b$c=d\n")
            real_open = open
            with mock.patch("builtins.open", lambda p, *a, **k: real_open(
                    config if p == "/opt/unifi-monitor/config.env" else p, *a, **k)):
                monitor = importlib.import_module("unifi_monitor")
            self.assertEqual(os.environ["SMTP_PASSWORD"], "a b$c=d")
            monitor.DB_FILE = os.path.join(tmp, "devices.db")
            conn = monitor.db_connect()
            self.addCleanup(conn.close)
            known = {"macAddress": "00:00:00:00:00:01"}
            polls = [[known], [known, CLIENT], [known, CLIENT], [known, CLIENT]]
            outcomes = [{"a": "down", "b": "down"}, {"a": "down", "b": None}]
            with mock.patch.object(monitor, "db_connect", return_value=conn), \
                 mock.patch.object(monitor, "CONFIG_FILE", config), \
                 mock.patch.object(monitor, "get_clients", side_effect=polls), \
                 mock.patch.object(monitor.time, "sleep", side_effect=[None, None, Stop]), \
                 mock.patch.object(monitor.notifiers, "notify", side_effect=outcomes) as notify:
                with self.assertRaises(Stop):
                    monitor.monitor()
            self.assertEqual(notify.call_count, 2)
            self.assertEqual(conn.execute("SELECT COUNT(*) FROM devices").fetchone()[0], 2)
            conn.close()


if __name__ == "__main__":
    unittest.main()
