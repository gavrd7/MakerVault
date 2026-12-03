from unittest.mock import MagicMock, Mock
from django.core.management.base import CommandError
from django.db import OperationalError
from django.test import SimpleTestCase

from core.management.commands.wait_for_database import wait_for_database


class DatabaseStartupTests(SimpleTestCase):
    def test_recovery_retries_then_succeeds(self):
        conn = MagicMock()
        conn.cursor.side_effect = [OperationalError("starting up"), OperationalError("starting up"), MagicMock()]
        now = [0]
        delays = []
        def sleep(seconds):
            delays.append(seconds)
            now[0] += seconds
        report = Mock()
        wait_for_database(conn, 1800, report, clock=lambda: now[0], sleep=sleep)
        self.assertEqual(delays, [2, 4])
        self.assertEqual(conn.close.call_count, 3)
        self.assertEqual(report.call_count, 2)

    def test_timeout_is_bounded_and_backoff_capped(self):
        conn = MagicMock()
        conn.cursor.side_effect = OperationalError("starting up")
        now = [0]
        delays = []
        def sleep(seconds):
            delays.append(seconds)
            now[0] += seconds
        with self.assertRaisesMessage(CommandError, "timed out"):
            wait_for_database(conn, 100, Mock(), clock=lambda: now[0], sleep=sleep)
        self.assertEqual(now[0], 100)
        self.assertLessEqual(max(delays), 30)

    def test_permanent_server_error_is_not_retried(self):
        conn = MagicMock()
        class Rejected(Exception):
            sqlstate = "28P01"
        error = OperationalError("sensitive connection details")
        error.__cause__ = Rejected()
        conn.cursor.side_effect = error
        sleep = Mock()
        with self.assertRaisesMessage(CommandError, "28P01"):
            wait_for_database(conn, 1800, Mock(), sleep=sleep)
        sleep.assert_not_called()
        conn.close.assert_called_once()

    def test_ready_database_executes_query_and_closes_connection(self):
        conn = MagicMock()
        sleep = Mock()
        wait_for_database(conn, 1800, Mock(), sleep=sleep)
        conn.cursor.return_value.__enter__.return_value.execute.assert_called_once_with("SELECT 1")
        conn.close.assert_called_once()
        sleep.assert_not_called()
