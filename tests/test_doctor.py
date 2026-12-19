import contextlib
from datetime import datetime, timedelta, timezone
import importlib.util
import io
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import doctor
import modules


def completed(stdout="", returncode=0, stderr=""):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class DoctorTests(unittest.TestCase):
    def test_disabled_services_and_explicit_scope(self):
        # Compose already filters disabled profiles; enabled ones retain profiles metadata.
        model = {"services": {"pihole": {}, "webtop": {"profiles": ["browser"]}}}
        self.assertEqual(doctor.selected_services(model, {}), ["pihole", "webtop"])
        self.assertEqual(doctor.selected_services(model, {}, ["webtop"]), ["webtop"])
        with self.assertRaises(doctor.ConfigError):
            doctor.selected_services({"services": {"pihole": {}}}, {}, ["webtop"])

    def test_stopped_required_service_fails(self):
        with patch.object(doctor, "run_compose", return_value=completed("a" * 64)), patch.object(doctor, "docker", return_value=completed('["exited", "none", []]')):
            result, _, _ = doctor.container_observation("pihole")
        self.assertEqual(result["status"], "FAIL")
        self.assertFalse(doctor.successful([result]))

    def test_missing_container_and_probe_errors_are_redacted(self):
        secret = "synthetic-never-print-this-token"
        with patch.object(doctor, "run_compose", return_value=completed(secret, 1, secret)):
            result, identifier, _ = doctor.container_observation("pihole")
        self.assertEqual(result["status"], "FAIL")
        self.assertIsNone(identifier)
        self.assertNotIn(secret, json.dumps(result))

    def test_inspect_selects_no_environment_or_health_logs(self):
        with patch.object(doctor, "run_compose", return_value=completed("b" * 64)), patch.object(doctor, "docker", return_value=completed('["running", "healthy", []]')) as call:
            result, _, _ = doctor.container_observation("pihole")
        self.assertEqual(result["status"], "PASS")
        self.assertNotIn(".Config.Env", str(call.call_args))
        self.assertNotIn(".State.Health.Log", str(call.call_args))

    def test_http_401_proves_liveness_only(self):
        connection = Mock()
        connection.getresponse.return_value.status = 401
        with patch.object(doctor.http.client, "HTTPSConnection", return_value=connection):
            result = doctor.http_observation("webtop", (3002, "https", "/"))
        self.assertEqual(result["status"], "PASS")
        self.assertIn("login has not been tested", result["evidence"])
        connection.close.assert_called_once()

    def test_local_certificate_exception_cannot_follow_a_changed_service_port_or_path(self):
        with patch.object(doctor.ssl, '_create_unverified_context') as local, \
                patch.object(doctor.ssl, 'create_default_context') as verified, \
                patch.object(doctor.http.client, 'HTTPSConnection') as conn:
            conn.return_value.getresponse.return_value.status = 401
            for service, port, path in [('webtop', 3002, '/'), ('portainer', 9443, '/api/status')]:
                doctor.http_observation(service, (port, 'https', path))
                doctor.http_observation(service, (port + 1, 'https', path))
                doctor.http_observation(service, (port, 'https', '/private'))
            self.assertEqual(local.call_count, 2)
            self.assertEqual(verified.call_count, 4)

    def test_media_endpoints_cannot_pass_if_login_challenge_is_missing(self):
        for service, port, path in (("media-gateway", 8090, "/"), ("torrserver", 8091, "/dav/")):
            for code in (200, 207, 302, 401, 403, 502):
                with self.subTest(service=service, code=code), patch.object(doctor.http.client, "HTTPConnection") as connection:
                    connection.return_value.getresponse.return_value.status = code
                    result = doctor.http_observation(service, (port, "http", path))
                    self.assertEqual(result["status"], "PASS" if code == 401 else "FAIL")

    def test_http_failure_and_tls_failure_fail(self):
        for failure in (ssl.SSLError("secret-value"), ConnectionRefusedError("secret-value")):
            with self.subTest(failure=type(failure)), patch.object(doctor.http.client, "HTTPSConnection", side_effect=failure):
                result = doctor.http_observation("webtop", (3002, "https", "/"))
            self.assertEqual(result["status"], "FAIL")
            self.assertNotIn("secret-value", json.dumps(result))

    def test_http_endpoint_follows_namespace_owner(self):
        model = {"services": {"webtop": {"network_mode": "service:gluetun"}, "gluetun": {"ports": [{"target": 3001, "published": "3002", "host_ip": "127.0.0.1"}]}}}
        self.assertEqual(doctor.http_endpoint("webtop", model), (3002, "https", "/"))

    def test_http_checks_follow_catalog_and_keep_health_paths(self):
        entries = modules.catalog()
        entries["fixture"] = {"services": ["custom"], "access": [
            {"service": "custom", "scheme": "http", "path": "/check", "auth": "application", "https_port": 9111}]}
        ports = [{"host_ip": "127.0.0.1", "published": "4521", "target": 1234}]
        model = {"services": {name: {"ports": ports} for name in ("custom", "netdata", "portainer")}}
        with patch.object(modules, "catalog", return_value=entries):
            self.assertEqual(doctor.http_endpoint("custom", model), (4521, "http", "/check"))
            self.assertEqual(doctor.http_endpoint("netdata", model), (4521, "http", "/api/v1/info"))
            self.assertEqual(doctor.http_endpoint("portainer", model), (4521, "https", "/api/status"))
            with patch.object(doctor, "disk_observations", return_value=[]):
                checks = doctor.collect({}, {"services": {}}, [])
            self.assertIn("container.custom", {c["id"] for c in checks if c["status"] == "SKIP"})

    def test_pihole_non_json_upstreams_compared_without_printing_values(self):
        spec = {"environment": {"FTLCONF_dns_upstreams": "1.1.1.1;9.9.9.9"}}
        with patch.object(doctor, "docker", return_value=completed("[ 1.1.1.1, 9.9.9.9 ]\n")):
            result = doctor.upstream_observation("a" * 64, spec)
        self.assertEqual(result["status"], "PASS")
        self.assertNotIn("1.1.1.1", json.dumps(result))
        with patch.object(doctor, "docker", return_value=completed("[ 8.8.8.8 ]\n")):
            self.assertEqual(doctor.upstream_observation("a" * 64, spec)["status"], "FAIL")

    def test_tailscale_enrollment_not_crash_or_node_dump(self):
        private = json.dumps({"BackendState": "NeedsLogin", "Peer": {"private-device": "secret"}})
        with patch.object(doctor, "docker", return_value=completed(private, 1)):
            result = doctor.tailscale_observation("a" * 64)
        self.assertEqual(result["status"], "NEEDS_CONFIGURATION")
        self.assertNotIn("private-device", json.dumps(result))
        self.assertNotIn("secret", json.dumps(result))

    def test_actual_bindings_must_match_declared_policy(self):
        spec = {"ports": [{"host_ip": "127.0.0.1", "published": "8080", "target": 8080}]}
        response = completed(json.dumps({"8080/tcp": [{"HostIp": "0.0.0.0", "HostPort": "8080"}]}))
        with patch.object(doctor, "docker", return_value=response):
            self.assertEqual(doctor.listener_observation("homer", "a" * 64, spec)["status"], "FAIL")
        response.stdout = json.dumps({"8080/tcp": [{"HostIp": "127.0.0.1", "HostPort": "8080"}]})
        with patch.object(doctor, "docker", return_value=response):
            self.assertEqual(doctor.listener_observation("homer", "a" * 64, spec)["status"], "PASS")

    def test_dns_empty_success_is_not_healthy(self):
        with patch.object(doctor, "dns_query", return_value=("NOERROR", [])):
            checks = doctor.dns_observations({"DNS_PROBE_SERVER": "127.0.0.1"})
        self.assertEqual([c["status"] for c in checks], ["FAIL", "FAIL", "NEEDS_CONFIGURATION"])

    def test_pihole_listener_follows_reviewed_mode_without_claiming_network_safety(self):
        for declared, actual, expected in (('local', 'LOCAL', 'PASS'), ('all', 'ALL', 'PASS'),
                                           ('local', 'ALL', 'FAIL'), ('all', 'LOCAL', 'FAIL')):
            spec = {'environment': {'FTLCONF_dns_listeningMode': declared}}
            with self.subTest(declared=declared, actual=actual), patch.object(doctor, 'docker',
                    side_effect=[completed('127.0.0.1:8081'), completed(actual)]):
                result = doctor.listener_observation('pihole', 'a' * 64, spec)
            self.assertEqual(result['status'], expected)
            if expected == 'PASS':
                self.assertIn('remote denial remains untested', result['evidence'])

    def test_dns_fixture_and_missing_binary(self):
        env = {"DNS_PROBE_SERVER": "127.0.0.1", "DNS_BLOCK_TEST_NAME": "blocked.example", "DNS_BLOCK_TEST_ADDRESS": "0.0.0.0"}
        with patch.object(doctor, "dns_query", side_effect=[("NOERROR", ["1.1.1.1"])] * 2 + [("NOERROR", ["0.0.0.0"])] * 2):
            checks = doctor.dns_observations(env)
        self.assertTrue(all(c["status"] == "PASS" for c in checks))
        with patch.object(doctor.subprocess, "run", side_effect=FileNotFoundError):
            self.assertEqual(doctor.dns_query("127.0.0.1", "example.com"), ("missing", []))

    def test_dns_requires_declared_target(self):
        self.assertEqual(doctor.dns_observations({})[0]["status"], "NEEDS_CONFIGURATION")

    def test_home_missing_and_invalid_evidence_never_passes(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            self.assertTrue(all(c["status"] == "NEEDS_CONFIGURATION" for c in doctor.home_checks(path)))
            path.write_text(json.dumps({"schema_version": 1, "checks": [{"id": "secret-unknown-control"}]}))
            path.chmod(0o600)
            result = doctor.home_checks(path)
            self.assertTrue(all(c["status"] == "NEEDS_CONFIGURATION" for c in result))
            self.assertNotIn("secret-unknown-control", json.dumps(result))

    def test_fresh_manual_evidence_only_and_no_free_text_echo(self):
        now = datetime(2026, 10, 5, tzinfo=timezone.utc)
        row = {"id": "router_support", "scope": "owner", "status": "PASS", "method": "manual", "observed_at": doctor.stamp(now), "evidence_supplied": True, "evidence": "secret-never-echo"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "evidence.json"
            path.write_text(json.dumps({"schema_version": 1, "checks": [row]}))
            path.chmod(0o600)
            result = doctor.home_checks(path, now)
            self.assertEqual(result[0]["status"], "PASS")
            self.assertNotIn("secret-never-echo", json.dumps(result))
            self.assertEqual(doctor.home_checks(path, now + timedelta(days=31))[0]["status"], "NEEDS_CONFIGURATION")
            row["method"] = "automatic"
            path.write_text(json.dumps({"schema_version": 1, "checks": [row]}))
            self.assertEqual(doctor.home_checks(path, now)[0]["status"], "NEEDS_CONFIGURATION")

    def test_home_only_fatal_in_explicit_mode(self):
        runtime = doctor.check("container.homer", "PASS", "Ready")
        missing_home = doctor.check("home.accounts", "NEEDS_CONFIGURATION", "Unknown", module="home-baseline", scope="owner", method="manual")
        self.assertTrue(doctor.successful([runtime, missing_home]))
        self.assertFalse(doctor.successful([runtime, missing_home], True))

    def test_unreadable_named_volume_is_unknown_baseline_not_runtime_failure(self):
        volume = "/var/lib/docker/volumes/fixture/_data"
        usage = Mock(total=100, free=90)
        def read_usage(path):
            if path == volume:
                raise PermissionError("Docker-owned directory")
            return usage
        with patch.object(doctor.shutil, "disk_usage", side_effect=read_usage):
            checks = doctor.disk_observations([{"Source": volume, "Type": "volume", "RW": True}])
        pending = [row for row in checks if row["status"] == "NEEDS_CONFIGURATION"]
        self.assertEqual(len(pending), 1)
        self.assertEqual(pending[0]["module"], "home-baseline")
        self.assertTrue(doctor.successful(checks))
        self.assertFalse(doctor.successful(checks, home_baseline=True))

    def test_device_binds_are_excluded_and_unknown_capacity_is_reported(self):
        mounts = [{"Source": source, "Destination": target, "Type": "bind", "RW": True}
                  for source, target in doctor.modules.SYSTEM_BINDS]
        with patch.object(doctor.shutil, "disk_usage", return_value=Mock(total=0, free=0)) as usage:
            checks = doctor.disk_observations(mounts)
        usage.assert_called_once_with(str(doctor.ROOT))
        self.assertEqual(checks[0]["status"], "NEEDS_CONFIGURATION")

    def test_low_volume_space_and_unreadable_bind_still_fail_runtime(self):
        path = "/fixture/state"
        for kind, error in (("volume", False), ("bind", True)):
            with self.subTest(kind=kind):
                def read_usage(value):
                    if value == path and error:
                        raise PermissionError("Unavailable application bind")
                    return Mock(total=100, free=10 if value == path else 90)
                with patch.object(doctor.shutil, "disk_usage", side_effect=read_usage):
                    checks = doctor.disk_observations([{"Source": path, "Type": kind, "RW": True}])
                self.assertFalse(doctor.successful(checks))

    def test_cli_missing_config_returns_valid_redacted_json(self):
        output = io.StringIO()
        with patch.object(doctor, "load_env", side_effect=doctor.ConfigError("secret-config-value")), contextlib.redirect_stdout(output):
            status = doctor.main(["--json", "--evidence", "/nonexistent/home-evidence.json"])
        payload = json.loads(output.getvalue())
        self.assertEqual(status, 1)
        self.assertEqual(payload["schema_version"], 1)
        self.assertFalse(payload["runtime_ready"])
        self.assertFalse(payload["home_baseline_verified"])
        self.assertNotIn("secret-config-value", output.getvalue())
        for row in payload["checks"]:
            self.assertTrue({"id", "scope", "status", "method", "observed_at", "evidence", "next_action"}.issubset(row))

    def test_unconfigured_summary_is_short_and_never_calls_docker(self):
        output = io.StringIO()
        with patch.object(doctor, "load_env", side_effect=doctor.ConfigError("private-value")), \
                patch.object(doctor, "docker") as docker, contextlib.redirect_stdout(output):
            status = doctor.main(["--summary", "--evidence", "/nonexistent/home-evidence.json"])
        docker.assert_not_called()
        self.assertEqual(status, 1)
        self.assertIn("docs/setup.md", output.getvalue())
        self.assertNotIn("private-value", output.getvalue())
        self.assertLessEqual(len(output.getvalue().splitlines()), 4)

    def test_household_checks_report_full_scope_without_changing_runtime_exit(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enter_patches(tmp)
        model = {"services": {"tailscale": {}, "homer": {}, "uptime-kuma": {}}}
        failed_route = ("uptime-kuma", "FAIL", "Missing enrollment.", "Check private route records.")
        healthy = [doctor.check("container.homer", "PASS", "Container running.")]
        def run(*flags):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = doctor.main([*flags, "--services", "homer"])
            return code, output.getvalue()
        with patch.object(doctor, "load_env", return_value={"SECRET": "private-value"}), \
                patch.object(doctor, "run_compose", return_value=completed(json.dumps(model))), \
                patch.object(doctor, "docker", side_effect=lambda *args, **kwargs: completed(
                    '28.0.0' if args[0] == "version" else '{"Driver":"iptables"}')), \
                patch.object(doctor, "collect", side_effect=lambda *args: list(healthy)), \
                patch.object(doctor, "home_checks", return_value=[]), \
                patch.object(doctor.access, "audit_routes", return_value=[failed_route]) as audit, \
                patch.object(doctor, "full_backup_status", return_value=("FAIL", "Backup is 40 hours old.", "Check timer.")) as backup:
            code, summary = run("--summary")
            self.assertEqual(code, 0)
            self.assertIn("Requested services — ready", summary)
            self.assertIn("Household checks — incomplete", summary)
            self.assertIn("Backup is 40 hours old", summary)
            self.assertIn("Next step — Check private route records.", summary)
            self.assertNotIn("private-value", summary)
            self.assertEqual(backup.call_args.args[1], set(model["services"]))
            self.assertEqual(audit.call_args.args[0], model)
            code, raw = run("--json", "--home-baseline")
            self.assertEqual(code, 1)
            result = json.loads(raw)
            self.assertTrue(result["runtime_ready"])
            self.assertFalse(result["home_baseline_verified"])
            self.assertEqual(result["services"], ["homer"])
            failures = {c["id"] for c in result["checks"] if c["status"] == "FAIL"}
            self.assertEqual(failures, {"access.uptime-kuma", "backup.full"})
            audit.return_value = [("homer", "SKIP", "No route.", "")]
            backup.return_value = ("PASS", "Covers 3 of 3 selected services.", "")
            code, summary = run("--summary", "--home-baseline")
            self.assertEqual(code, 0)
            self.assertIn("Covers 3 of 3", summary)
            self.assertIn("No outstanding checks", summary)

    def enter_patches(self, tmp):
        for module in (doctor, modules):
            replace = patch.object(module, "ROOT", Path(tmp.name))
            replace.start()
            self.addCleanup(replace.stop)

    def test_automatic_checks_fail_and_recover_independently_of_owner_review(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.enter_patches(tmp)
        model = {"services": {"tailscale": {}, "homer": {}}}
        def run(*args):
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                code = doctor.main(["--json", *args])
            return code, json.loads(output.getvalue())
        healthy = ("PASS", "Covers all services.", "")
        with patch.object(doctor, "load_env", return_value={}), \
                patch.object(doctor, "run_compose", return_value=completed(json.dumps(model))), \
                patch.object(doctor, "engine_observation", return_value=doctor.check("docker.engine", "PASS", "Ready")), \
                patch.object(doctor, "firewall_observation", return_value=doctor.check("docker.firewall_backend", "NEEDS_CONFIGURATION", "Check", module="home-baseline")), \
                patch.object(doctor, "collect", side_effect=lambda *args: [doctor.check("container.homer", "PASS", "Ready")]), \
                patch.object(doctor, "home_checks", wraps=doctor.home_checks) as review, \
                patch.object(doctor.access, "audit_routes", return_value=[]) as routes, \
                patch.object(doctor, "full_backup_status", return_value=healthy) as backup:
            code, payload = run("--operations")
            self.assertEqual(code, 0)
            self.assertTrue(payload["operations_ready"])
            self.assertFalse(payload["home_baseline_verified"])
            review.assert_not_called()
            code, payload = run("--home-baseline")
            self.assertEqual(code, 1)
            self.assertTrue(payload["operations_ready"])
            self.assertTrue(any(row["method"] == "manual" for row in payload["checks"]))
            for bad in ["FAIL", "NEEDS_CONFIGURATION"]:
                backup.return_value = (bad, "Backup requires attention.", "Check backup.")
                self.assertEqual(run("--operations")[0], 1)
                self.assertEqual(run()[0], 0)
            backup.return_value = healthy
            routes.return_value = [("homer", "FAIL", "Unexpected listener.", "Check Serve.")]
            self.assertEqual(run("--operations")[0], 1)
            routes.return_value = []
            marker = Path(tmp.name) / doctor.WRITER_MARKER
            marker.parent.mkdir()
            marker.write_text("SENSITIVE-WRITER-ID")
            code, payload = run("--operations")
            self.assertEqual(code, 1)
            self.assertNotIn("SENSITIVE-WRITER-ID", json.dumps(payload))
            marker.unlink()
            self.assertEqual(run("--operations")[0], 0)

    def test_operations_cannot_silently_skip_services_or_include_owner_review(self):
        for args in (["--services", "homer"], ["--home-baseline"]):
            with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit), patch.object(doctor, "run_compose") as compose:
                doctor.main(["--operations", *args])
            compose.assert_not_called()

    def test_declared_storage_checked_separately_from_space_without_disclosing_paths(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(modules, "ROOT", Path(tmp)):
            mount = Path(tmp) / "private-location"
            mount.mkdir()
            marker = Path(tmp) / "local/storage.json"
            marker.parent.mkdir()
            marker.write_text(json.dumps({"mounts": [{"path": str(mount)}]}))
            model = {"services": {"homer": {"volumes": [{"type": "bind", "source": str(mount), "target": "/assets"}]}}}
            result = doctor.storage_observation(model)
            self.assertEqual(result["status"], "FAIL")
            self.assertNotIn("private-location", str(result))
            with patch.object(modules.os.path, "ismount", return_value=True):
                self.assertEqual(doctor.storage_observation(model)["status"], "PASS")

    def test_engine_observation_redacts_server_errors(self):
        for response, status in ((completed("27.0.0"), "FAIL"), (completed("28.0.0"), "PASS"),
                                 (doctor.ConfigError("private-value"), "NEEDS_CONFIGURATION")):
            with patch.object(doctor, "docker", side_effect=[response]):
                row = doctor.engine_observation()
            self.assertEqual(row["status"], status)
            self.assertNotIn("private-value", str(row))

    def test_requested_runtime_reports_disabled_optional_skip(self):
        model = {"services": {"homer": {"ports": [{"target": 8080, "published": "8080"}]}}}
        with patch.object(doctor, "listener_observation", return_value=None), \
                patch.object(doctor, "container_observation", return_value=(doctor.check("container.homer", "PASS", "ready"), "a" * 64, [])), patch.object(doctor, "http_observation", return_value=doctor.check("http.homer", "PASS", "ready")), patch.object(doctor, "disk_observations", return_value=[]):
            checks = doctor.collect({}, model, ["homer"])
        for name in ("webtop", "home-assistant", "syncthing"):
            row = next(c for c in checks if c["id"] == "container." + name)
            self.assertEqual(row["status"], "SKIP")
            self.assertFalse(row["required"])

    def test_syncthing_ownership_observation_reads_user_spec(self):
        with tempfile.TemporaryDirectory() as tmp:
            uid, gid = os.getuid(), os.getgid()
            spec = {"user": f"{uid}:{gid}"}
            mounts = [{"Destination": "/var/syncthing", "Source": tmp}]
            self.assertEqual(doctor.ownership_observation("syncthing", spec, mounts)["status"], "PASS")
            mismatch = {"user": f"{uid + 1}:{gid}"}
            self.assertEqual(doctor.ownership_observation("syncthing", mismatch, mounts)["status"], "FAIL")

    def test_review_cli_records_and_renews_mode0600_evidence(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(doctor, "ROOT", Path(tmp)), patch.object(doctor, "reject_root"):
            evidence = Path(tmp) / "local/home-evidence.json"
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(doctor.review_main(["--evidence", str(evidence), "--record", "accounts", "--dry-run"]), 0)
            self.assertFalse(evidence.exists())
            err = io.StringIO()
            with contextlib.redirect_stderr(err):
                self.assertEqual(doctor.review_main(["--evidence", str(evidence), "--renew"]), 1)
            self.assertIn("No existing PASS", err.getvalue())
            with contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(doctor.review_main(["--evidence", str(evidence), "--record", "router_support", "dns_coverage"]), 0)
            self.assertEqual(evidence.stat().st_mode & 0o777, 0o600)
            rows = {item["id"]: item for item in json.loads(evidence.read_text())["checks"]}
            self.assertEqual(rows["router_support"]["scope"], "owner")
            self.assertEqual(rows["dns_coverage"]["scope"], "network")
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(doctor.review_main(["--evidence", str(evidence), "--renew", "--json"]), 0)
            self.assertEqual(json.loads(out.getvalue())["updated"], ["dns_coverage", "router_support"])


if __name__ == "__main__":
    unittest.main()
