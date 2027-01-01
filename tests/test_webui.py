"""Run with: python3 -m unittest discover tests"""
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "app"))
import notifiers
import webui

BASE = "# my comment\nUNIFI_URL=https://h\nUNIFI_API_KEY=unifi-secret\n"
EMAIL = {"SMTP_HOST": "mail.example.com", "SMTP_SECURITY": "starttls", "SMTP_PORT": "587",
         "SMTP_USERNAME": "me", "SMTP_PASSWORD": "pa $s=1", "EMAIL_FROM": "", "EMAIL_TO": "a@example.com"}


class WebUITests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.config = os.path.join(tmp.name, "config.env")
        self.write(BASE)
        for patcher in (mock.patch.dict(os.environ),
                        mock.patch.object(webui, "CONFIG_FILE", self.config),
                        mock.patch.object(webui, "DB_FILE", os.path.join(tmp.name, "devices.db"))):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.client = webui.app.test_client()

    def write(self, text):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write(text)

    def post(self, path, **form):
        r = self.client.post(path, data={"csrf": webui.CSRF_TOKEN, **form}, follow_redirects=True)
        return r.status_code, r.get_data(as_text=True)

    def saved(self):
        return notifiers.read_config(self.config)

    def test_save_edit_delete_round_trip(self):
        status, page = self.post("/settings/email", **EMAIL)
        self.assertEqual(status, 200)
        self.assertIn("mail.example.com", page)
        self.assertEqual(self.saved()["SMTP_PASSWORD"], "pa $s=1")

        self.post("/settings/email", **{**EMAIL, "SMTP_PASSWORD": "", "EMAIL_TO": "b@example.com"})
        self.assertEqual(self.saved()["EMAIL_TO"], "b@example.com")
        self.assertEqual(self.saved()["SMTP_PASSWORD"], "pa $s=1")

        self.post("/settings/email/delete")
        notifiers.load_settings(self.config)
        self.assertEqual(notifiers.enabled_channels(), [])
        with open(self.config) as f:
            text = f.read()
        self.assertTrue(text.startswith(BASE))
        self.assertNotIn("pa $s=1", text)
        self.assertEqual(os.listdir(os.path.dirname(self.config)), ["config.env"])

    def test_secrets_are_never_rendered(self):
        self.write(BASE + "DISCORD_WEBHOOK=https://d/HIDE1\nNTFY_URL=https://n/t\nNTFY_TOKEN=HIDE2\nWEBHOOK_URL=https://w/HIDE3\n")
        page = self.client.get("/settings").get_data(as_text=True)
        self.assertIn("https://n/t", page)
        for secret in ("HIDE", "unifi-secret"):
            self.assertNotIn(secret, page)

    def test_saved_secret_cannot_be_redirected(self):
        self.post("/settings/email", **EMAIL)
        for change in ({"SMTP_HOST": "evil.example"}, {"SMTP_SECURITY": "none"}, {"SMTP_PORT": "25"}):
            status, page = self.post("/settings/email", **{**EMAIL, "SMTP_PASSWORD": "", **change})
            self.assertEqual(status, 400)
            self.assertIn("enter it again", page)
        self.assertEqual(self.saved()["SMTP_HOST"], "mail.example.com")
        self.post("/settings/ntfy", NTFY_URL="https://n/t", NTFY_TOKEN="tk")
        self.assertEqual(self.post("/settings/ntfy", NTFY_URL="https://evil/t", NTFY_TOKEN="")[0], 400)

    def test_invalid_input_is_rejected(self):
        bad = [("discord", {"DISCORD_WEBHOOK": "https://d/x\nUNIFI_URL=https://evil"}),
               ("discord", {"DISCORD_WEBHOOK": ""}), ("discord", {"DISCORD_WEBHOOK": "nope"}),
               ("ntfy", {"NTFY_URL": "https://ntfy.sh/"}), ("telegram", {"TELEGRAM_BOT_TOKEN": "x"}),
               ("email", {**EMAIL, "SMTP_PORT": "99999"}), ("email", {**EMAIL, "SMTP_SECURITY": "x"}),
               ("email", {**EMAIL, "SMTP_USERNAME": ""})]
        for name, form in bad:
            with self.subTest(name=name, form=form):
                self.assertEqual(self.post(f"/settings/{name}", **form)[0], 400)
        with open(self.config) as f:
            self.assertEqual(f.read(), BASE)
        self.assertEqual(self.post("/settings/nope")[0], 404)

    def test_posts_without_token_are_refused(self):
        self.post("/settings/webhook", WEBHOOK_URL="https://w/x")
        for path in ("/settings/webhook/delete", "/settings/webhook/test", "/delete/aa"):
            self.assertEqual(self.client.post(path).status_code, 400)
        self.assertEqual(self.saved()["WEBHOOK_URL"], "https://w/x")

    def test_send_test_targets_one_channel(self):
        self.write(BASE + "DISCORD_WEBHOOK=https://d/x\nWEBHOOK_URL=https://w/x\n")
        with mock.patch.object(notifiers.requests, "post") as post:
            _, page = self.post("/settings/webhook/test")
        self.assertEqual([c.args[0] for c in post.call_args_list], ["https://w/x"])
        self.assertIn("test sent", page)

    def test_devices_page_keeps_hostile_names_out_of_scripts(self):
        conn = webui.get_db()
        conn.execute("CREATE TABLE devices(mac TEXT, name TEXT, ip TEXT, connection_type TEXT, first_seen TEXT, last_seen TEXT)")
        conn.execute("INSERT INTO devices VALUES('aa', ?, '', 'WIRED', '', '')", ("');alert(1)//\"><script>",))
        conn.commit()
        conn.close()
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("<script>", page)
        self.assertIn('onsubmit="return confirm(this.dataset.confirm);"', page)
        self.assertIn("/settings", page)
        self.post("/delete/aa")
        self.assertIn("Known Devices: <strong>0<", self.client.get("/").get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
