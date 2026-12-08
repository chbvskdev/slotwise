import argparse
import datetime
import importlib.util
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parent
PLAYWRIGHT_VERSION = "1.65.0"


def run(name, command, report, env, timeout=600):
    print(f"\n[ {name} ]", flush=True)
    log = report / (name + ".log")
    started = time.monotonic()
    try:
        with log.open("w", encoding="utf-8") as output:
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=env,
                stdout=output,
                stderr=subprocess.STDOUT,
                timeout=timeout,
            )
        code = result.returncode
    except (OSError, subprocess.TimeoutExpired) as exc:
        with log.open("a", encoding="utf-8") as output:
            output.write(f"\n{exc}\n")
        code = 1
    print(
        f"{name}: {'PASS' if code == 0 else 'FAIL'} ({time.monotonic() - started:.1f}s). {log.name}",
        flush=True,
    )
    return code == 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--no-install",
        action="store_true",
        help="Use current Python and existing browser; no downloads",
    )
    parser.add_argument("--no-open", action="store_true")
    args = parser.parse_args()
    if sys.version_info < (3, 10):
        raise SystemExit("Python 3.10+ required.")
    report = ROOT / "reports" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    report.mkdir(parents=True)
    shots = report / "screenshots"
    shots.mkdir()
    env = os.environ.copy()
    for key in tuple(env):
        if key.startswith("SLOTWISE_") or key.startswith("TELEGRAM_"):
            env.pop(key)
    env.update(PYTHONUNBUFFERED="1", SLOTWISE_SCREENSHOTS=str(shots))
    executable = sys.executable
    if not args.no_install:
        venv = ROOT / ".qa-venv"
        executable = str(venv / "bin" / "python")
    results = {}
    results["Server tests"] = (
        "PASS"
        if run(
            "server-tests",
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-v"],
            report,
            env,
            180,
        )
        else "FAIL"
    )
    ready = True
    if not args.no_install:
        venv = ROOT / ".qa-venv"
        if not Path(executable).is_file():
            ready = run(
                "create-venv", [sys.executable, "-m", "venv", str(venv)], report, env
            )
        if (
            ready
            and subprocess.run(
                [
                    executable,
                    "-c",
                    f"from importlib.metadata import version; assert version('playwright') == '{PLAYWRIGHT_VERSION}'",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            ).returncode
            != 0
        ):
            ready = run(
                "install-playwright",
                [
                    executable,
                    "-m",
                    "pip",
                    "install",
                    "--disable-pip-version-check",
                    "-r",
                    str(ROOT / "requirements-qa.txt"),
                ],
                report,
                env,
            )
        if ready and not env.get("CHROMIUM_PATH"):
            ready = run(
                "install-chromium",
                [executable, "-m", "playwright", "install", "chromium"],
                report,
                env,
                900,
            )
    else:
        if importlib.util.find_spec("playwright") is None:
            ready = False
        else:
            try:
                installed = importlib.metadata.version("playwright")
                if installed != PLAYWRIGHT_VERSION:
                    print(
                        f"--no-install requires Playwright {PLAYWRIGHT_VERSION}; found {installed}.",
                        flush=True,
                    )
                    ready = False
            except importlib.metadata.PackageNotFoundError:
                ready = False
    if ready and env.get("CHROMIUM_PATH") and not Path(env["CHROMIUM_PATH"]).is_file():
        print(
            f"CHROMIUM_PATH does not point to a browser executable: {env['CHROMIUM_PATH']}",
            flush=True,
        )
        ready = False
    if ready and not env.get("CHROMIUM_PATH"):
        probe = subprocess.run(
            [
                executable,
                "-c",
                "from playwright.sync_api import sync_playwright; "
                "p=sync_playwright().start(); "
                "print(p.chromium.executable_path); p.stop()",
            ],
            cwd=ROOT,
            env=env,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if (
            probe.returncode
            or not Path(probe.stdout.strip().splitlines()[-1]).is_file()
        ):
            print(
                "Playwright Chromium is not installed or could not be found. See install-chromium.log.",
                flush=True,
            )
            ready = False
    results["Browser setup"] = "PASS" if ready else "BLOCKED"
    results["Browser tests"] = "BLOCKED"
    if ready:
        with tempfile.TemporaryDirectory(prefix="slotwise-qa-") as tmp:
            env["SLOTWISE_DB"] = str(Path(tmp) / "qa.sqlite3")
            env["SLOTWISE_PASSWORD"] = "slotwise-demo-2026"
            with (report / "server.log").open("w", encoding="utf-8") as log:
                server = subprocess.Popen(
                    [sys.executable, "qa_server.py"],
                    cwd=ROOT,
                    env=env,
                    stdout=log,
                    stderr=subprocess.STDOUT,
                )
                try:
                    portfile = Path(tmp) / "port"
                    deadline = time.monotonic() + 20
                    while time.monotonic() < deadline and server.poll() is None:
                        if portfile.exists():
                            port = portfile.read_text().strip()
                            if port.isdigit():
                                url = f"http://127.0.0.1:{port}"
                                try:
                                    with urllib.request.urlopen(
                                        url + "/api/public/services", timeout=1
                                    ) as response:
                                        if response.status == 200:
                                            env["SLOTWISE_TEST_URL"] = url
                                            break
                                except OSError:
                                    pass
                        time.sleep(0.2)
                    if "SLOTWISE_TEST_URL" in env:
                        results["Browser tests"] = (
                            "PASS"
                            if run(
                                "browser-tests",
                                [executable, "tests/browser_check.py"],
                                report,
                                env,
                                240,
                            )
                            else "FAIL"
                        )
                        if results[
                            "Browser tests"
                        ] == "FAIL" and "ERR_BLOCKED_BY_ADMINISTRATOR" in (
                            report / "browser-tests.log"
                        ).read_text(encoding="utf-8", errors="replace"):
                            results["Browser tests"] = (
                                "BLOCKED (browser administrator policy)"
                            )
                    else:
                        print(
                            "Demo server failed to start. See server.log.", flush=True
                        )
                finally:
                    if server.poll() is None:
                        server.terminate()
                        try:
                            server.wait(timeout=5)
                        except subprocess.TimeoutExpired:
                            server.kill()
                            server.wait()
    results["Live Telegram"] = "NOT RUN (requires a real token and deployment)"
    images = sorted(p.name for p in shots.glob("*.png"))
    summary = {
        "checks": results,
        "screenshots": images,
        "all_automated_checks_passed": all(
            results[k] == "PASS"
            for k in ("Server tests", "Browser setup", "Browser tests")
        ),
    }
    (report / "summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    lines = [
        "SLOTWISE QA REPORT",
        "",
        *(f"{k}: {v}" for k, v in results.items()),
        "",
        f"Screenshots: {len(images)}",
        *images,
        "",
        "If browser setup fails, read the installation logs. Ubuntu may require python3-venv "
        "or Chromium system libraries. See START_RU.txt.",
        "The demo database was isolated from your real data. Live Telegram and production readiness are not certified.",
    ]
    (report / "RESULT.txt").write_text("\n".join(lines) + "\n", encoding="utf-8")
    archive = ROOT / "reports" / (report.name + ".zip")
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as z:
        for path in sorted(report.rglob("*")):
            if path.is_file():
                z.write(path, path.relative_to(report))
    print("\n" + "\n".join(lines) + f"\n\nReport: {archive}", flush=True)
    if (
        not args.no_open
        and shutil.which("xdg-open")
        and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    ):
        subprocess.Popen(
            ["xdg-open", str(report)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    return 0 if summary["all_automated_checks_passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
