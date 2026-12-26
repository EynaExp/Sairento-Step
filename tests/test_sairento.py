"""Unit and integration tests for Sairento-Step (stdlib unittest only)."""

from __future__ import annotations

import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sairento import __version__  # noqa: E402
from sairento.core import (  # noqa: E402
    Context,
    preview_script,
    resolve_params,
    run_action,
    verify_technique,
    write_scripts,
)
from sairento.core.history import read_history  # noqa: E402
from sairento.core.registry import get_technique, get_techniques  # noqa: E402

EXPECTED_IDS = {
    "linux-cron-system",
    "linux-cron-user",
    "linux-ld-preload",
    "linux-pam",
    "linux-profile-d",
    "linux-shell-rc",
    "linux-systemd-system",
    "linux-systemd-user",
    "linux-xdg-autostart",
    "win-accessibility",
    "win-appinit",
    "win-com-hijack",
    "win-env-var",
    "win-ifeo",
    "win-netsh",
    "win-office-addin",
    "win-onedrive-dll",
    "win-powershell-profile",
    "win-protocol-handler",
    "win-run-hkcu",
    "win-run-hklm",
    "win-schtask",
    "win-screensaver",
    "win-service",
    "win-silentprocessexit",
    "win-startup-folder",
    "win-update-injector",
    "win-url-file",
    "win-werfault",
    "win-winlogon",
    "win-wmi",
}


def make_ctx(tmp: str, bindir: str = "") -> Context:
    env = dict(os.environ)
    env["HOME"] = tmp
    env["SAIRENTO_STATE_DIR"] = os.path.join(tmp, "state")
    if bindir:
        env["PATH"] = bindir + os.pathsep + env.get("PATH", "")
    base = Context.detect()
    return replace(base, platform="linux", home=tmp, env=env, state_dir=os.path.join(tmp, "state"))


def write_shim(bindir: str, name: str, script: str) -> None:
    path = os.path.join(bindir, name)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(script)
    os.chmod(path, 0o755)


# Extra parameters required by techniques whose identity params have no usable default.
EXTRA_PARAMS = {
    "win-onedrive-dll": {"dir": "C:\\OneDrive\\26.007.0112.0002"},
    "win-com-hijack": {"clsid": "{B7C4A9F2-3D61-4E88-9A2C-5F1D0B7E4A63}"},
    # payload is a path (not a command) for these two
    "linux-ld-preload": {"payload": "/tmp/sairento.so"},
    "linux-pam": {"payload": "/tmp/sairento-pam.sh"},
}


def resolve_with_extras(tech, raw):
    merged = dict(raw)
    merged.update(EXTRA_PARAMS.get(tech.id, {}))
    return resolve_params(tech, merged)


class RegistryTests(unittest.TestCase):
    def test_registry_ids(self):
        techs = get_techniques()
        ids = [t.id for t in techs]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), EXPECTED_IDS)
        self.assertEqual(len([t for t in techs if t.platform == "linux"]), 9)
        self.assertEqual(len([t for t in techs if t.platform == "windows"]), 22)

    def test_every_technique_has_metadata(self):
        for tech in get_techniques():
            self.assertTrue(tech.name)
            self.assertTrue(tech.summary)
            self.assertIn(tech.platform, ("linux", "windows"))
            self.assertIn(tech.privilege, ("user", "root", "admin"))
            self.assertIn(tech.difficulty, (1, 2, 3, 4))
            self.assertIn(tech.difficulty_label, ("easy", "medium", "hard", "expert"))
            keys = [p.key for p in tech.params]
            self.assertIn("name", keys)
            self.assertIn("payload", keys)
            self.assertEqual(len(keys), len(set(keys)))

    def test_validation(self):
        tech = get_technique("linux-shell-rc")
        params, raw_errors = resolve_params(tech, {"name": "bad name!", "payload": "x"})
        self.assertEqual(raw_errors, [])
        errors = tech.validate(params, "install")
        self.assertTrue(any("name" in e for e in errors))

        _, raw_errors = resolve_params(tech, {"unknown": "1"})
        self.assertTrue(any("unknown parameter" in e for e in raw_errors))

        params, _ = resolve_params(tech, {"payload": ""})
        errors = tech.validate(params, "install")
        self.assertTrue(any("payload" in e for e in errors))
        # payload is not needed to remove/verify
        self.assertEqual(tech.validate(params, "remove"), [])

        cron = get_technique("linux-cron-user")
        params, _ = resolve_params(cron, {"payload": "x", "schedule": "not a cron"})
        self.assertTrue(any("schedule" in e for e in cron.validate(params, "install")))

        syscron = get_technique("linux-cron-system")
        params, _ = resolve_params(syscron, {"payload": "x", "user": "Bad User"})
        self.assertTrue(any("user" in e for e in syscron.validate(params, "install")))


class ScriptGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_preview_every_technique_and_action(self):
        for tech in get_techniques():
            params, _ = resolve_with_extras(tech, {"payload": "echo test-payload"})
            for action in ("install", "remove"):
                script = preview_script(tech, action, params)
                if tech.platform == "linux":
                    self.assertTrue(script.startswith("#!/usr/bin/env bash"))
                    self.assertIn("set -euo pipefail", script)
                    if action == "install" and tech.id not in ("linux-ld-preload", "linux-pam"):
                        self.assertIn("echo test-payload", script)
                    if tech.privilege == "root":
                        self.assertIn("EUID", script)
                else:
                    self.assertTrue(script.startswith("@echo off\r\n"))
                    self.assertIn("\r\n", script)
                    if tech.privilege == "admin":
                        self.assertIn("net session", script)
                    if tech.id == "win-update-injector":
                        self.assertIn("MusUpdateHandlers", script)
                        if action == "install":
                            self.assertIn("MusUpdateHandlers_real.dll", script)
                            self.assertIn("takeown /f", script)
                        else:
                            self.assertIn("MusUpdateHandlers_real.dll", script)
                self.assertNotIn("@@HOME@@", script)

    def test_write_scripts_both(self):
        for tech in get_techniques():
            if tech.id == "win-update-injector":
                continue  # has dedicated artifact tests (needs mingw-w64)
            out_dir = os.path.join(self.tmp.name, tech.id)
            params, _ = resolve_with_extras(tech, {"payload": "echo test-payload"})
            written, errors, artifacts = write_scripts(tech, params, "both", out_dir)
            self.assertEqual(errors, [], tech.id)
            self.assertEqual(artifacts, [], tech.id)
            self.assertEqual([a for a, _ in written], ["install", "remove"])
            ext = "bat" if tech.platform == "windows" else "sh"
            for action, path in written:
                self.assertTrue(path.endswith(f"_{action}.{ext}"), path)
                data = Path(path).read_bytes()
                self.assertTrue(data)
                if tech.platform == "windows":
                    self.assertIn(b"\r\n", data)
                else:
                    self.assertTrue(data.startswith(b"#!/usr/bin/env bash\n"))

    def test_generate_requires_payload_for_install_only(self):
        tech = get_technique("linux-shell-rc")
        params, _ = resolve_params(tech, {"payload": ""})
        written, errors, artifacts = write_scripts(tech, params, "both", os.path.join(self.tmp.name, "x"))
        self.assertEqual(len(written), 1)
        self.assertEqual(written[0][0], "remove")
        self.assertTrue(any("payload" in e for e in errors))


