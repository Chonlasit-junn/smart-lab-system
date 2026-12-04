import os
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import psutil


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent_cleanup import CleanupReport, SessionCleanupManager
from agent_outbox import AgentOutbox


class SessionCleanupProcessTests(unittest.TestCase):
    def test_agent_and_bootloader_ancestors_are_not_cleanup_targets(self):
        manager = SessionCleanupManager(
            protected_pid=30, chromium_roots=[], firefox_roots=[], download_roots=[],
        )
        processes = [
            SimpleNamespace(pid=10, info={"name": "launcher.exe"}),
            SimpleNamespace(pid=20, info={"name": "SmartLabDevice.exe"}),
            SimpleNamespace(pid=30, info={"name": "SmartLabDevice.exe"}),
            SimpleNamespace(pid=40, info={"name": "chrome.exe"}),
        ]
        with patch("agent_cleanup.psutil.Process") as current_process, patch(
            "agent_cleanup.psutil.process_iter", return_value=processes,
        ), patch.object(manager, "_belongs_to_current_user", return_value=True):
            current_process.return_value.parents.return_value = processes[:2]
            self.assertEqual(manager._candidate_processes(), [processes[-1]])

    def test_waits_for_forced_browser_exit_before_clearing_files(self):
        manager = SessionCleanupManager(
            chromium_roots=[], firefox_roots=[], download_roots=[], graceful_close_seconds=0,
        )
        browser = Mock(pid=40)
        browser.is_running.return_value = True
        steps = []
        browser.kill.side_effect = lambda: steps.append("kill")

        def wait_for_processes(processes, **_kwargs):
            self.assertEqual(processes, [browser])
            steps.append("wait")
            return ([browser], []) if "kill" in steps else ([], [browser])

        with patch("agent_cleanup.os.name", "nt"), patch.object(
            manager, "_candidate_processes", return_value=[browser],
        ), patch.object(manager, "_request_close_windows"), patch(
            "agent_cleanup.psutil.wait_procs", side_effect=wait_for_processes,
        ), patch.object(
            manager, "clear_browser_data", side_effect=lambda _report: steps.append("clear"),
        ):
            report = manager.cleanup()

        self.assertEqual(steps, ["wait", "kill", "wait", "clear"])
        self.assertEqual(report.force_closed_processes, 1)

    def test_process_failure_does_not_skip_other_cleanup_steps(self):
        manager = SessionCleanupManager(chromium_roots=[], firefox_roots=[], download_roots=[])
        with patch.object(manager, "close_user_applications", side_effect=psutil.AccessDenied()), patch.object(
            manager, "clear_browser_data",
        ) as browser_cleanup, patch.object(manager, "clear_new_downloads") as downloads_cleanup:
            report = manager.cleanup()
        browser_cleanup.assert_called_once_with(report)
        downloads_cleanup.assert_called_once_with(report)
        self.assertEqual(report.errors, ["process_close"])
        self.assertEqual(report.failed_steps, ["process_close"])


