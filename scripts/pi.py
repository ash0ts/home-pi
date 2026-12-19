#!/usr/bin/env python3
"""Thin user command dispatcher; service definitions stay in Compose fragments."""
import argparse
import json
import os
import sys

sys.dont_write_bytecode = True
from lib.config import ConfigError, ROOT, reject_root, command_lock


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) == 2 and args[0] == "help":
        args = [args[1], "--help"]
    if not args or args[0] in ("-h", "--help", "help"):
        print("""Home Pi    ./pi COMMAND [options]    ./pi help COMMAND

Phone setup    ./pi guide --from-phone --dry-run   Preview without publishing admin pages
Mac and phone  ./pi guide --dry-run      Preview the Mac and phone installation
Before setup   ./pi modules --catalog    Browse apps and their guides
Running Pi     ./pi doctor --summary     Find the next action
After sign-in  ./pi access bookmarks     Find private links and Kodi settings

First install  install-deps  init  configure  validate  pull  start
Apps           modules  plan  enable  disable  stop-media  prepare-chat
Checks         doctor  status  review  inventory  access
Maintenance    backup  restore  recreate  update

For Library use the module ID anime. See docs/phone-setup.md for phone setup
and optional apps, docs/personal-setup.md for a Mac and projector, or
docs/setup.md for an existing installation.""")
        return 0
    command, rest = args[0], args[1:]
    try:
        if command in ("modules", "plan", "enable", "disable"):
            import modules
            return modules.main(args)
        if command == "guide":
            import guide
            return guide.main(rest)
        if command == "prepare-chat":
            parser = argparse.ArgumentParser(prog="pi prepare-chat", allow_abbrev=False)
            action = parser.add_mutually_exclusive_group(required=True)
            action.add_argument("--dry-run", action="store_true")
            action.add_argument("--download", action="store_true", help="Verify or fetch the reviewed Chat model only.")
            if parser.parse_args(rest).dry_run:
                print("Would verify or download Qwen2.5 0.5B from Hugging Face. No services or routes changed.")
                return 0
            from lib import chat_model
            from setup import platform_check
            from update import clean_commit
            reject_root()
            platform_check()
            if not clean_commit():
                raise ConfigError("Use a clean reviewed checkout for the model download.")
            with command_lock():
                chat_model.prepare(ROOT)
            print("Verified the local Chat model. No services or routes changed.")
            return 0
        if command == "stop-media":
            import stop_media
            return stop_media.main(rest)
        if command == "access":
            import access
            return access.main(rest)
        if command == "review":
            import doctor
            return doctor.review_main(rest)
        if command == "inventory":
            import inventory
            return inventory.main(rest)
        if command == "recreate":
            import update
            return update.main(["--recreate-only", *(rest or ["--help"])])
        if command == "init":
            parser = argparse.ArgumentParser(prog="pi init")
            choice = parser.add_mutually_exclusive_group(required=True)
            choice.add_argument("--preset", choices=("standard", "core"))
            choice.add_argument("--existing", action="store_true")
            parser.add_argument("--dry-run", action="store_true")
            options = parser.parse_args(rest)
            reject_root()
            from lib.selection import initialize
            if options.dry_run:
                if options.existing:
                    print("Dry run: would inventory the installed project and import its module selection. No Docker calls or writes.")
                    return 0
                result = initialize(preset=options.preset, dry_run=True)
            else:
                with command_lock():
                    result = initialize(preset=options.preset, existing=options.existing)
            print(json.dumps({"modules": result, "dry_run": options.dry_run}))
            return 0
        if command in ("configure", "validate", "start", "install-deps"):
            from setup import main as setup_main
            return setup_main(rest, command=command)
        if command == "pull":
            import modules
            parser = argparse.ArgumentParser(prog="pi pull")
            parser.add_argument("module", nargs="?", help="Fetch this module and its dependencies. Defaults to all selected services.")
            parser.add_argument("--dry-run", action="store_true")
            options = parser.parse_args(rest)
            scope = list(modules.metadata_for_services([options.module])) if options.module is not None else None
            if options.dry_run:
                target = ", ".join(scope) if scope else "all selected services"
                print(f"Dry run: would fetch images for {target}. No Docker calls or writes.")
                return 0
            from lib.config import run_compose
            selection = modules.selected()
            if options.module:
                selection = modules.resolve(list(dict.fromkeys([*selection, options.module])))
            model = modules.validate(selection)
            services = scope if scope is not None else sorted(model["services"])
            run_compose("pull", *services, files=modules.compose_files(selection), timeout=1800)
            print("Selected images fetched. No containers were recreated.")
            return 0
        if command in ("doctor", "status"):
            import doctor
            os.chdir(ROOT)
            return doctor.main(rest, status=command == "status")
        if command in ("backup", "restore", "update"):
            target = command + ".sh"
        else:
            raise ConfigError("Unknown pi command. Run ./pi --help.")
        path = ROOT / "scripts" / target
        if not path.is_file():
            raise ConfigError("This maintenance command is not available in this checkout yet.")
        # Keep the caller's PID so cancellation reaches the backup writer's
        # recovery handler, including when a scheduler stops an update.
        os.chdir(ROOT)
        os.execv(path, [str(path), *rest])
    except (ConfigError, OSError) as exc:
        print(str(exc) if isinstance(exc, ConfigError) else "Command could not run; check local dependencies.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
