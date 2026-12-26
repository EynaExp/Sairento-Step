# Sairento-Step architecture

Sairento-Step is a small, stdlib-only Python framework with four layers:

```
sairento/
  cli.py                  argparse CLI (tui, list, show, preview, generate, install, remove, status, logs)
  core/
    models.py             Param, Technique, Step primitives, ActionResult
    context.py            host detection: platform, home, privilege, shell runner, path expansion
    engine.py             param resolution, validation, install/remove execution, verification
    scriptgen.py          standalone install/remove script rendering (bash / cmd)
    registry.py           technique discovery and stable ordering
    history.py            JSONL action log in the state directory
    shell.py              quoting helpers (shlex, sed, PowerShell)
  techniques/
    base.py               common params and validation helpers
    linux/                cron, systemd, shell_rc, xdg_autostart, profile_d
    windows/              run_key, env_var, screensaver, url_file, werfault, protocol_handler,
                          wmi, schtask, startup, ifeo, appinit, service, winlogon, netsh,
                          accessibility, win_update
  assets/
    win_update/           vendored FakeWindowsUpdateInjector (wugen.py, C source, def, patched MUI) + README
  ui/
    terminal.py           cross-platform raw terminal input (termios / msvcrt) + ANSI helpers
    tui.py                full-screen ANSI TUI (list, details, param form, pager, result, logs)
```

## Data model

- **`Param`** describes one input: key, label, default, help, `required` (needed for install)
  and `identity` (needed for remove/status because it locates the artifact, e.g. `name`, `rcfile`).
- **`Technique`** is a class with metadata (`id`, `name`, `platform`, `privilege`, `summary`,
  `params`) and three builder methods that return `Step` lists:
  - `install_steps(ctx, params)`
  - `remove_steps(ctx, params)`
  - `verify_steps(ctx, params)`
- **`Step`** is the single source of truth for both live execution and script generation:
  - `ShellStep(command, description, ignore_error=False)` - bash line on Linux, cmd line on Windows
  - `FileStep(path, content, mode=None, append=False)` - writes UTF-8 content; renders as a quoted
    heredoc on bash and as a base64 PowerShell command on cmd so quoting never breaks
  - `RemoveFileStep(path)` - deletes a file if present
  - `RemoveBlockStep(path, start_marker, end_marker)` - strips marked blocks from rc files

Because techniques only build steps from parameter strings, the engine can execute them live or
render them into a standalone script without duplicating logic. Step builders must not depend on
`ctx` (it may be `None` during script generation); use `$HOME` / `%LOCALAPPDATA%` tokens and
`@@HOME@@` for content that must contain the runtime home path (e.g. XDG `.desktop` files).

## Lifecycle

1. **Resolve** - `resolve_params(tech, raw)` merges defaults and flags unknown keys.
2. **Validate** - `tech.validate(params, action)` checks required/identity params, name regex,
   schedules and usernames. `install` requires `payload`; `remove`/`verify` only require identity
   parameters.
3. **Guard** - `run_action` refuses cross-platform actions and root/admin techniques for
   unprivileged users.
4. **Execute** - each step runs in order; failures stop the run unless `ignore_error` is set.
5. **Record** - every install/remove appends a JSON record to `<state_dir>/history.jsonl`
   (`~/.local/state/sairento` on Linux, `%LOCALAPPDATA%\Sairento` on Windows,
   override with `SAIRENTO_STATE_DIR`).
6. **Verify** - `verify_technique` runs non-mutating check commands (all must exit 0).

State directories can be redirected for tests with `SAIRENTO_HOME`, `SAIRENTO_STATE_DIR` and
`PATH` shims; see `tests/test_sairento.py`.

## Script generation

`core/scriptgen.render_script(tech, action, params)` renders the same steps as a standalone file:

- Linux: `#!/usr/bin/env bash`, header with technique/action/instance, `set -euo pipefail`,
  root check (`EUID`) for root techniques, per-step `printf` labels, and fail-fast commands.
- Windows: `@echo off` + `chcp 65001`, `net session` admin check for admin techniques, per-step
  `if errorlevel 1` checks, CRLF line endings.

`write_scripts` writes `<technique-id>_<name>_install.<ext>` and `..._remove.<ext>` into the
output directory (`generated/` by default, or `-o DIR`). Generation works for either platform
regardless of the host OS, which is what makes cross-platform authoring possible from the TUI.

### Companion artifacts (`prepare_artifacts`)

Some techniques need extra files next to the generated scripts. A technique may override
`prepare_artifacts(ctx, params, out_dir) -> (files, errors)`, where `files` is a list of
`(label, path)` tuples. `write_scripts` calls it before writing an install script, returns the
artifacts to callers (CLI/TUI print them), and skips the install script if any artifact failed.

