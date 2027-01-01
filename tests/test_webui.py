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
        webui.failures.clear()
        conn = webui.get_db()
        conn.execute("CREATE TABLE devices(mac TEXT, name TEXT, ip TEXT, connection_type TEXT, first_seen TEXT, last_seen TEXT)")
        conn.close()

    def write(self, text):
        with open(self.config, "w", encoding="utf-8") as f:
            f.write(text)

    def post(self, path, client=None, **form):
        client = client or self.client
        with client.session_transaction() as session:
            token = session.setdefault("csrf", "test-token")
        r = client.post(path, data={"csrf": token, **form}, follow_redirects=True)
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
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.config))), ["config.env", "devices.db"])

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
        conn.execute("INSERT INTO devices VALUES('aa', ?, '', 'WIRED', '', '')", ("');alert(1)//\"><script>",))
        conn.commit()
        conn.close()
        page = self.client.get("/").get_data(as_text=True)
        self.assertNotIn("<script>", page)
        self.assertIn('onsubmit="return confirm(this.dataset.confirm);"', page)
        self.assertIn("/settings", page)
        self.post("/delete/aa")
        self.assertIn("Known Devices: <strong>0<", self.client.get("/").get_data(as_text=True))

    def set_password(self, password, **form):
        return self.post("/settings/login", new=password, repeat=password, **form)

    def test_login_protects_every_page(self):
        self.assertEqual(self.set_password("correct horse")[0], 200)
        self.assertNotIn("correct horse", str(self.saved()))
        self.assertEqual(self.client.get("/settings").status_code, 200)  # stays logged in

        other = webui.app.test_client()
        for rule in webui.app.url_map.iter_rules():
            if rule.endpoint == "login":
                continue
            path = rule.rule.replace("<name>", "email").replace("<mac>", "aa").replace("<path:filename>", "x")
            method = "POST" if "POST" in rule.methods else "GET"
            with self.subTest(path=path):
                r = other.open(path, method=method)
                self.assertEqual((r.status_code, r.location), (302, "/login"))

        self.assertEqual(self.post("/login", other, password="wrong")[0], 401)
        self.post("/login", other, password="correct horse")
        self.assertEqual(other.get("/settings").status_code, 200)
        self.post("/logout", other)
        self.assertEqual(other.get("/settings").status_code, 302)

    def test_changing_password_needs_current_and_ends_other_sessions(self):
        self.set_password("first password")
        other = webui.app.test_client()
        self.post("/login", other, password="first password")
        self.assertEqual(self.set_password("second password", current="nope")[0], 400)
        self.assertEqual(self.post("/settings/login/delete", current="nope")[0], 400)
        self.assertEqual(other.get("/settings").status_code, 200)
        self.assertEqual(self.set_password("second password", current="first password")[0], 200)
        self.assertEqual(other.get("/settings").status_code, 302)

        self.post("/settings/login/delete", current="second password")
        self.assertEqual(other.get("/settings").status_code, 200)

    def test_bad_new_passwords_are_rejected(self):
        self.assertEqual(self.set_password("short")[0], 400)
        self.assertEqual(self.post("/settings/login", new="long enough", repeat="different")[0], 400)
        self.assertNotIn("WEBUI_PASSWORD_HASH", self.saved())

    def test_repeated_wrong_passwords_are_blocked(self):
        self.set_password("correct horse")
        other = webui.app.test_client()
        for _ in range(5):
            self.post("/login", other, password="wrong")
        self.assertIn("Too many", self.post("/login", other, password="correct horse")[1])
        with mock.patch.object(webui.time, "monotonic", return_value=webui.time.monotonic() + 61):
            self.post("/login", other, password="correct horse")
        self.assertEqual(other.get("/settings").status_code, 200)


if __name__ == "__main__":
    unittest.main()
