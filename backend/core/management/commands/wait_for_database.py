"""Wait for the configured database before running startup migrations."""
import os
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connections, OperationalError


def wait_for_database(connection, timeout, report, *, clock=time.monotonic, sleep=time.sleep):
    deadline = clock() + timeout
    delay = 2
    while True:
        try:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
            return
        except OperationalError as exc:
            # PostgreSQL exposes SQLSTATE for server-side errors. Authentication,
            # missing databases and other permanent errors must not be hidden.
            state = getattr(exc.__cause__, "sqlstate", None)
            if state and not (state.startswith("08") or state in {"57P01", "57P02", "57P03", "53300"}):
                raise CommandError("Database connection rejected (SQLSTATE %s); check configuration." % state) from None
            remaining = deadline - clock()
            if remaining <= 0:
                raise CommandError("Database readiness timed out after %s seconds; check PostgreSQL logs." % timeout) from None
            report("Database not ready; retrying in %s seconds (%s seconds remaining)." %
                   (max(1, int(min(delay, remaining))), int(remaining)))
        finally:
            connection.close()
        sleep(min(delay, max(0, deadline - clock())))
        delay = min(delay * 2, 30)


class Command(BaseCommand):
    help = "Wait for a usable database connection before startup migrations."
    requires_system_checks = []

    def handle(self, *args, **options):
        try:
            timeout = int(os.environ.get("MAKERVAULT_DATABASE_STARTUP_TIMEOUT", "1800"))
            if not 1 <= timeout <= 86400:
                raise ValueError
        except ValueError:
            raise CommandError("MAKERVAULT_DATABASE_STARTUP_TIMEOUT must be an integer from 1 to 86400 seconds.") from None
        self.stdout.write("Waiting for database readiness (up to %s seconds)..." % timeout)
        wait_for_database(connections["default"], timeout, self.stdout.write)
        self.stdout.write("Database ready.")
