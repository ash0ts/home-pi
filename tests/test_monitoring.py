"""Inspect opt-in systemd examples without launching a service or sending a push."""

from configparser import ConfigParser
from pathlib import Path
import shlex
import unittest


UNITS = Path(__file__).resolve().parents[1] / "docs/monitoring"


def unit(name, kind="service"):
    parser = ConfigParser(interpolation=None)
    parser.optionxform = str
    with (UNITS / f"home-pi-{name}.{kind}").open() as source:
        parser.read_file(source)
    return parser[kind.title()]


class MonitoringExamples(unittest.TestCase):
    def test_heartbeat_is_independent_and_checks_cover_the_full_selection(self):
        heartbeat = unit("heartbeat")
        checks = unit("checks")
        self.assertNotIn("ExecStartPre", heartbeat)
        self.assertNotIn("WorkingDirectory", heartbeat)
        self.assertEqual(heartbeat["DynamicUser"], "yes")
        self.assertEqual(checks["User"], "CHECKOUT_OWNER")
        self.assertEqual(shlex.split(checks["ExecStartPre"]),
                         ["/usr/bin/env", "./pi", "doctor", "--operations", "--summary"])
        self.assertEqual(unit("heartbeat", "timer")["OnUnitActiveSec"], "5min")
        self.assertEqual(unit("checks", "timer")["OnUnitActiveSec"], "30min")

    def test_push_targets_stay_in_separate_private_credentials(self):
        for name in ("heartbeat", "checks"):
            with self.subTest(name=name):
                service = unit(name)
                self.assertEqual(service["LoadCredential"], f"push:/etc/home-pi/{name}.curl")
                argv = shlex.split(service["ExecStart"])
                self.assertEqual(argv[:2], ["/usr/bin/curl", "--disable"])
                self.assertEqual(argv[argv.index("--proto") + 1], "=https")
                self.assertEqual(argv[-2:], ["--config", "${CREDENTIALS_DIRECTORY}/push"])
                self.assertNotIn("://", service["ExecStart"])
                self.assertNotIn("--insecure", argv)
                self.assertNotIn("-k", argv)
                for flag in ("-S", "--show-error", "-v", "--verbose"):
                    self.assertNotIn(flag, argv)
                expected_stream = "null" if name == "heartbeat" else "journal"
                self.assertEqual(service["StandardOutput"], expected_stream)
                self.assertEqual(service["StandardError"], expected_stream)

    def test_backup_grants_no_pause_or_scope_override_and_never_catches_up(self):
        service = unit("backup")
        self.assertEqual(service["User"], "CHECKOUT_OWNER")
        self.assertEqual(service["UMask"], "0077")
        self.assertEqual(service["KillMode"], "mixed")
        self.assertEqual(shlex.split(service["ExecStart"]), ["/usr/bin/env", "./scripts/backup.sh"])
        self.assertNotIn("EnvironmentFile", service)
        timer = unit("backup", "timer")
        self.assertIn("OnCalendar", timer)
        self.assertFalse(timer.getboolean("Persistent"))
        self.assertNotIn("OnBootSec", timer)
        self.assertNotIn("OnActiveSec", timer)
