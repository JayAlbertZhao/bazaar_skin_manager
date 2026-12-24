from __future__ import annotations

import hashlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / "tools"
if str(TOOLS) not in sys.path:
    sys.path.insert(0, str(TOOLS))

import support_report
import update_service


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, traceback):
        self.close()
        return False


class UpdateServiceTests(unittest.TestCase):
    def test_semantic_versions_are_compared_without_lexical_mistakes(self) -> None:
        self.assertTrue(update_service.is_newer_version("1.10.0", "1.9.9"))
        self.assertTrue(update_service.is_newer_version("v2.0.0", "1.99.99"))
        self.assertFalse(update_service.is_newer_version("1.4.3", "1.4.4"))
        self.assertTrue(update_service.is_newer_version("1.4.4", "1.4.4-preview"))

    def test_latest_release_requires_official_github_urls(self) -> None:
        payload = {
            "tag_name": "v1.4.4",
            "html_url": "https://github.com/JayAlbertZhao/bazaar_skin_manager/releases/tag/v1.4.4",
            "draft": False,
            "prerelease": False,
            "body": "notes",
            "assets": [
                {
                    "name": "TheBazaarModManager-Setup-1.4.4.exe",
                    "browser_download_url": "https://github.com/JayAlbertZhao/bazaar_skin_manager/releases/download/v1.4.4/TheBazaarModManager-Setup-1.4.4.exe",
                    "size": 123,
                    "digest": "sha256:" + "0" * 64,
                }
            ],
        }

        def opener(request, timeout):
            self.assertEqual(request.full_url, update_service.LATEST_RELEASE_API)
            self.assertGreater(timeout, 0)
            return FakeResponse(json.dumps(payload).encode("utf-8"))

        result = update_service.fetch_latest_release("1.4.3", opener=opener)
        self.assertTrue(result["update_available"])
        self.assertEqual(result["version"], "1.4.4")

        payload["assets"][0]["browser_download_url"] = "https://attacker.invalid/update.exe"
        with self.assertRaisesRegex(RuntimeError, "unexpected asset URL"):
            update_service.fetch_latest_release("1.4.3", opener=opener)

    def test_installer_download_requires_matching_published_hash(self) -> None:
        installer_bytes = b"verified release installer"
        digest = hashlib.sha256(installer_bytes).hexdigest()
        filename = "TheBazaarModManager-Setup-1.4.4.exe"
        installer_url = f"https://github.com/example/releases/{filename}"
        sidecar_url = installer_url + ".sha256"
        release = {
            "version": "1.4.4",
            "url": "https://github.com/example/releases/tag/v1.4.4",
            "assets": [
                {
                    "name": filename,
                    "url": installer_url,
                    "size": len(installer_bytes),
                    "digest": f"sha256:{digest}",
                },
                {
                    "name": filename + ".sha256",
                    "url": sidecar_url,
                    "size": 100,
                    "digest": "",
                },
            ],
        }

        def opener(request, timeout):
            if request.full_url == sidecar_url:
                return FakeResponse(f"{digest}  {filename}\n".encode("ascii"))
            if request.full_url == installer_url:
                return FakeResponse(installer_bytes)
            raise AssertionError(request.full_url)

        with tempfile.TemporaryDirectory() as temp:
            result = update_service.download_release_installer(
                release, Path(temp), opener=opener
            )
            output = Path(result["path"])
            self.assertEqual(output.read_bytes(), installer_bytes)
            self.assertEqual(result["sha256"], digest)

            cached = mock.Mock(side_effect=opener)
            update_service.download_release_installer(release, Path(temp), opener=cached)
            self.assertEqual([c.args[0].full_url for c in cached.call_args_list], [sidecar_url])
            output.write_bytes(b"!" * len(installer_bytes))
            update_service.download_release_installer(release, Path(temp), opener=cached)
            self.assertEqual(output.read_bytes(), installer_bytes)

            release["assets"][0]["digest"] = "sha256:" + "f" * 64
            with self.assertRaisesRegex(RuntimeError, "disagree"):
                update_service.download_release_installer(
                    release, Path(temp), opener=opener
                )

    def test_direct_installer_launch_allows_forced_manager_shutdown(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            installer = Path(temp) / "update.exe"
            installer.write_bytes(b"MZ")
            with mock.patch.object(update_service.subprocess, "Popen") as popen:
                update_service.launch_verified_installer(installer)
            arguments = popen.call_args.args[0]
            self.assertEqual(arguments[0], str(installer.resolve()))
            self.assertIn("/FORCECLOSEAPPLICATIONS", arguments)

    def test_windows_update_waits_for_manager_exit_before_starting_setup(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            installer = Path(temp) / "manager's update.exe"
            installer.write_bytes(b"MZ")
            with (
                mock.patch.object(update_service.os, "name", "nt"),
                mock.patch.object(Path, "is_file", return_value=True),
                mock.patch.object(update_service.subprocess, "Popen") as popen,
            ):
                update_service.launch_verified_installer(
                    installer,
                    wait_for_pid=4321,
                    wait_for_parent_pid=1234,
                )
            command_line = popen.call_args.args[0]
            command = command_line[-1]
            self.assertIn("Wait-Process -Id 4321", command)
            self.assertIn("Wait-Process -Id 1234", command)
            self.assertIn("Start-Sleep -Milliseconds 300", command)
            self.assertIn("manager''s update.exe", command)
            self.assertIn("/FORCECLOSEAPPLICATIONS", command)
            self.assertEqual(popen.call_args.kwargs["stdin"], subprocess.DEVNULL)


class SupportReportTests(unittest.TestCase):
    def test_ui_checks_each_launch_and_only_copies_feedback(self) -> None:
        ui = (TOOLS / "bazaar_skin_manager_ui_v12.py").read_text(encoding="utf-8")
        self.assertIn("self._check_for_updates(manual=False)", ui)
        self.assertNotIn("last_update_check_utc", ui)
        self.assertNotIn("_copy_and_open_feedback", ui)
        self.assertNotIn("github_issue_url", ui)
        self.assertIn("复制脱敏诊断", ui)

    def test_ui_defers_setup_until_frozen_manager_processes_exit(self) -> None:
        ui = (TOOLS / "bazaar_skin_manager_ui_v12.py").read_text(encoding="utf-8")
        self.assertIn("wait_for_pid=os.getpid()", ui)
        self.assertIn("wait_for_parent_pid=", ui)
        self.assertIn("self.root.after_idle(self.root.destroy)", ui)
        self.assertNotIn("self.root.after(400, self.root.destroy)", ui)

    def test_report_redacts_local_identity_and_credentials(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            log = root / "ui-error.log"
            log.write_text(
                "C:\\Users\\Alice\\secret.png\n"
                "token=ghp_not_for_public\n"
                "player 76561198012345678\n"
                "alice@example.com\n",
                encoding="utf-8",
            )
            with mock.patch.dict(
                "os.environ",
                {"USERPROFILE": "C:\\Users\\Alice"},
                clear=False,
            ):
                report = support_report.build_diagnostic_report(
                    manager_version="1.4.4",
                    error_log=log,
                    game={"path": "C:\\Users\\Alice\\Games\\The Bazaar"},
                )
            self.assertNotIn("Alice", report)
            self.assertNotIn("ghp_not_for_public", report)
            self.assertNotIn("76561198012345678", report)
            self.assertNotIn("alice@example.com", report)
            self.assertIn("<redacted>", report)
            self.assertIn("<steam-id>", report)

    def test_error_log_is_appended_instead_of_overwritten(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            log = Path(temp) / "ui-error.log"
            support_report.append_error_log(log, "first", "one")
            support_report.append_error_log(log, "second", "two")
            text = log.read_text(encoding="utf-8")
            self.assertIn("first", text)
            self.assertIn("second", text)

if __name__ == "__main__":
    unittest.main()