`win-update-injector` uses this hook: `core/winupdate.py` invokes the bundled
`assets/win_update/wugen.py` (cross-compiles `mu_proxy_main.c` with the payload URL/path, title,
status and delay baked in) into a cache under `<state_dir>/cache/win_update/<key>/`, copies the
result as `<id>_<name>_MusUpdateHandlers.dll` and copies the patched
`MusUpdateHandlers1_patched.dll.mui` into `out_dir`. The generated `.bat` refers to them with
`%~dp0`. Live `install` on Windows either uses `-p dll_path=<dll>` or builds with the same
builder; if mingw-w64 is unavailable it fails with a clear message telling the operator to
generate scripts on a build host instead. Builds need `x86_64-w64-mingw32-gcc`
(`WUGEN_GCC`/`--gcc` override) or writable `/tmp/opencode`-style toolchain cache; `wugen.py`
bootstrap-downloads mingw via `apt-get download` + `dpkg -x` when missing on Debian/Ubuntu.

## Adding a technique

Create a module under `sairento/techniques/linux/` or `.../windows/`, subclass
`SairentoTechnique`, then export an instance from the package `__init__.py`:

```python
from ..base import SairentoTechnique, name_param, payload_param
from ...core.models import FileStep, RemoveFileStep, ShellStep, Step

class MyTechnique(SairentoTechnique):
    id = "linux-my-technique"
    name = "My technique"
    platform = "linux"
    privilege = "user"
    summary = "What it does and when it triggers."
    params = [name_param(), payload_param("echo demo")]

    def install_steps(self, ctx, params):
        return [FileStep("$HOME/.config/my-thing", params["payload"], "Write config")]

    def remove_steps(self, ctx, params):
        return [RemoveFileStep("$HOME/.config/my-thing", "Remove config")]

    def verify_steps(self, ctx, params):
        return [ShellStep('test -f "$HOME/.config/my-thing"', "Check config exists")]
```

Rules of thumb:

- Keep `name` in every file/marker path so multiple instances can coexist and removal is precise.
- Make install idempotent (overwrite dedicated files, strip old marked blocks before appending).
- Remove only what the technique created; never delete shared system values you did not write.
- Validate anything interpolated into shell commands (`name` is already regex-limited).
- Use `ignore_error=True` only for teardown commands that legitimately fail when absent.
- Add the technique id to the test expectations and run `python3 -m unittest discover -s tests`.

## TUI

`ui/tui.py` is a stdlib-only ANSI dashboard drawn with absolute cursor addressing (one
positioned line per row, no newlines, clipped to the terminal width) so it cannot trigger
auto-wrap/scroll artefacts. The main screen is a Devine-style layout: header bar with clock,
filter tabs (`All` / host OS / other OS), a bordered **Persistence Modules** table showing
every technique with id, OS, privilege, difficulty (`easy`/`medium`/`hard`/`expert`), name and
a "use when" note (the `BEST_FOR` map, marked `*` for common first picks), sorted easiest ->
most advanced via the `difficulty` field on each technique, a **Selected Technique / Module
Output** panel, a status bar, an amber **Command** bar with clickable action buttons, and a
clickable footer. Tabs and
table rows are clickable too: SGR mouse events (`?1000h`/`?1006h`) are decoded in
`terminal.read_key` into `MOUSE:btn:x:y` and hit-tested against regions recorded during each
draw. States: `list` (table), `form` (one input prompt at a time), `out` (commands or full
script, scrollable with `j`/`k`), and `view` (a centred dialog for results, status, history
and help). Keys are decoded in `ui/terminal.py` with termios + `select` on POSIX and
`msvcrt.getwch` on Windows.
`a` cycles the platform filter (host OS -> all -> other OS), so a Windows technique can be
selected and its scripts generated or commands copied from Linux (and vice versa).

The output screen shares one validation pipeline with script generation: default shows
`core.scriptgen.render_commands` (no shebang, guards or `exit` — just the commands plus review
notes) and copies it; `p` switches to the full standalone script from `preview_script`; `t`
toggles install/remove; `g` writes install/remove script files to `./generated/`.
`ui/terminal.py` tries `wl-copy`/`xclip`/`xsel`/`pbcopy` first and falls back to OSC 52 so
copy works over SSH. Live `i`/`r`/`s` are guarded by platform and privilege; for another OS
the UI points the user to copy/generate instead.

## Legacy Windows batch suite

`Sairento-Step.bat` (v2.0, 15 techniques) is kept untouched for dependency-free use on Windows.
All 15 are ported into the unified registry as `win-*` techniques (see the README table):
`win-run-hkcu` (1), `win-env-var` (2), `win-screensaver` (3), `win-url-file` (4),
`win-werfault` (5), `win-protocol-handler` (6), `win-wmi` (7), `win-schtask` (8, including
`run_as_system`), `win-startup-folder` (9), `win-ifeo` (10), `win-appinit` (11),
`win-service` (12), `win-winlogon` (13), `win-netsh` (14), `win-accessibility` (15).
Improvements over the batch version: idempotent backups (accessibility and WinUpdate don't
overwrite an existing `.bak`/`_real.dll`), `takeown`/`icacls` for protected System32 files,
validation, verify steps, remove scripts, and JSONL history. It is independent of the Python
framework; see the README for both entry points.