class SessionCleanupFileTests(unittest.TestCase):
    def test_download_retry_keeps_files_created_after_the_saved_cutoff(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            downloads = root / "Downloads"
            downloads.mkdir()
            existing = downloads / "session-file.txt"
            existing.touch()
            # NTFS timestamps and the system clock can have different precision.
            existing_times = existing.stat()
            cutoff = max(existing_times.st_ctime_ns, existing_times.st_mtime_ns)
            later = downloads / "added-later.txt"
            later.touch()
            os.utime(later, ns=(cutoff + 10**9, cutoff + 10**9))
            # Persisted snapshot roots are resolved, even when TEMP is an alias.
            manager = SessionCleanupManager(
                user_home=root, chromium_roots=[], firefox_roots=[], download_roots=[downloads],
                download_snapshot=[], download_snapshot_roots=[downloads.resolve()],
                download_cutoff_ns=cutoff,
            )
            report = manager.cleanup(["downloads"])
            self.assertFalse(report.errors, report.errors)
            self.assertFalse(existing.exists())
            self.assertTrue(later.exists())

    def test_cleanup_steps_survive_a_restart(self):
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "outbox.db")
            retry = {"steps": ["downloads"], "download_cutoff_ns": 123}
            AgentOutbox(path).remember_session(7, "test", ["old.txt"], ["downloads"], cleanup_retry=retry)
            outbox = AgentOutbox(path)
            self.assertEqual(outbox.interrupted_session("test"), (7, ["old.txt"], ["downloads"]))
            self.assertEqual(outbox.cleanup_retry(7), retry)

    def test_pending_session_end_is_prioritized_and_scoped_to_the_device(self):
        with tempfile.TemporaryDirectory() as directory:
            outbox = AgentOutbox(str(Path(directory) / "outbox.db"))
            outbox.enqueue("usage", {"session_id": 7}, session_id=7)
            end_id = outbox.enqueue("end_session", {"session_id": 7, "device_id": "A"}, session_id=7)
            self.assertEqual(outbox.pending(limit=1)[0]["event_id"], end_id)
            self.assertTrue(outbox.has_pending_end_for_device("A"))
            self.assertFalse(outbox.has_pending_end_for_device("B"))
            outbox.mark_sent(end_id)
            self.assertFalse(outbox.has_pending_end_for_device("A"))

    def test_redirected_downloads_uses_windows_folder_and_preserves_existing_files(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "Redirected"
            downloads.mkdir()
            old_file = downloads / "existing.txt"
            old_file.touch()
            with patch("agent_cleanup._windows_downloads", return_value=downloads):
                manager = SessionCleanupManager(user_home=root, chromium_roots=[], firefox_roots=[])
            new_file = downloads / "new.txt"
            new_file.touch()
            report = CleanupReport()
            manager.clear_new_downloads(report)
            self.assertTrue(old_file.exists())
            self.assertFalse(new_file.exists())
            self.assertEqual(report.removed_downloads, 1)

    def test_recovery_does_not_delete_from_a_different_downloads_folder(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            new_root = root / "Different"
            new_root.mkdir()
            retained = new_root / "existing.txt"
            retained.touch()
            manager = SessionCleanupManager(
                download_roots=[new_root], download_snapshot=[],
                download_snapshot_roots=[root / "Original"],
            )
            report = CleanupReport()
            manager.clear_new_downloads(report)
            self.assertTrue(retained.exists())
            self.assertEqual(report.errors, ["downloads_snapshot"])

    def test_retries_edge_history_when_temporarily_locked(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            profile = root / "Profile 1"
            profile.mkdir()
            history = profile / "History"
            history.touch()
            locked = PermissionError("sharing violation")
            locked.winerror = 32
            original_unlink = Path.unlink
            lock_errors = []

            def unlink(path, *args, **kwargs):
                if path == history and not lock_errors:
                    lock_errors.append(locked)
                    raise locked
                return original_unlink(path, *args, **kwargs)

            manager = SessionCleanupManager(chromium_roots=[root], firefox_roots=[], download_roots=[])
            report = CleanupReport()
            with patch.object(Path, "unlink", unlink):
                manager.clear_browser_data(report)

            self.assertEqual(lock_errors, [locked])
            self.assertFalse(history.exists())
            self.assertEqual(report.removed_browser_items, 1)
            self.assertEqual(report.errors, [])

    def test_reopened_outbox_recovers_original_download_snapshot(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            downloads = root / "Downloads"
            downloads.mkdir()
            old_file = downloads / "original.txt"
            old_file.write_text("keep", encoding="utf-8")
            manager = SessionCleanupManager(download_roots=[downloads])
            db_path = str(root / "outbox.sqlite3")
            AgentOutbox(db_path).remember_session(
                42, "device-a", list(map(str, manager.download_snapshot)),
                list(map(str, manager.download_snapshot_roots)),
            )
            new_file = downloads / "session.txt"
            new_file.write_text("remove", encoding="utf-8")

            reopened = AgentOutbox(db_path)
            self.assertIsNone(reopened.interrupted_session("device-b"))
            session_id, snapshot, roots = reopened.interrupted_session("device-a")
            recovered = SessionCleanupManager(
                download_roots=[downloads], download_snapshot=snapshot,
                download_snapshot_roots=roots,
            )
            recovered.clear_new_downloads(CleanupReport())
            reopened.forget_session(session_id)

            self.assertTrue(old_file.is_file())
            self.assertFalse(new_file.exists())
            self.assertIsNone(reopened.interrupted_session("device-a"))

    def test_chromium_cleanup_keeps_bookmarks_and_extensions(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "Chrome" / "User Data"
            profile = root / "Default"
            profile.mkdir(parents=True)
            (profile / "Bookmarks").write_text("{}", encoding="utf-8")
            (profile / "History").write_text("history", encoding="utf-8")
            (profile / "Extensions").mkdir()
            (profile / "Extensions" / "extension.txt").write_text(
                "keep",
                encoding="utf-8",
            )
            (profile / "Network").mkdir()
            (profile / "Network" / "Cookies").write_text(
                "cookies",
                encoding="utf-8",
            )

            manager = SessionCleanupManager(
                protected_pid=0,
                chromium_roots=[root],
                firefox_roots=[],
                download_roots=[],
            )
            report = CleanupReport()
            manager.clear_browser_data(report)

            self.assertTrue((profile / "Bookmarks").is_file())
            self.assertTrue((profile / "Extensions" / "extension.txt").is_file())
            self.assertFalse((profile / "History").exists())
            self.assertFalse((profile / "Network" / "Cookies").exists())
            self.assertGreaterEqual(report.removed_browser_items, 2)

    def test_firefox_cleanup_removes_history_but_keeps_bookmarked_place(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "Firefox" / "Profiles"
            profile = root / "test.default"
            profile.mkdir(parents=True)
            places_path = profile / "places.sqlite"
            connection = sqlite3.connect(places_path)
            try:
                connection.executescript(
                    """
                    CREATE TABLE moz_places (
                        id INTEGER PRIMARY KEY,
                        url TEXT NOT NULL
                    );
                    CREATE TABLE moz_bookmarks (
                        id INTEGER PRIMARY KEY,
                        fk INTEGER
                    );
                    CREATE TABLE moz_historyvisits (
                        id INTEGER PRIMARY KEY,
                        place_id INTEGER
                    );
                    CREATE TABLE moz_inputhistory (
                        place_id INTEGER,
                        input TEXT
                    );
                    INSERT INTO moz_places (id, url)
                    VALUES (1, 'https://bookmarked.example'),
                           (2, 'https://history.example');
                    INSERT INTO moz_bookmarks (id, fk) VALUES (1, 1);
                    INSERT INTO moz_historyvisits (id, place_id)
                    VALUES (1, 1), (2, 2);
                    INSERT INTO moz_inputhistory (place_id, input)
                    VALUES (2, 'history');
                    """
                )
                connection.commit()
            finally:
                connection.close()
            (profile / "logins.json").write_text("login", encoding="utf-8")

            manager = SessionCleanupManager(
                protected_pid=0,
                chromium_roots=[],
                firefox_roots=[root],
                download_roots=[],
            )
            report = CleanupReport()
            manager.clear_browser_data(report)

            connection = sqlite3.connect(places_path)
            try:
                place_ids = {
                    row[0]
                    for row in connection.execute("SELECT id FROM moz_places")
                }
                visit_count = connection.execute(
                    "SELECT COUNT(*) FROM moz_historyvisits"
                ).fetchone()[0]
            finally:
                connection.close()

            self.assertEqual(place_ids, {1})
            self.assertEqual(visit_count, 0)
            self.assertFalse((profile / "logins.json").exists())
            self.assertGreaterEqual(report.removed_browser_items, 1)

    def test_only_downloads_created_after_session_start_are_removed(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            downloads = Path(temp_dir) / "Downloads"
            downloads.mkdir()
            old_file = downloads / "old.txt"
            old_file.write_text("keep", encoding="utf-8")

            manager = SessionCleanupManager(
                protected_pid=0,
                chromium_roots=[],
                firefox_roots=[],
                download_roots=[downloads],
            )
            new_folder = downloads / "new-folder"
            new_folder.mkdir()
            new_file = new_folder / "new.txt"
            new_file.write_text("remove", encoding="utf-8")
            report = CleanupReport()

            manager.clear_new_downloads(report)

            self.assertTrue(old_file.is_file())
            self.assertFalse(new_file.exists())
            self.assertEqual(report.removed_downloads, 1)


if __name__ == "__main__":
    unittest.main()
