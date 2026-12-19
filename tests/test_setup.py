"""Installer regressions use disposable checkouts and fake external commands."""

import base64
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "scripts"))
import configure
from lib import config, selection
import setup as setup_module


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="home pi test ")
        self.root = Path(self.temporary.name) / "checkout with spaces"
        self.root.mkdir()
        shutil.copy2(REPO / "setup.sh", self.root / "setup.sh")
        shutil.copy2(REPO / "docker-compose.yaml", self.root / "docker-compose.yaml")
        shutil.copytree(REPO / "scripts", self.root / "scripts", ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copytree(REPO / "modules", self.root / "modules")
        self.fakebin = Path(self.temporary.name) / "bin"
        self.fakebin.mkdir()
        self.calls = Path(self.temporary.name) / "calls.jsonl"
        fake = self.fakebin / "docker"
        fake.write_text("#!/usr/bin/env python3\nimport json,os,sys\nwith open(os.environ['TEST_CALLS'], 'a') as f:\n f.write(json.dumps({'args':sys.argv[1:], 'env':{k:v for k,v in os.environ.items() if k in ('COMPOSE_FILE','COMPOSE_PROFILES','COMPOSE_PROJECT_NAME','PIHOLE_PASSWORD')}})+'\\n')\nprint(os.environ.get('TEST_OUTPUT',''))\nsys.exit(int(os.environ.get('TEST_EXIT','0')))\n")
        fake.chmod(0o755)
        self.env = dict(os.environ, PATH=str(self.fakebin) + os.pathsep + os.environ["PATH"],
                        TEST_CALLS=str(self.calls), PYTHONDONTWRITEBYTECODE="1")
        for key in ("PI_DOCKER_SUDO", "DOCKER_CONTEXT", "DOCKER_CONFIG"):
            self.env.pop(key, None)
        self.env["DOCKER_HOST"] = "unix:///var/run/docker.sock"
        self.addCleanup(self.temporary.cleanup)

    def run_setup(self, *args):
        return subprocess.run([str(self.root / "setup.sh"), *args], cwd=self.temporary.name,
                              capture_output=True, text=True, env=self.env)

    def configure(self):
        result = self.run_setup("configure", "--project-name", "retained-project")
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def test_foreign_cwd_and_spaces_idempotence_secret_permissions(self):
        result = self.configure()
        path = self.root / ".env"
        data = path.read_bytes()
        values = config.load_env(path)
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertEqual(len(base64.b64decode(values["SPEEDTEST_APP_KEY"][7:])), 32)
        self.assertNotIn(values["PIHOLE_PASSWORD"], result.stdout + result.stderr)
        self.assertNotIn(values["SPEEDTEST_APP_KEY"], result.stdout + result.stderr)
        again = self.run_setup("configure")
        self.assertEqual(again.returncode, 0, again.stderr)
        self.assertEqual(path.read_bytes(), data)
        self.assertFalse(self.calls.exists())
        self.assertFalse((Path(self.temporary.name) / ".env").exists())

    def test_preserves_user_bytes_and_adds_only_missing(self):
        key = "base64:" + base64.b64encode(b"a" * 32).decode()
        original = f"# Owner comment\r\nSPEEDTEST_APP_KEY='{key}'\r\nCUSTOM='$(touch must-not-exist)'\r\n"
        (self.root / ".env").write_bytes(original.encode())
        self.configure()
        self.assertTrue((self.root / ".env").read_bytes().startswith(original.encode()))
        self.assertFalse((self.root / "must-not-exist").exists())

    def test_retained_history_alone_prevents_new_configuration(self):
        (self.root / "local/update-history").mkdir(parents=True)
        result = self.run_setup("configure", "--project-name", "retained-project")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse(self.calls.exists())

    def test_invalid_existing_key_never_rotated_or_disclosed(self):
        original = b"SPEEDTEST_APP_KEY=base64:invalid-synthetic-secret\n"
        (self.root / ".env").write_bytes(original)
        result = self.run_setup("configure", "--project-name", "retained-project")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / ".env").read_bytes(), original)
        self.assertIn("migration", result.stderr)
        self.assertNotIn("invalid-synthetic-secret", result.stderr + result.stdout)

    def test_missing_key_with_retained_speedtest_data_never_generates_replacement(self):
        state = self.root / "speedtest-tracker/config"
        state.mkdir(parents=True)
        (state / "database.sqlite").write_bytes(b"retained")
        path = self.root / ".env"
        for original in (None, b"COMPOSE_PROJECT_NAME=retained-project\n"):
            if original:
                path.write_bytes(original)
            for options in (["--dry-run"], []):
                result = self.run_setup("configure", "--project-name", "retained-project", *options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("SPEEDTEST_APP_KEY", result.stderr)
                self.assertEqual(path.read_bytes() if path.exists() else None, original)
                self.assertFalse((self.root / "local/selection.json").exists())
        self.assertFalse(self.calls.exists())

    def test_lost_config_cannot_assign_fresh_selection_to_an_existing_node(self):
        state = self.root / "tailscale/var-lib"
        state.mkdir(parents=True)
        (state / "fixture").write_text("retained")
        result = self.run_setup("configure", "--project-name", "retained-project")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Recover", result.stderr)
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / "local/selection.json").exists())
        self.assertFalse(self.calls.exists())

    def test_retained_media_blocks_fresh_configuration(self):
        state = self.root / "torrserver/config"
        state.mkdir(parents=True)
        (state / "fixture").write_text("retained")
        result = self.run_setup("configure", "--project-name", "retained-project")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse(self.calls.exists())

    def test_missing_disk_cannot_hide_previously_selected_or_deployed_speedtest(self):
        local = self.root / "local"
        local.mkdir()
        path = self.root / ".env"
        original = b"COMPOSE_PROJECT_NAME=retained-project\n"
        path.write_bytes(original)
        for name, data in (("selection.json", {"modules": ["diagnostics"]}),
                           ("current-deployment.json", {"services": {"speedtest-tracker": {}}}),
                           ("last-full-backup.json", {"services": ["speedtest-tracker"]})):
            marker = local / name
            marker.write_text(json.dumps(data))
            with self.subTest(name=name):
                result = self.run_setup("configure")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("SPEEDTEST_APP_KEY", result.stderr)
                self.assertEqual(path.read_bytes(), original)
            marker.unlink()

    def test_explicit_import_rechecks_even_when_selection_exists(self):
        self.configure()
        path = self.root / "local/selection.json"
        before = path.read_bytes()
        with patch.object(selection, "ROOT", self.root), patch.object(config, "ROOT", self.root), \
                patch("modules.ROOT", self.root), patch.object(selection, "docker") as run:
            run.return_value.stdout = "pihole\nhomer\ntailscale\nsyncthing\n"
            with self.assertRaisesRegex(config.ConfigError, "differ"):
                selection.initialize(existing=True)
            run.return_value.stdout = "pihole\nhomer\ntailscale\nuptime-kuma\n"
            self.assertEqual(selection.initialize(existing=True), ["health"])
            self.assertEqual(run.call_count, 2)
            for labels in ("uptime-kuma\n", "pihole\nhomer\ntailscale\nuptime-kuma\nuptime-kuma\n"):
                run.return_value.stdout = labels
                with self.assertRaisesRegex(config.ConfigError, "Missing core|Duplicate"):
                    selection.initialize(existing=True)
        self.assertEqual(path.read_bytes(), before)

    def test_first_start_refuses_a_stopped_project_before_creating_directories(self):
        self.configure()
        with patch.object(setup_module, "ROOT", self.root), patch.object(config, "ROOT", self.root), \
                patch.object(setup_module, "platform_check"), patch.object(setup_module.shutil, "which", return_value=True), \
                patch.object(setup_module, "check_docker_versions"), patch("modules.selected", return_value=[]), \
                patch("modules.validate", return_value={"services": {"homer": {}}}), \
                patch.object(setup_module.shutil, "disk_usage", return_value=SimpleNamespace(total=10**10, free=10**10)), \
                patch.object(setup_module, "docker", return_value=subprocess.CompletedProcess([], 0, "abc123")) as runner:
            with self.assertRaisesRegex(config.ConfigError, "stopped services"):
                setup_module.preflight()
            runner.assert_called_once_with("ps", "--all", "--quiet", "--filter", "label=com.docker.compose.project=retained-project")

    def test_first_start_refuses_retained_data_even_after_all_containers_are_removed(self):
        self.configure()
        data = self.root / "uptime-kuma/data"
        data.mkdir(parents=True)
        db = data / "kuma.db"
        db.write_bytes(b"existing")
        model = {"services": {"uptime-kuma": {"volumes": [
            {"type": "bind", "source": str(data), "target": "/app/data"}]}}}
        with patch.object(setup_module, "ROOT", self.root), patch.object(config, "ROOT", self.root), \
                patch.object(setup_module, "reject_root"), patch.object(setup_module, "command_lock"), \
                patch.object(setup_module, "platform_check"), patch.object(setup_module.shutil, "which", return_value=True), \
                patch.object(setup_module, "check_docker_versions"), patch("modules.selected", return_value=["health"]), \
                patch("modules.validate", return_value=model), patch.object(setup_module, "check_ownership"), \
                patch.object(setup_module.shutil, "disk_usage", return_value=SimpleNamespace(total=10**10, free=10**10)), \
                patch.object(setup_module, "docker", return_value=SimpleNamespace(stdout="")) as ps, \
                patch.object(setup_module, "prepare_bind_directories") as prepare, \
                patch.object(setup_module.releases, "stage") as stage, patch.object(setup_module, "run_compose") as up, \
                patch.object(setup_module.subprocess, "run") as run, patch("builtins.print") as output:
            self.assertEqual(setup_module.main(["start"]), 1)
            self.assertIn("retained or unverifiable storage for uptime-kuma", str(output.call_args))
            ps.assert_called_once()
            for action in (prepare, stage, up, run):
                action.assert_not_called()
        self.assertEqual(db.read_bytes(), b"existing")

    def test_first_start_distinguishes_fresh_configuration_from_lifecycle_records(self):
        self.configure()
        model = {"services": {"homer": {}}}
        with patch.object(setup_module, "ROOT", self.root):
            setup_module.require_fresh_storage(model, "fixture")
            for name in ("current-deployment.json", "last-update.json", "update-history",
                         "last-full-backup.json", "access-enrollment.json", "routes-owned.json"):
                marker = self.root / "local" / name
                marker.write_bytes(b"retained")
                with self.subTest(name=name), self.assertRaisesRegex(config.ConfigError, "records already exist"):
                    setup_module.require_fresh_storage(model, "fixture")
                self.assertEqual(marker.read_bytes(), b"retained")
                marker.unlink()
            marker.symlink_to("missing")
            with self.assertRaisesRegex(config.ConfigError, "records already exist"):
                setup_module.require_fresh_storage(model, "fixture")

    def test_first_start_checks_core_binds_and_allows_unchanged_seed_files(self):
        data = self.root / "tailscale/var-lib"
        assets = self.root / "homer/assets"
        model = {"services": {
            "tailscale": {"volumes": [
                {"type": "bind", "source": "/dev/net/tun", "target": "/dev/net/tun"},
                {"type": "bind", "source": str(data), "target": "/var/lib/tailscale"}]},
            "homer": {"volumes": [
                {"type": "bind", "source": str(self.root), "target": "/static", "read_only": True},
                {"type": "bind", "source": str(assets), "target": "/www/assets"}]}}}
        with patch.object(setup_module, "ROOT", self.root):
            setup_module.require_fresh_storage(model, "fixture")
            self.assertFalse(data.exists())
            data.mkdir(parents=True)
            assets.mkdir(parents=True)
            for original, target in setup_module.HOMER_SEEDS:
                (self.root / original).parent.mkdir(parents=True, exist_ok=True)
                (self.root / original).write_text(target)
                (assets / target).write_text(target)
            setup_module.require_fresh_storage(model, "fixture")
            (assets / "config.yml").write_text("custom")
            with self.assertRaisesRegex(config.ConfigError, "homer"):
                setup_module.require_fresh_storage(model, "fixture")
            (data / "tailscaled.state").write_text("retained")
            with self.assertRaisesRegex(config.ConfigError, "tailscale"):
                setup_module.require_fresh_storage(model, "fixture")

    def test_first_start_refuses_project_and_explicit_named_volumes_without_mounting_them(self):
        model = {"services": {"reader": {"volumes": [
            {"type": "volume", "source": "data", "target": "/state"}]}}}
        with patch.object(setup_module, "ROOT", self.root), patch("modules.docker") as docker:
            for key, volume in (({}, "fixture_data"), ({"name": "old-data"}, "old-data")):
                model["volumes"] = {"data": key}
                docker.return_value.stdout = volume + "-unrelated\n"
                setup_module.require_fresh_storage(model, "fixture")
                docker.return_value.stdout = volume + "\n"
                with self.assertRaisesRegex(config.ConfigError, "reader"):
                    setup_module.require_fresh_storage(model, "fixture")
                docker.assert_called_with("volume", "ls", "--filter", f"name={volume}", "--format", "{{.Name}}")
            self.assertEqual(docker.call_count, 4)

    def test_all_dry_runs_create_no_files_and_make_no_calls(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        before = set(self.root.rglob("*"))
        for tool in ("sudo", "apt-get", "dpkg", "ssh"):
            (self.fakebin / tool).symlink_to("docker")
        for command in ("configure", "validate", "start", "install-deps"):
            args = [command, "--dry-run"]
            if command == "configure":
                args += ["--project-name", "new-pi"]
            result = self.run_setup(*args)
            self.assertEqual(result.returncode, 0, result.stderr)
        for pi_args in (["guide", "--dry-run"],
                        ["install-deps", "--with-docker", "--dry-run"],
                        ["access", "enroll", "uptime-kuma", "--dry-run"],
                        ["access", "apply", "--dry-run"],
                        ["review", "--record", "accounts", "--dry-run"],
                        ["recreate", "reading", "--dry-run"]):
            result = subprocess.run([str(self.root / "pi"), *pi_args], cwd=self.temporary.name,
                                    capture_output=True, text=True, env=self.env)
            self.assertEqual(result.returncode, 0, result.stderr)
            if pi_args[0] == "install-deps":
                self.assertIn("Docker", result.stdout)
            elif pi_args[0] == "guide":
                self.assertIn("Tailscale", result.stdout)
        self.assertEqual(set(self.root.rglob("*")), before)
        self.assertFalse(self.calls.exists())

    def test_command_help_matches_the_public_interface_offline(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        before = set(self.root.rglob("*"))

        def cli(*args):
            return subprocess.run([str(self.root / "pi"), *args], cwd=self.temporary.name,
                                  capture_output=True, text=True, env=self.env, check=True)

        help_text = cli("--help").stdout
        for example in ("./pi guide --dry-run", "./pi modules --catalog", "./pi doctor --summary", "./pi access bookmarks"):
            self.assertIn(example, help_text)
        self.assertEqual(cli("help", "backup").stdout, cli("backup", "--help").stdout)
        commands = ("guide init modules plan enable disable stop-media access review recreate inventory status "
                    "doctor configure validate pull start install-deps backup restore update")
        for command in commands.split():
            with self.subTest(command=command):
                text = cli("help", command).stdout
                self.assertIn(f"pi {command} ", text.splitlines()[0])
                self.assertEqual("--project-name" in text, command == "configure")
                self.assertEqual("--with-docker" in text, command == "install-deps")
                if command in ("status", "doctor"):
                    self.assertEqual("--summary" in text, command == "doctor")
        self.assertFalse(self.calls.exists())
        self.assertEqual(set(self.root.rglob("*")), before)

    def test_docker_install_requires_explicit_option_on_dependency_stage(self):
        for command, option in (("start", "--with-docker"), ("install-deps", "--with")):
            with self.subTest(command=command):
                result = self.run_setup(command, option, "--dry-run")
                self.assertEqual(result.returncode, 2, result.stderr)
        self.assertFalse(self.calls.exists())
        self.assertFalse((self.root / "local").exists())

    def test_status_keeps_the_json_contract_before_setup(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        for args in (["status"], ["status", "--json"], ["doctor", "--json"]):
            report = subprocess.run([str(self.root / "pi"), *args], cwd=self.temporary.name,
                                    capture_output=True, text=True, env=self.env)
            self.assertEqual(report.returncode, 1, report.stderr)
            self.assertFalse(json.loads(report.stdout)["runtime_ready"])
        self.assertFalse(self.calls.exists())

    def test_module_scopes_are_validated_offline(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        before = set(self.root.rglob("*"))

        def cli(*args):
            return subprocess.run([str(self.root / "pi"), *args], cwd=self.temporary.name,
                                  capture_output=True, text=True, env=self.env)

        preview = cli("pull", "anime", "--dry-run")
        self.assertEqual(preview.returncode, 0, preview.stderr)
        for name in ("anime-bridge", "anime-gateway", "media-vpn", "torrserver", "media-gateway"):
            self.assertIn(name, preview.stdout)
        self.assertNotIn("pihole", preview.stdout)
        typo = cli("pull", "anme", "--dry-run")
        self.assertNotEqual(typo.returncode, 0)
        self.assertIn("modules --catalog", typo.stderr)
        for args, module, services in [
                (["anime"], "anime", None),
                (["--module=media"], "media", None),
                (["--services", "anime"], None, ["anime"]),
                (["homer", "--wait-seconds", "60", "tailscale"], None, ["homer", "tailscale"])]:
            result = cli("recreate", *args, "--dry-run")
            self.assertEqual(result.returncode, 0, result.stderr)
            preview = json.loads(result.stdout)
            self.assertEqual((preview["requested_module"], preview["requested_services"]), (module, services))
        for args in (["media", "anime"], ["media", "--module", "reading"], ["homer", "homer"], ["homer", "anime"],
                     ["--services", "anime", "--services", "homer"], ["--module=media", "--module=anime"]):
            result = cli("recreate", *args, "--dry-run")
            self.assertNotEqual(result.returncode, 0, args)
            self.assertRegex(result.stderr, "scope once|distinct service names|separate operations")
        help_text = cli("recreate", "media", "--help").stdout
        self.assertIn("pi recreate", help_text)
        self.assertNotIn("--revision", help_text)
        help_text = cli("backup", "anime", "--help")
        self.assertEqual(help_text.returncode, 0, help_text.stderr)
        self.assertIn("MODULE", help_text.stdout)
        self.assertIn("dependencies", help_text.stdout)
        mixed = cli("backup", "anime", "--services", "homer")
        self.assertNotEqual(mixed.returncode, 0)
        self.assertIn("--services", mixed.stderr)
        self.assertFalse(self.calls.exists())
        self.assertEqual(set(self.root.rglob("*")), before)

    def test_catalog_from_fresh_checkout_creates_nothing(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        before = set(self.root.rglob("*"))
        result = subprocess.run([str(self.root / "pi"), "modules", "--catalog"], cwd=self.temporary.name,
                                capture_output=True, text=True, env=self.env)
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        self.assertEqual({row["id"] for row in rows}, {p.parent.name for p in (self.root / "modules").glob("*/module.json")
                                                      if not p.parent.name.startswith("_")})
        for row in rows:
            self.assertNotIn("enabled", row)
            self.assertTrue((self.root / row["guide"]).is_file())
        self.assertFalse(self.calls.exists())
        self.assertEqual(set(self.root.rglob("*")), before)

    def test_install_deps_includes_dig_and_preflight_requires_it(self):
        with patch.object(setup_module, "platform_check"), patch.object(Path, "exists", return_value=True), \
                patch.object(setup_module.shutil, "which", side_effect=lambda name: None if name == "dig" else name), \
                patch.object(setup_module.subprocess, "run") as run, patch.object(setup_module, "docker"), \
                patch("builtins.print"):
            with self.assertRaisesRegex(config.ConfigError, "Missing dependency: dig"):
                setup_module.preflight()
            run.assert_not_called()
            setup_module.install_deps()
            self.assertIn("bind9-dnsutils", run.call_args.args[0])
            self.assertIn("restic", run.call_args.args[0])

    def test_first_start_reports_incomplete_enrollment_without_recreating(self):
        with patch.object(setup_module, "reject_root"), patch.object(setup_module, "command_lock"), \
                patch.object(setup_module, "preflight", return_value=({}, {})), \
                patch.object(setup_module, "prepare_bind_directories"), patch.object(setup_module, "run_compose") as compose, \
                patch.object(setup_module.subprocess, "run", return_value=subprocess.CompletedProcess([], 1)) as run, \
                patch("builtins.print") as output:
            self.assertEqual(setup_module.main(["start"]), 1)
        self.assertEqual(compose.call_count, 1)
        self.assertEqual(compose.call_args.args[0], "up")
        self.assertIn("--summary", run.call_args.args[0])
        for phrase in ("DNS", "Tailscale", "./pi doctor --summary"):
            self.assertIn(phrase, output.call_args.args[0])

    def test_project_identity_requires_explicit_name_and_refuses_change(self):
        result = self.run_setup("configure")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / ".env").exists())
        self.configure()
        previous = (self.root / ".env").read_bytes()
        result = self.run_setup("configure", "--project-name", "different-project")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((self.root / ".env").read_bytes(), previous)

    def test_root_rejected_before_writes(self):
        with patch.object(configure, "ROOT", self.root), patch.object(config, "ROOT", self.root), patch.object(os, "geteuid", return_value=0):
            with self.assertRaisesRegex(config.ConfigError, "not root"):
                configure.configure("new-pi")
        self.assertFalse((self.root / ".env").exists())
        self.assertFalse((self.root / ".context").exists())

    def test_concurrent_configure_fails_without_config_write(self):
        directory = self.root / ".context"
        directory.mkdir()
        with (directory / "setup.lock").open("w") as stream:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            result = self.run_setup("configure", "--project-name", "new-pi")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Another", result.stderr)
        self.assertFalse((self.root / ".env").exists())

    def test_docker_argv_project_and_environment_are_preserved(self):
        self.configure()
        hostile = {**self.env, "COMPOSE_FILE": "/tmp/unrelated.yaml", "COMPOSE_PROFILES": "all",
                   "COMPOSE_PROJECT_NAME": "wrong", "PIHOLE_PASSWORD": "shell-secret"}
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, hostile):
            with self.assertRaises(config.ConfigError):
                config.run_compose("ps")
        self.assertFalse(self.calls.exists())
        hostile.pop("COMPOSE_FILE")
        hostile.pop("COMPOSE_PROFILES")
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, hostile, clear=True), patch("modules.compose_files", return_value=[self.root / "docker-compose.yaml", self.root / "modules/health/compose.yaml"]):
            config.run_compose("ps", "--format", "table {{.Names}}\t{{.Status}}")
        call = json.loads(self.calls.read_text())
        expected = ["--host", self.env["DOCKER_HOST"], "compose", "--project-directory", str(self.root), "--env-file", str(self.root / ".env"),
                    "--project-name", "retained-project", "-f", str(self.root / "docker-compose.yaml"),
                    "-f", str(self.root / "modules/health/compose.yaml"),
                    "ps", "--format", "table {{.Names}}\t{{.Status}}"]
        self.assertEqual(call["args"], expected)
        self.assertEqual(call["env"], {})

    def test_remote_docker_targets_refused_for_commands_and_archive_streams(self):
        with patch.object(config, "ROOT", self.root), tempfile.TemporaryFile() as stream:
            for key, value in (("DOCKER_HOST", "ssh://dummy-private"), ("DOCKER_CONTEXT", "dummy-private")):
                with self.subTest(key=key), patch.dict(os.environ, {**self.env, key: value}, clear=True):
                    with self.assertRaises(config.ConfigError) as error:
                        config.docker("ps")
                    self.assertNotIn(value, str(error.exception))
                    with self.assertRaises(config.ConfigError):
                        config.docker_stream("cp", "fixture:/data", "-", stdout=stream, timeout=30)
            self.assertFalse(self.calls.exists())

    def test_saved_context_checked_before_contact_and_socket_pinned_for_copy(self):
        env = {**self.env, "TEST_OUTPUT": "tcp://dummy-private"}
        env.pop("DOCKER_HOST")
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, env, clear=True), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 0, "tcp://dummy-private")) as run:
            with self.assertRaisesRegex(config.ConfigError, "local Unix"):
                config.docker("ps")
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0][1:3], ["context", "inspect"])
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, self.env, clear=True), \
                tempfile.TemporaryFile() as archive:
            config.docker_stream("cp", "fixture:/a path/.", "-", stdout=archive, timeout=30)
            self.assertEqual(json.loads(self.calls.read_text())["args"],
                             ["--host", self.env["DOCKER_HOST"], "cp", "fixture:/a path/.", "-"])

    def test_saved_local_context_is_pinned_across_inspection_and_archive(self):
        env = {**self.env, "DOCKER_CONFIG": str(self.root / "client")}
        env.pop("DOCKER_HOST")
        endpoint = "unix:///tmp/fixture.sock"
        responses = [subprocess.CompletedProcess([], 0, data) for data in (endpoint + "\n", "container", None)]
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, env, clear=True), \
                patch.object(subprocess, "run", side_effect=responses) as run, tempfile.TemporaryFile() as archive:
            config.docker("inspect", "container")
            config.docker_stream("cp", "container:/data", "-", stdout=archive, timeout=30)
            inspect, query, copy = run.call_args_list
            self.assertEqual(inspect.args[0][1:3], ["context", "inspect"])
            self.assertEqual(inspect.kwargs["env"]["DOCKER_CONFIG"], env["DOCKER_CONFIG"])
            for call in (query, copy):
                self.assertEqual(call.args[0][:3], ["docker", "--host", endpoint])
            self.assertIs(copy.kwargs["stdout"], archive)

    def test_ambiguous_endpoint_and_nonprivate_archive_refused_before_contact(self):
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, self.env, clear=True), \
                tempfile.TemporaryFile() as archive, open(os.devnull, "wb") as device:
            with patch.dict(os.environ, {"DOCKER_CONTEXT": "default"}), self.assertRaises(config.ConfigError):
                config.docker("ps")
            os.fchmod(archive.fileno(), 0o640)
            for target in (archive, device, None):
                with self.assertRaises(config.ConfigError):
                    config.docker_stream("cp", "container:/data", "-", stdout=target, timeout=30)
            self.assertFalse(self.calls.exists())

    def test_backup_dispatch_preserves_pid_for_cancellation(self):
        shutil.copy2(REPO / "pi", self.root / "pi")
        (self.root / "scripts/backup.py").write_text("import os\nprint(os.getpid())\n")
        with subprocess.Popen([str(self.root / "pi"), "backup"], cwd=self.temporary.name,
                              stdout=subprocess.PIPE, text=True, env=self.env) as process:
            output, _ = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0)
            self.assertEqual(int(output), process.pid)
        self.assertFalse(self.calls.exists())

    def test_sudo_runner_keeps_arguments(self):
        self.configure()
        sudo = self.fakebin / "sudo"
        sudo.write_text('#!/bin/sh\n[ "$1" = "-n" ] || exit 9\nshift\nexec "$@"\n')
        sudo.chmod(0o755)
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, {**self.env, "PI_DOCKER_SUDO": "1"}, clear=True):
            config.docker("ps", "--format", "table {{.Names}}\t{{.Status}}")
        self.assertEqual(json.loads(self.calls.read_text())["args"][-1], "table {{.Names}}\t{{.Status}}")

    def test_docker_failure_and_timeout_suppress_output(self):
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, {**self.env, "TEST_EXIT": "1", "TEST_OUTPUT": "SYNTHETIC-SECRET"}, clear=True):
            with self.assertRaises(config.ConfigError) as result:
                config.docker("info")
        self.assertNotIn("SYNTHETIC-SECRET", str(result.exception))
        with patch.object(config, "ROOT", self.root), patch.dict(os.environ, self.env, clear=True), patch.object(config.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 1, output="SYNTHETIC-SECRET")):
            with self.assertRaisesRegex(config.ConfigError, "timed out"):
                config.docker("info", timeout=1)

    def test_interpolation_is_rejected_without_echo(self):
        (self.root / ".env").write_text("SPEEDTEST_APP_KEY=$VERY_SECRET_VALUE\n")
        result = self.run_setup("configure", "--project-name", "new-pi")
        self.assertNotEqual(result.returncode, 0)
        self.assertNotIn("VERY_SECRET_VALUE", result.stdout + result.stderr)
        self.assertIn("single quote", result.stderr)

    def test_missing_env_helpful_failure_without_docker(self):
        with patch.object(config, "ROOT", self.root):
            with self.assertRaisesRegex(config.ConfigError, "Missing .env"):
                config.run_compose("up", "-d")
        self.assertFalse(self.calls.exists())

    def test_symlink_env_rejected(self):
        destination = Path(self.temporary.name) / "other-private-file"
        destination.write_text("sensitive existing file\n")
        (self.root / ".env").symlink_to(destination)
        result = self.run_setup("configure", "--project-name", "new-pi")
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(destination.read_text(), "sensitive existing file\n")

    def test_bad_command_never_invokes_external_commands(self):
        result = self.run_setup("unknown")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(self.calls.exists())

    def test_missing_dependency_stops_before_docker_or_start(self):
        with patch.object(setup_module, "platform_check"), patch.object(setup_module.shutil, "which", return_value=None), patch.object(setup_module, "docker") as runner:
            with self.assertRaisesRegex(config.ConfigError, "Missing dependency"):
                setup_module.preflight()
        runner.assert_not_called()

    def test_non_1000_uid_homer_prepare_and_seed_assets(self):
        import service_config
        (self.root / "docs/household").mkdir(parents=True)
        (self.root / "docs/guide").mkdir(parents=True)
        (self.root / "docs/household/homer.example.yml").write_text("title: Seeded Home\n")
        (self.root / "docs/guide/household.pdf").write_bytes(b"%PDF-1.4\n")
        model = {"services": {"homer": {"volumes": [{"type": "bind", "source": str(self.root / "homer/assets"), "target": "/www/assets"}]}}}
        env = {"PUID": str(os.getuid()), "PGID": str(os.getgid())}
        with patch.object(service_config, "ROOT", self.root):
            service_config.prepare_bind_directories(model, env)
            self.assertEqual((self.root / "homer/assets/config.yml").read_text(), "title: Seeded Home\n")
            self.assertTrue((self.root / "homer/assets/home-help.pdf").is_file())
            (self.root / "homer/assets/config.yml").write_text("title: Custom Home\n")
            service_config.prepare_bind_directories(model, env)
            self.assertEqual((self.root / "homer/assets/config.yml").read_text(), "title: Custom Home\n")
            with self.assertRaisesRegex(config.ConfigError, "homer config owner"):
                service_config.check_ownership({"PUID": str(os.getuid() + 1), "PGID": str(os.getgid())}, ["homer"])

    def test_escaped_trailing_backslash_in_dotenv_parses_cleanly(self):
        env_path = self.root / ".env"
        env_path.write_text('EXAMPLE="trailing\\\\"\n')
        env_path.chmod(0o600)
        self.assertEqual(config.load_env(env_path)["EXAMPLE"], "trailing\\")


if __name__ == "__main__":
    unittest.main()