class NewAdvancedTechniqueTests(unittest.TestCase):
    """Static validation and script-generation tests for the v3.2 additions."""

    def _preview(self, tech_id, action, raw=None):
        tech = get_technique(tech_id)
        params, errors = resolve_params(tech, raw or {})
        self.assertEqual(errors, [])
        return tech, params, preview_script(tech, action, params)

    def test_ld_preload(self):
        tech, params, script = self._preview(
            "linux-ld-preload", "install", {"payload": "/tmp/evil.so"}
        )
        self.assertIn("/etc/ld.so.preload", script)
        self.assertIn("/tmp/evil.so", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn("grep -vxF", remove)
        bad, _ = resolve_params(tech, {"payload": "relative.so"})
        self.assertTrue(any("payload" in e for e in tech.validate(bad, "install")))

    def test_pam_exec(self):
        tech, params, script = self._preview(
            "linux-pam", "install", {"payload": "/tmp/pam.sh"}
        )
        self.assertIn("pam_exec.so", script)
        self.assertIn("auth optional", script)
        self.assertIn("# >>> sairento:sairento >>>", script)
        self.assertIn("/etc/pam.d/common-auth", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn("# <<< sairento:sairento <<<", remove)
        bad, _ = resolve_params(tech, {"payload": "/tmp/with space.sh"})
        self.assertTrue(any("payload" in e for e in tech.validate(bad, "install")))

    def test_silent_process_exit(self):
        tech, params, script = self._preview(
            "win-silentprocessexit", "install",
            {"target": "notepad.exe", "payload": r"C:\Tools\payload.exe"},
        )
        self.assertIn("Image File Execution Options", script)
        self.assertIn("SilentProcessExit", script)
        self.assertIn("MonitorProcess", script)
        self.assertIn("ReportingMode", script)
        self.assertIn(r"notepad.exe\SilentProcessExit", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn("reg delete", remove)
        bad, _ = resolve_params(tech, {"target": "notepad"})
        self.assertTrue(any("target" in e for e in tech.validate(bad, "install")))

    def test_powershell_profile(self):
        tech, params, script = self._preview(
            "win-powershell-profile", "install",
            {"payload": r"cmd /c echo pwned >> C:\Tools\proof.txt"},
        )
        self.assertIn("Microsoft.PowerShell_profile.ps1", script)
        self.assertIn("# sairento:sairento", script)
        self.assertIn("findstr", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn("findstr /v", remove)
        bad, _ = resolve_params(tech, {"payload": 'echo "x"'})
        self.assertTrue(any("payload" in e for e in tech.validate(bad, "install")))

    def test_office_addin(self):
        tech, params, script = self._preview(
            "win-office-addin", "install", {"payload": r"C:\Tools\evil.dll"}
        )
        self.assertIn(r"%APPDATA%\Microsoft\Word\STARTUP", script)
        self.assertIn("sairento.wll", script)
        self.assertIn("copy /y", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn("del /f /q", remove)
        self.assertIn("sairento.wll", remove)


class LegacyWindowsTechniqueTests(unittest.TestCase):
    """Static validation and script-generation tests for the ported v2.0 batch techniques."""

    def _preview(self, tech_id, action, raw=None):
        tech = get_technique(tech_id)
        params, errors = resolve_params(tech, raw or {})
        self.assertEqual(errors, [])
        return tech, params, preview_script(tech, action, params)

    def test_env_var(self):
        tech, params, script = self._preview(
            "win-env-var", "install", {"name": "env", "payload": r"C:\Tools\payload.exe"}
        )
        self.assertIn(r'HKCU\Environment', script)
        self.assertIn('/v "UserInitMprLogonScript"', script)
        self.assertIn(r'/d "C:\Tools\payload.exe"', script)
        self.assertIn('/v "UserInitMprLogonScript"', preview_script(tech, "remove", params))
        self.assertTrue(tech.validate(params, "remove") == [])

        bad, _ = resolve_params(tech, {"var_name": "bad name"})
        self.assertTrue(any("var_name" in e for e in tech.validate(bad, "install")))

    def test_screensaver(self):
        tech, params, script = self._preview(
            "win-screensaver", "install",
            {"payload": r"C:\Tools\payload.scr", "timeout": "30"},
        )
        for value in ("ScreenSaveActive", "ScreenSaveIsSecure", "SCRNSAVE.EXE", "ScreenSaveTimeOut"):
            self.assertIn(value, script)
        self.assertIn(r'/d "C:\Tools\payload.scr"', script)
        self.assertIn('/d "30"', script)
        remove = preview_script(tech, "remove", params)
        for value in ("ScreenSaveActive", "ScreenSaveIsSecure", "SCRNSAVE.EXE", "ScreenSaveTimeOut"):
            self.assertIn(f'reg delete "HKCU\\Control Panel\\Desktop" /v "{value}"', remove)

        bad, _ = resolve_params(tech, {"timeout": "0"})
        self.assertTrue(any("timeout" in e for e in tech.validate(bad, "install")))
        bad2, _ = resolve_params(tech, {"timeout": "abc"})
        self.assertTrue(any("timeout" in e for e in tech.validate(bad2, "install")))

    def test_url_file(self):
        tech, params, script = self._preview(
            "win-url-file", "install",
            {"name": "url", "payload": r"C:\Tools\payload.exe", "save_path": r"%TEMP%\test.url"},
        )
        self.assertIn("EncodedCommand", script)
        steps = tech.install_steps(None, params)
        self.assertEqual(steps[0].path, r"%TEMP%\test.url")
        self.assertIn("[InternetShortcut]\r\n", steps[0].content)
        self.assertIn("URL=C:/Tools/payload.exe\r\n", steps[0].content)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'if exist "%TEMP%\test.url" del /f /q "%TEMP%\test.url"', remove)
        self.assertTrue(tech.validate(params, "remove") == [])

        bad, _ = resolve_params(tech, {"payload": "x\ny"})
        self.assertTrue(any("payload" in e for e in tech.validate(bad, "install")))
        bad2, _ = resolve_params(tech, {"save_path": 'bad"path'})
        self.assertTrue(any("save_path" in e for e in tech.validate(bad2, "install")))

    def test_werfault(self):
        tech, params, script = self._preview(
            "win-werfault", "install", {"payload": r"C:\Tools\payload.exe"}
        )
        self.assertIn("net session", script)
        self.assertIn(r"Windows Error Reporting\Hangs", script)
        self.assertIn('"ReflectDebugger"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn('reg delete "HKLM\\SOFTWARE\\Microsoft\\Windows\\Windows Error Reporting\\Hangs" /v "ReflectDebugger"', remove)
        verify = tech.verify_steps(None, params)[0].command
        self.assertIn("reg query", verify)

    def test_protocol_handler(self):
        tech, params, script = self._preview(
            "win-protocol-handler", "install",
            {"name": "proto", "protocol": "sairento", "payload": r"C:\Tools\payload.exe",
             "save_path": r"%TEMP%\proto.url"},
        )
        self.assertIn(r"HKCU\Software\Classes\sairento", script)
        self.assertIn('"URL Protocol"', script)
        self.assertIn(r'\"C:\Tools\payload.exe\" \"%%1\"', script)
        self.assertNotIn(r'\"%1\"', script)
        self.assertIn("EncodedCommand", script)
        steps = tech.install_steps(None, params)
        self.assertEqual(steps[-1].path, r"%TEMP%\proto.url")
        self.assertIn("URL=sairento://", steps[-1].content)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'reg delete "HKCU\Software\Classes\sairento" /f', remove)
        self.assertIn(r'del /f /q "%TEMP%\proto.url"', remove)

        bad, _ = resolve_params(tech, {"protocol": "bad proto!"})
        self.assertTrue(any("protocol" in e for e in tech.validate(bad, "install")))

    def test_wmi(self):
        tech, params, script = self._preview(
            "win-wmi", "install",
            {"name": "wmiobj", "payload": r"C:\Tools\payload.exe", "interval": "7"},
        )
        self.assertIn("net session", script)
        self.assertIn(r"wmic /namespace:\\root\subscription PATH __EventFilter CREATE", script)
        self.assertIn("WITHIN 420", script)
        self.assertIn("CommandLineEventConsumer CREATE", script)
        self.assertIn("__FilterToConsumerBinding CREATE", script)
        remove = preview_script(tech, "remove", params)
        self.assertEqual(remove.count("DELETE"), 3)
        self.assertIn("wmiobj", remove)
        verify = tech.verify_steps(None, params)[0].command
        self.assertIn("findstr", verify)

        for bad_val in ("0", "-1", "abc"):
            bad, _ = resolve_params(tech, {"interval": bad_val})
            self.assertTrue(any("interval" in e for e in tech.validate(bad, "install")), bad_val)

    def test_ifeo(self):
        tech, params, script = self._preview(
            "win-ifeo", "install",
            {"target": "utilman.exe", "payload": r"C:\Tools\payload.exe"},
        )
        self.assertIn(r"Image File Execution Options\utilman.exe", script)
        self.assertIn('/v "Debugger"', script)
        self.assertIn(r'\"C:\Tools\payload.exe\"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'reg delete "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Image File Execution Options\utilman.exe" /v "Debugger"', remove)

        bad, _ = resolve_params(tech, {"target": "bad target"})
        self.assertTrue(any("target" in e for e in tech.validate(bad, "install")))

    def test_appinit(self):
        tech, params, script = self._preview(
            "win-appinit", "install", {"payload": r"C:\Tools\payload.dll"}
        )
        self.assertIn('/v "LoadAppInit_DLLs" /t REG_DWORD /d 1', script)
        self.assertIn(r'/v "AppInit_DLLs" /t REG_SZ /d "C:\Tools\payload.dll"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn('/v "LoadAppInit_DLLs" /t REG_DWORD /d 0', remove)
        self.assertIn('/v "AppInit_DLLs" /f', remove)
        self.assertEqual(len(tech.verify_steps(None, params)), 2)

    def test_service(self):
        tech, params, script = self._preview(
            "win-service", "install",
            {"name": "SvcName", "display_name": "Windows Update Helper",
             "payload": r"C:\Tools\payload.exe"},
        )
        self.assertIn('sc create "SvcName"', script)
        self.assertIn(r'binPath= "\"C:\Tools\payload.exe\""', script)
        self.assertIn('start= auto', script)
        self.assertIn('DisplayName= "Windows Update Helper"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn('sc stop "SvcName"', remove)
        self.assertIn('sc delete "SvcName"', remove)
        self.assertIn('sc qc "SvcName"', tech.verify_steps(None, params)[0].command)

        bad, _ = resolve_params(tech, {"display_name": 'bad"name'})
        self.assertTrue(any("display_name" in e for e in tech.validate(bad, "install")))

    def test_winlogon(self):
        tech, params, script = self._preview(
            "win-winlogon", "install",
            {"name": "logonkey", "payload": r"C:\Tools\payload.dll"},
        )
        self.assertIn(r"Winlogon\Notify\logonkey", script)
        for value in ("DLLName", "Logon", "Logoff", "Shell"):
            self.assertIn(f'/v "{value}"', script)
        self.assertIn("WinlogonLogonEvent", script)
        self.assertIn("WinlogonLogoffEvent", script)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'reg delete "HKLM\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon\Notify\logonkey" /f', remove)

    def test_netsh(self):
        tech, params, script = self._preview(
            "win-netsh", "install", {"payload": r"C:\Tools\payload.dll"}
        )
        self.assertIn('netsh add helper "C:\\Tools\\payload.dll"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn('netsh delete helper "C:\\Tools\\payload.dll"', remove)
        verify = tech.verify_steps(None, params)[0].command
        self.assertIn("netsh show helper", verify)
        self.assertIn("findstr", verify)

    def test_accessibility(self):
        tech, params, script = self._preview(
            "win-accessibility", "install",
            {"target": "sethc.exe", "payload": r"C:\Tools\payload.exe"},
        )
        self.assertIn(r"%SystemRoot%\System32\sethc.exe", script)
        self.assertIn(r'sethc.exe.bak', script)
        self.assertIn("takeown /f", script)
        self.assertIn("icacls", script)
        self.assertIn(r'copy /y "C:\Tools\payload.exe"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'copy /y "%SystemRoot%\System32\sethc.exe.bak" "%SystemRoot%\System32\sethc.exe"', remove)
        self.assertIn("del /f /q", remove)
        self.assertEqual(len(tech.verify_steps(None, params)), 1)

        bad, _ = resolve_params(tech, {"target": "notepad.exe"})
        self.assertTrue(any("target" in e for e in tech.validate(bad, "install")))
        # All legacy targets validate.
        for target in ("sethc.exe", "utilman.exe", "osk.exe", "narrator.exe", "magnify.exe", "displayswitch.exe"):
            good, _ = resolve_params(tech, {"target": target})
            self.assertEqual(tech.validate(good, "install"), [], target)

    def test_schtask_run_as_system_option(self):
        tech = get_technique("win-schtask")
        params, _ = resolve_params(
            tech, {"name": "sys", "payload": r"C:\Tools\payload.exe", "run_as_system": "yes"}
        )
        script = preview_script(tech, "install", params)
        self.assertIn("/RU SYSTEM /RL HIGHEST", script)
        self.assertIn(r'\"C:\Tools\payload.exe\"', script)
        self.assertNotIn("EncodedCommand", script)
        normal, _ = resolve_params(tech, {"name": "usr", "payload": "cmd /c echo hi"})
        normal_script = preview_script(tech, "install", normal)
        self.assertIn("EncodedCommand", normal_script)
        self.assertIn("usr.cmd", normal_script)
        bad, _ = resolve_params(tech, {"run_as_system": "maybe"})
        self.assertTrue(any("run_as_system" in e for e in tech.validate(bad, "install")))
        bad2, _ = resolve_params(tech, {"run_as_system": "yes", "payload": 'bad"path'})
        self.assertTrue(any("payload" in e for e in tech.validate(bad2, "install")))

    def test_onedrive_dll(self):
        tech, params, script = self._preview(
            "win-onedrive-dll", "install",
            {
                "name": "od",
                "dir": "C:\\Users\\bob\\AppData\\Local\\Microsoft\\OneDrive\\26.007.0112.0002\\",
                "payload": r"C:\Tools\payload.dll",
            },
        )
        self.assertIn("taskkill /f /im UserOOBEBroker.exe", script)
        self.assertIn("taskkill /f /im FileCoAuth.exe", script)
        self.assertIn("taskkill /f /im OneDrive.exe", script)
        self.assertIn(r"26.007.0112.0002\FileCoAuthLib64.dll.sairento-bak", script)
        self.assertIn(r'copy /y "C:\Tools\payload.dll"', script)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r"move /y", remove)  # restore from backup
        verify = tech.verify_steps(None, params)[0].command
        self.assertIn("if exist", verify)

        # dir is required for install and remove (identity param)
        bad, _ = resolve_params(tech, {"payload": r"C:\Tools\payload.dll"})
        self.assertTrue(any("dir" in e for e in tech.validate(bad, "install")))
        self.assertTrue(any("dir" in e for e in tech.validate(bad, "remove")))
        # 32-bit DLL name accepted, wrong names rejected
        ok32, _ = resolve_params(tech, {"dir": "C:\\od", "dll": "FileCoAuthLib.dll"})
        self.assertEqual(tech.validate(ok32, "install"), [])
        bad_dll, _ = resolve_params(tech, {"dir": "C:\\od", "dll": "evil.dll"})
        self.assertTrue(any("dll" in e for e in tech.validate(bad_dll, "install")))

    def test_com_hijack(self):
        tech, params, script = self._preview(
            "win-com-hijack", "install",
            {"name": "ctx", "payload": r"C:\Tools\payload.dll", "target": "both"},
        )
        self.assertIn(r"HKCU\Software\Classes\CLSID\{B7C4A9F2-3D61-4E88-9A2C-5F1D0B7E4A63}", script)
        self.assertIn(r"InprocServer32", script)
        self.assertIn(r'/v "ThreadingModel" /t REG_SZ /d "Both"', script)
        self.assertIn(r"\*\shellex\ContextMenuHandlers\ctx", script)
        self.assertIn(r"Directory\background\shellex\ContextMenuHandlers\ctx", script)
        # files-only target skips the background hook
        files_only, _ = resolve_params(tech, {"name": "ctx", "target": "files"})
        files_script = preview_script(tech, "install", files_only)
        self.assertIn(r"\*\shellex", files_script)
        self.assertNotIn("Directory\\background", files_script)
        remove = preview_script(tech, "remove", params)
        self.assertIn(r'reg delete "HKCU\Software\Classes\CLSID\{B7C4A9F2-3D61-4E88-9A2C-5F1D0B7E4A63}" /f', remove)
        # CLSID without braces is normalized
        bare, _ = resolve_params(tech, {"clsid": "B7C4A9F2-3D61-4E88-9A2C-5F1D0B7E4A63"})
        bare_script = preview_script(tech, "install", bare)
        self.assertIn("{B7C4A9F2-3D61-4E88-9A2C-5F1D0B7E4A63}", bare_script)
        bad, _ = resolve_params(tech, {"clsid": "not-a-guid"})
        self.assertTrue(any("clsid" in e for e in tech.validate(bad, "install")))
        bad2, _ = resolve_params(tech, {"target": "maybe"})
        self.assertTrue(any("target" in e for e in tech.validate(bad2, "install")))


class LiveLinuxTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.home = self.tmp.name
        self.bindir = os.path.join(self.home, "bin")
        os.makedirs(self.bindir)
        self.cron_store = os.path.join(self.home, "crontab_store")
        write_shim(
            self.bindir,
            "crontab",
            "#!/bin/bash\n"
            f'STORE="{self.cron_store}"\n'
            'if [ "$1" = "-l" ]; then\n'
            '  if [ -f "$STORE" ]; then cat "$STORE"; else echo "no crontab" >&2; exit 1; fi\n'
            'elif [ "$1" = "-" ]; then cat > "$STORE"; fi\n',
        )
        self.systemctl_log = os.path.join(self.home, "systemctl.log")
        write_shim(
            self.bindir,
            "systemctl",
            f'#!/bin/bash\necho "$@" >> "{self.systemctl_log}"\nexit 0\n',
        )
        self.ctx = make_ctx(self.home, self.bindir)

    def test_shell_rc_install_status_remove(self):
        tech = get_technique("linux-shell-rc")
        params, _ = resolve_params(tech, {"name": "unit", "payload": "echo hello >> /tmp/proof"})
        result = run_action(self.ctx, tech, "install", params)
        self.assertTrue(result.success, result.message)
        rc = Path(self.home) / ".bashrc"
        text = rc.read_text()
        self.assertIn("# >>> sairento:unit >>>", text)
        self.assertIn("echo hello >> /tmp/proof", text)
        self.assertTrue(verify_technique(self.ctx, tech, params).installed)

        # install again is idempotent (single block)
        result = run_action(self.ctx, tech, "install", params)
        self.assertTrue(result.success)
        self.assertEqual(rc.read_text().count("# >>> sairento:unit >>>"), 1)

        result = run_action(self.ctx, tech, "remove", params)
        self.assertTrue(result.success, result.message)
        self.assertNotIn("sairento:unit", rc.read_text())
        self.assertFalse(verify_technique(self.ctx, tech, params).installed)

    def test_xdg_autostart_install_status_remove(self):
        tech = get_technique("linux-xdg-autostart")
        params, _ = resolve_params(tech, {"name": "unit", "payload": "echo xdg"})
        result = run_action(self.ctx, tech, "install", params)
        self.assertTrue(result.success, result.message)
        desktop = Path(self.home) / ".config/autostart/sairento-unit.desktop"
        wrapper = Path(self.home) / ".local/share/sairento/unit.sh"
        self.assertTrue(desktop.exists() and wrapper.exists())
        self.assertIn(str(wrapper), desktop.read_text())
        self.assertTrue(os.stat(wrapper).st_mode & stat.S_IXUSR)
        self.assertTrue(verify_technique(self.ctx, tech, params).installed)

        result = run_action(self.ctx, tech, "remove", params)
        self.assertTrue(result.success, result.message)
        self.assertFalse(desktop.exists() or wrapper.exists())
        self.assertFalse(verify_technique(self.ctx, tech, params).installed)

    def test_systemd_user_install_status_remove(self):
        tech = get_technique("linux-systemd-user")
        params, _ = resolve_params(tech, {"name": "unit", "payload": "echo systemd"})
        result = run_action(self.ctx, tech, "install", params)
        self.assertTrue(result.success, result.message)
        unit = Path(self.home) / ".config/systemd/user/sairento-unit.service"
        wrapper = Path(self.home) / ".local/share/sairento/unit.sh"
        self.assertTrue(unit.exists() and wrapper.exists())
        unit_text = unit.read_text()
        self.assertIn("ExecStart=", unit_text)
        self.assertIn(str(wrapper), unit_text)
        self.assertTrue(verify_technique(self.ctx, tech, params).installed)
        log = Path(self.systemctl_log).read_text()
        self.assertIn("--user daemon-reload", log)
        self.assertIn("--user enable sairento-unit.service", log)

        result = run_action(self.ctx, tech, "remove", params)
        self.assertTrue(result.success, result.message)
        self.assertFalse(unit.exists() or wrapper.exists())
        self.assertFalse(verify_technique(self.ctx, tech, params).installed)
        self.assertIn("--user disable --now sairento-unit.service", Path(self.systemctl_log).read_text())

    def test_cron_user_install_status_remove(self):
        tech = get_technique("linux-cron-user")
        params, _ = resolve_params(tech, {"name": "unit", "payload": "echo cron"})
        result = run_action(self.ctx, tech, "install", params)
        self.assertTrue(result.success, result.message)
        wrapper = Path(self.home) / ".local/share/sairento/unit.sh"
        self.assertTrue(wrapper.exists())
        crontab = Path(self.cron_store).read_text()
        self.assertIn("# >>> sairento:unit >>>", crontab)
        self.assertIn("@reboot", crontab)
        self.assertIn(str(wrapper), crontab)
        self.assertTrue(verify_technique(self.ctx, tech, params).installed)

        result = run_action(self.ctx, tech, "remove", params)
        self.assertTrue(result.success, result.message)
        self.assertFalse(wrapper.exists())
        self.assertNotIn("sairento:unit", Path(self.cron_store).read_text())
        self.assertFalse(verify_technique(self.ctx, tech, params).installed)

    def test_privilege_and_platform_guards(self):
        root_tech = get_technique("linux-profile-d")
        params, _ = resolve_params(root_tech, {"payload": "echo x"})
        if not self.ctx.is_privileged:
            result = run_action(self.ctx, root_tech, "install", params)
            self.assertFalse(result.success)
            self.assertIn("root", result.message)
        win_tech = get_technique("win-run-hkcu")
        wparams, _ = resolve_params(win_tech, {"payload": "cmd /c echo x"})
        result = run_action(self.ctx, win_tech, "install", wparams)
        self.assertFalse(result.success)
        self.assertIn("windows", result.message)

    def test_history_logged(self):
        tech = get_technique("linux-shell-rc")
        params, _ = resolve_params(tech, {"name": "hist", "payload": "echo hist"})
        run_action(self.ctx, tech, "install", params)
        entries = read_history(self.ctx, 10)
        self.assertTrue(entries)
        last = entries[-1]
        self.assertEqual(last["technique"], "linux-shell-rc")
        self.assertEqual(last["action"], "install")
        self.assertEqual(last["name"], "hist")
        self.assertTrue(last["success"])


def _has_mingw() -> bool:
    import shutil

    if shutil.which("x86_64-w64-mingw32-gcc"):
        return True
    candidates = [
        "/tmp/opencode/mingw/root/usr/bin/x86_64-w64-mingw32-gcc",
        os.path.join(os.environ.get("SAIRENTO_MINGW_ROOT", ""), "usr/bin/x86_64-w64-mingw32-gcc"),
        os.path.join(os.environ.get("WUGEN_MINGW_ROOT", ""), "usr/bin/x86_64-w64-mingw32-gcc"),
    ]
    return any(os.path.isfile(c) and os.access(c, os.X_OK) for c in candidates)


class WinUpdateInjectorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.tech = get_technique("win-update-injector")

    def test_validation(self):
        ok = {"payload": "http://10.0.0.5:8000/p.exe", "name": "wu"}
        params, _ = resolve_params(self.tech, ok)
        self.assertEqual(self.tech.validate(params, "install"), [])

        for overrides, needle in [
            ({"delay": "abc"}, "delay"),
            ({"delay": "-5"}, "delay"),
            ({"patch_mui": "maybe"}, "patch_mui"),
            ({"open_settings": "true"}, "open_settings"),
            ({"payload": "http://bad url/x"}, "payload"),
            ({"title": "line1\nline2"}, "title"),
        ]:
            data = dict(ok)
            data.update(overrides)
            params, _ = resolve_params(self.tech, data)
            errors = self.tech.validate(params, "install")
            self.assertTrue(any(needle in e for e in errors), (overrides, errors))

        # Local executable mode is valid without save_path; remove only needs identity params.
        local, _ = resolve_params(self.tech, {"payload": r"C:\Tools\beacon.exe"})
        self.assertEqual(self.tech.validate(local, "install"), [])
        empty_payload, _ = resolve_params(self.tech, {"payload": ""})
        self.assertTrue(any("payload" in e for e in self.tech.validate(empty_payload, "install")))
        self.assertEqual(self.tech.validate(empty_payload, "remove"), [])

    def test_script_generation(self):
        params, _ = resolve_params(self.tech, {
            "name": "wu",
            "payload": "http://10.0.0.5:8000/beacon.exe",
            "title": "2025-11 Cumulative Update (KB5049912)",
            "status": "Installing updates...",
            "delay": "3000",
        })
        install = preview_script(self.tech, "install", params)
        self.assertIn("net session", install)
        self.assertIn("MusUpdateHandlers_real.dll", install)
        self.assertIn(r"%~dp0win-update-injector_wu_MusUpdateHandlers.dll", install)
        self.assertIn("MusUpdateHandlers1_patched.dll.mui", install)
        self.assertIn("takeown /f", install)
        self.assertIn("icacls", install)
        self.assertIn("ms-settings:windowsupdate", install)
        self.assertNotIn("@@HOME@@", install)

        remove = preview_script(self.tech, "remove", params)
        self.assertIn("MusUpdateHandlers_real.dll", remove)
        self.assertIn("MusUpdateHandlers1.dll.mui.sairento.bak", remove)
        self.assertNotIn("ms-settings:windowsupdate", remove)

        # Disabling MUI patch removes takeown/icacls/MUI copy steps.
        params_no_mui, _ = resolve_params(self.tech, {
            "name": "wu",
            "payload": r"C:\Tools\beacon.exe",
            "patch_mui": "no",
            "open_settings": "no",
        })
        install_no_mui = preview_script(self.tech, "install", params_no_mui)
        self.assertNotIn("takeown", install_no_mui)
        self.assertNotIn("Install Update", install_no_mui)
        self.assertNotIn("ms-settings:windowsupdate", install_no_mui)

    def test_local_payload_script(self):
        params, _ = resolve_params(self.tech, {
            "name": "localwu", "payload": r"C:\Tools\beacon.exe", "patch_mui": "no",
        })
        self.assertIn("MusUpdateHandlers_real.dll", preview_script(self.tech, "install", params))

    @unittest.skipUnless(_has_mingw(), "mingw-w64 cross compiler not available for DLL build test")
    def test_generate_artifacts_and_scripts(self):
        out_dir = os.path.join(self.tmp.name, "out")
        ctx = make_ctx(self.tmp.name)
        params, _ = resolve_params(self.tech, {
            "name": "wu", "payload": "http://10.0.0.5:8000/beacon.exe",
            "title": "Test KB", "status": "Testing", "delay": "1234",
        })
        written, errors, artifacts = write_scripts(self.tech, params, "both", out_dir, ctx)
        self.assertEqual(errors, [], errors)
        self.assertEqual(sorted(a for a, _ in written), ["install", "remove"])
        labels = {label for label, _ in artifacts}
        self.assertEqual(labels, {"proxy DLL", "patched MUI"})

        dll = Path(out_dir) / "win-update-injector_wu_MusUpdateHandlers.dll"
        mui = Path(out_dir) / "MusUpdateHandlers1_patched.dll.mui"
        self.assertTrue(dll.is_file())
        self.assertTrue(mui.is_file())
        self.assertEqual(dll.read_bytes()[:2], b"MZ")
        self.assertGreater(dll.stat().st_size, 20000)
        from sairento.core.winupdate import PATCHED_MUI

        self.assertEqual(mui.read_bytes(), PATCHED_MUI.read_bytes())

        bat = Path(out_dir) / "win-update-injector_wu_install.bat"
        self.assertIn("%~dp0win-update-injector_wu_MusUpdateHandlers.dll", bat.read_text())
        self.assertTrue((Path(out_dir) / "win-update-injector_wu_remove.bat").is_file())

        # Same params reuse the cached build; a no-MUI request only emits the DLL.
        written2, errors2, artifacts2 = write_scripts(
            self.tech, params, "install", os.path.join(self.tmp.name, "out2"), ctx
        )
        self.assertEqual(errors2, [])
        self.assertIn("proxy DLL", {label for label, _ in artifacts2})


class CliTests(unittest.TestCase):
    def _run(self, *args, env=None, cwd=None):
        merged = dict(os.environ)
        merged["PYTHONPATH"] = str(ROOT)
        if env:
            merged.update(env)
        return subprocess.run(
            [sys.executable, "-m", "sairento", *args],
            capture_output=True, text=True, env=merged, cwd=cwd or str(ROOT), timeout=60,
        )

    def test_list_and_show(self):
        proc = self._run("list")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("linux-cron-user", proc.stdout)
        self.assertIn("win-run-hkcu", proc.stdout)
        proc = self._run("list", "--platform", "linux", "--json")
        self.assertEqual(proc.returncode, 0)
        data = json.loads(proc.stdout)
        self.assertEqual(len(data), 9)
        proc = self._run("show", "linux-shell-rc")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("rcfile", proc.stdout)

    def test_preview_and_generate(self):
        proc = self._run("preview", "linux-shell-rc", "-p", "payload=echo cli-test")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("echo cli-test", proc.stdout)
        proc = self._run("preview", "win-run-hkcu", "-p", "payload=notepad.exe")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("reg add", proc.stdout)

        with tempfile.TemporaryDirectory() as td:
            proc = self._run(
                "generate", "linux-xdg-autostart", "-p", "name=cli", "-p", "payload=echo hi",
                "-o", os.path.join(td, "out"),
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("generated install:", proc.stdout)
            self.assertIn("generated remove:", proc.stdout)
            files = sorted(os.listdir(os.path.join(td, "out")))
            self.assertEqual(files, [
                "linux-xdg-autostart_cli_install.sh",
                "linux-xdg-autostart_cli_remove.sh",
            ])

    def test_errors(self):
        proc = self._run("show", "does-not-exist")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown technique", proc.stderr)
        proc = self._run("preview", "linux-shell-rc", "-p", "unknown=1")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("unknown parameter", proc.stderr)
        proc = self._run("preview", "linux-cron-user", "-p", "schedule=bogus")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("schedule", proc.stderr)


@unittest.skipUnless(sys.platform.startswith("linux"), "pty TUI test is POSIX-only")
class TuiTests(unittest.TestCase):
    def _app(self, td, rows=40, cols=120):
        from tests._pty_harness import PtyApp
        env = {
            "HOME": td,
            "SAIRENTO_STATE_DIR": os.path.join(td, "state"),
            "PYTHONPATH": str(ROOT),
        }
        return PtyApp([sys.executable, "-m", "sairento", "tui"], env=env, cwd=td, rows=rows, cols=cols)

    @staticmethod
    def _step(app, keys, wait=0.35):
        from sairento.ui.terminal import strip_ansi
        return strip_ansi(app.send(keys, wait))

    def test_tui_install_status_remove_flow(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._app(td)
            try:
                out = self._step(app, "", 0.8)
                self.assertIn("SAIRENTO-STEP", out)
                self._step(app, "jj")  # linux-shell-rc (sorted by difficulty, id)
                out = self._step(app, "\r")  # enter inputs
                self.assertIn("linux-shell-rc", out)
                self.assertIn("payload", out)
                self._step(app, "\r")  # accept name default
                self._step(app, "\x15")  # clear payload
                out = self._step(app, "echo tui-flow")
                self.assertIn("echo tui-flow", out)
                self._step(app, "\r")  # accept payload
                out = self._step(app, "\r")  # accept rcfile -> commands
                self.assertIn("linux-shell-rc [install] commands", out)
                self.assertNotIn("#!/bin/sh", out)  # copy-paste view has no shebang
                out = self._step(app, "i")
                self.assertIn("Install linux-shell-rc", out)
                out = self._step(app, "y", 0.8)
                self.assertIn("install completed", out)
                rc = Path(td) / ".bashrc"
                self.assertIn("echo tui-flow", rc.read_text())
                self._step(app, "q")
                out = self._step(app, "s", 0.6)
                self.assertIn("INSTALLED", out)
                self._step(app, "q")
                self._step(app, "r")
                out = self._step(app, "y", 0.8)
                self.assertIn("remove completed", out)
                self.assertNotIn("sairento:sairento", rc.read_text())
                self._step(app, "q")
                out = self._step(app, "l", 0.6)
                self.assertIn("Action History", out)
                self._step(app, "q")
                out = self._step(app, "g", 0.6)
                self.assertIn("generated", out.lower())
                self.assertTrue((Path(td) / "generated" / "linux-shell-rc_sairento_install.sh").exists())
                self._step(app, "q")
                self._step(app, "q", 0.3)
                self.assertEqual(app.wait(5), 0)
            finally:
                app.close()

    def test_tui_filter_cycle_and_generate_windows_from_linux(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._app(td)
            try:
                out = self._step(app, "", 0.8)
                self.assertIn("filter: linux", out)
                self.assertIn("9/31", out)
                out = self._step(app, "a")
                self.assertIn("filter: all", out)
                self.assertIn("31/31", out)
                out = self._step(app, "a")
                self.assertIn("filter: windows", out)
                self.assertIn("22/31", out)
                out = self._step(app, "a")
                self.assertIn("filter: linux", out)
                out = self._step(app, "a" + "j" * 6, 0.6)  # all -> win-run-hkcu
                self.assertIn("win-run-hkcu", out)
                self._step(app, "\r")
                self._step(app, "\r\r\r", 0.7)  # accept defaults -> commands
                out = self._step(app, "g", 0.8)
                self.assertIn("generated", out.lower())
                self._step(app, "q")
                self._step(app, "q", 0.3)
                self.assertEqual(app.wait(5), 0)
            finally:
                app.close()
            gen = Path(td) / "generated"
            self.assertTrue((gen / "win-run-hkcu_sairento_install.bat").is_file())
            self.assertTrue((gen / "win-run-hkcu_sairento_remove.bat").is_file())

    def test_tui_copy_paste_toggle_and_copy(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._app(td)
            try:
                self._step(app, "", 0.8)
                self._step(app, "jj")  # linux filter: row 2 = linux-shell-rc
                self._step(app, "\r")
                out = self._step(app, "\r\r\r", 0.7)
                self.assertIn("linux-shell-rc [install] commands", out)
                out = self._step(app, "t")
                self.assertIn("linux-shell-rc [remove] commands", out)
                out = self._step(app, "p")
                self.assertIn("linux-shell-rc [remove] script", out)
                self._step(app, "t")
                out = self._step(app, "p")  # back to commands, install
                self.assertIn("linux-shell-rc [install] commands", out)
                out = self._step(app, "c")
                self.assertIn("copied", out.lower())
                self._step(app, "q")
                self._step(app, "q", 0.3)
                self.assertEqual(app.wait(5), 0)
            finally:
                app.close()


    def test_tui_mouse_buttons(self):
        with tempfile.TemporaryDirectory() as td:
            app = self._app(td, rows=30, cols=110)
            try:
                self._step(app, "", 0.8)
                out = self._step(app, "\x1b[<0;17;2M", 0.5)  # click Windows tab
                self.assertIn("filter: windows", out)
                self.assertIn("22/31", out)
                out = self._step(app, "\x1b[<0;20;5M", 0.5)  # click first row -> inputs
                self.assertIn("win-env-var", out)
                self.assertIn("payload", out)
                out = self._step(app, "\x1b[<0;14;30M", 0.5)  # click Esc Back button
                self.assertIn("Persistence Modules", out)
                out = self._step(app, "\x1b[<0;10;2M", 0.5)  # click Linux tab
                self.assertIn("filter: linux", out)
                self._step(app, "\x1b[<0;11;30M", 0.4)  # click q Quit button
                self.assertEqual(app.wait(5), 0)
            finally:
                app.close()


if __name__ == "__main__":
    unittest.main()
