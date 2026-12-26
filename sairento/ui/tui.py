"""Devine-style dashboard TUI for Sairento-Step (stdlib ANSI only).

One screen: header bar, filter tabs, a table of every technique with an
"use when" guide, a detail/output panel, a parameter/command bar, a status
line and a footer. Rendering uses absolute cursor addressing (no newlines) so
it cannot trigger terminal auto-wrap/scroll artefacts.
"""

from __future__ import annotations

from datetime import datetime
from typing import Dict, List, Optional, Tuple

from .. import __version__
from ..core import resolve_params, run_action, verify_technique, write_scripts
from ..core.engine import PRIVILEGE_HINT
from ..core.history import read_history
from ..core.registry import get_techniques
from ..core.scriptgen import preview_script, render_commands
from .terminal import ANSI_RE, Terminal, clip_plain, copy_to_clipboard, visible_len, wrap_plain

RESET = "\x1b[0m"
BOLD = "\x1b[1m"
BOLD_OFF = "\x1b[22m"
DIM = "\x1b[2m"
REV = "\x1b[7m"
FG = "\x1b[39m"
ACCENT = "\x1b[38;5;39m"
BLUE = "\x1b[38;5;33m"
CYAN = "\x1b[38;5;45m"
AMBER = "\x1b[38;5;214m"
GREEN = "\x1b[38;5;42m"
RED = "\x1b[38;5;203m"
WHITE = "\x1b[38;5;231m"
TEXT = "\x1b[38;5;252m"
MUTED = "\x1b[38;5;245m"
FAINT = "\x1b[38;5;240m"
MAGENTA = "\x1b[38;5;213m"
BAR_BG = "\x1b[48;5;236m"
STATUS_BG = "\x1b[48;5;237m"
ZEBRA = "\x1b[48;5;235m"
SEL_BG = "\x1b[48;5;24m"
SEL_FG = "\x1b[38;5;255m"
BTN = "\x1b[48;5;238m\x1b[38;5;252m"
PINK = "\x1b[38;5;211m"
ORANGE = "\x1b[38;5;215m"
YELLOW = "\x1b[38;5;221m"
LIME = "\x1b[38;5;114m"
SKY = "\x1b[38;5;117m"
VIOLET = "\x1b[38;5;141m"

DIFF_COLORS = {1: GREEN, 2: CYAN, 3: AMBER, 4: RED}
OS_COLORS = {"linux": CYAN, "windows": MAGENTA}
PRIV_COLORS = {"user": GREEN, "root": AMBER, "admin": RED}
ACTION_COLORS = {
    "copy": CYAN,
    "generate": GREEN,
    "toggle_kind": BLUE,
    "toggle_action": AMBER,
    "install": LIME,
    "remove": RED,
    "status": YELLOW,
    "history": VIOLET,
    "help": SKY,
    "quit": RED,
    "back": SKY,
    "open": LIME,
    "filter": AMBER,
    "confirm:y": GREEN,
    "confirm:n": RED,
    "form_next": GREEN,
    "form_back": AMBER,
}

BEST_FOR = {
    "linux-shell-rc": "quickest, no reboot",
    "linux-cron-user": "survives reboot (user)",
    "linux-cron-system": "survives reboot (root)",
    "linux-systemd-user": "service in user session",
    "linux-systemd-system": "service at boot (root)",
    "linux-xdg-autostart": "GUI login (user)",
    "linux-profile-d": "all login shells (root)",
    "linux-ld-preload": "every dynamic proc (root)",
    "linux-pam": "every auth event (root)",
    "win-run-hkcu": "easy, user logon",
    "win-run-hklm": "all users (admin)",
    "win-env-var": "user logon, no admin",
    "win-screensaver": "idle trigger, no admin",
    "win-url-file": "quick .url shortcut",
    "win-werfault": "crash trigger (admin)",
    "win-protocol-handler": "URL click trigger",
    "win-wmi": "event-driven, no process",
    "win-schtask": "scheduled, reliable",
    "win-startup-folder": "simple logon script",
    "win-ifeo": "hijack an exe (admin)",
    "win-appinit": "DLL in all processes (admin)",
    "win-service": "SYSTEM service (admin)",
    "win-winlogon": "logon DLL (admin)",
    "win-netsh": "loads with netsh (admin)",
    "win-accessibility": "Shift x5 backdoor (admin)",
    "win-update-injector": "fake Windows Update (admin)",
    "win-onedrive-dll": "stealth, Office trigger",
    "win-com-hijack": "right-click trigger (user)",
    "win-silentprocessexit": "exe exit trigger (admin)",
    "win-powershell-profile": "PS startup, no admin",
    "win-office-addin": "Word launch (user)",
}
QUICK_PICKS = {"linux-shell-rc", "linux-cron-user", "win-run-hkcu", "win-schtask", "win-startup-folder"}


def _clip_ansi(text: str, width: int) -> str:
    """Clip ANSI-styled text to a visible width, keeping escape sequences."""
    out: List[str] = []
    vis = 0
    i = 0
    n = len(text)
    while i < n and vis < width:
        if text[i] == "\x1b":
            m = ANSI_RE.match(text, i)
            if m:
                out.append(m.group(0))
                i = m.end()
                continue
        out.append(text[i])
        vis += 1
        i += 1
    if i < n:
        out.append(RESET)
    return "".join(out)


class Tui:
    def __init__(self, ctx) -> None:
        self.ctx = ctx
        self.term = Terminal()
        self.techs = get_techniques()
        host = ctx.platform if ctx.platform in ("linux", "windows") else "all"
        self.host_platform = host
        self.filter_platform = host
        self.cursor = 0
        self.mode = "list"  # list | form | out | view
        self.tech = None
        self.values: Dict[str, str] = {}
        self.field_index = 0
        self.buffer = ""
        self.cursor_pos = 0
        self.action = "install"
        self.view_kind = "commands"
        self.out_text = ""
        self.out_params = {}
        self.out_scroll = 0
        self.view: Optional[Tuple[str, List[str]]] = None
        self.view_back = "out"
        self.pending: Optional[str] = None
        self.message = ""
        self.message_kind = "info"
        self.hits: List[Tuple[int, int, int, str]] = []

    # ----------------------------------------------------------------- state
    def set_message(self, text: str, kind: str = "info") -> None:
        self.message, self.message_kind = text, kind

    def visible(self):
        if self.filter_platform == "all":
            return list(self.techs)
        return [t for t in self.techs if t.platform == self.filter_platform]

    def current(self):
        items = self.visible()
        if not items:
            return None
        self.cursor = max(0, min(self.cursor, len(items) - 1))
        return items[self.cursor]

    def cycle_filter(self) -> None:
        other = "windows" if self.host_platform == "linux" else "linux"
        order = [self.host_platform, "all", other]
        if self.filter_platform in order:
            self.filter_platform = order[(order.index(self.filter_platform) + 1) % len(order)]
        else:
            self.filter_platform = "all"
        self.cursor = 0
        self.set_message("")

    # ------------------------------------------------------------------- loop
    def run(self) -> int:
        self.term.enter()
        try:
            while True:
                self.draw()
                if not self.handle_key(self.term.read_key()):
                    break
        except KeyboardInterrupt:
            pass
        finally:
            self.term.leave()
        return 0

    # ------------------------------------------------------------------- draw
    def draw(self) -> None:
        w, h = self.term.size()
        self.hits = []
        if self.mode == "view":
            lines = self._render_view(w, h)
        else:
            lines = self._compose(w, h)
        parts = ["\x1b[H"]
        for i in range(h):
            line = lines[i] if i < len(lines) else ""
            parts.append(f"\x1b[{i + 1};1H{_clip_ansi(line, w)}\x1b[K")
        parts.append("\x1b[J")
        self.term.write("".join(parts))

    def _compose(self, w: int, h: int) -> List[str]:
        fixed = 7  # header, tabs, status, command(3), footer
        avail = max(8, h - fixed)
        table_h = max(4, int(avail * 0.5))
        detail_h = max(4, avail - table_h)
        lines: List[str] = [self._header_bar(w), self._tabs_bar(w, 1)]
        table_top = len(lines)
        table_body = self._table_body(w - 4, table_h - 2, table_top + 2)
        lines.extend(self._box(f"Persistence Modules ({len(self.visible())})", w, table_h, table_body, BLUE))
        detail_body = self._detail_body(w - 4, detail_h - 2)
        title = "Module Output" if self.mode == "out" else "Selected Technique"
        lines.extend(self._box(title, w, detail_h, detail_body, ACCENT))
        lines.append(self._status_bar(w))
        cmd_row = len(lines) + 1
        lines.extend(self._command_box(w, cmd_row))
        footer_row = len(lines)
        lines.append(self._footer(w, footer_row))
        return lines

    # ---------------------------------------------------------------- buttons
    def _buttons(self, specs, row: int, start_col: int, max_col: int) -> str:
        parts: List[str] = []
        col = start_col
        for label, action, active in specs:
            text = f" {label} "
            if col + len(text) > max_col:
                break
            if active:
                style = SEL_BG + SEL_FG + BOLD
            elif action.startswith("tab:"):
                tab = action.split(":", 1)[1]
                if tab == "linux":
                    style = "\x1b[48;5;23m\x1b[38;5;45m"
                elif tab == "windows":
                    style = "\x1b[48;5;53m\x1b[38;5;213m"
                else:
                    style = "\x1b[48;5;24m\x1b[38;5;117m"
            else:
                style = "\x1b[48;5;238m" + ACTION_COLORS.get(action, TEXT)
            parts.append(f"{style}{text}{RESET}")
            self.hits.append((row, col, col + len(text), action))
            col += len(text) + 1
            parts.append(" ")
        return "".join(parts)

    # ------------------------------------------------------------------ bars
    def _fill(self, w: int, bg: str, left: str, right: str = "") -> str:
        gap = max(1, w - visible_len(left) - visible_len(right))
        return f"{bg}{left}{' ' * gap}{right}{RESET}"

    def _header_bar(self, w: int) -> str:
        left = (
            f"{BOLD}{ACCENT}◈ SAIRENTO-STEP{BOLD_OFF}{BAR_BG} "
            f"{AMBER}v{__version__}{BAR_BG} {VIOLET}persistence playbook{TEXT}"
        )
        clock = datetime.now().strftime("%H:%M:%S")
        host_color = CYAN if self.ctx.platform == "linux" else MAGENTA
        priv_color = PRIV_COLORS.get(self.ctx.privilege_label.lower(), GREEN)
        right = (
            f"{MUTED}host {BAR_BG}{host_color}{self.ctx.platform}{TEXT}/{priv_color}"
            f"{self.ctx.privilege_label}{BAR_BG}   {YELLOW}{clock}{TEXT}"
        )
        if visible_len(left) + visible_len(right) + 2 > w:
            right = f"{YELLOW}{clock}{TEXT}"
        if visible_len(left) + visible_len(right) + 2 > w:
            left = f"{BOLD}{ACCENT}◈ SAIRENTO-STEP{BOLD_OFF}{BAR_BG}{TEXT}"
        return self._fill(w, BAR_BG, left, right)

    def _tabs_bar(self, w: int, row: int) -> str:
        other = "windows" if self.host_platform == "linux" else "linux"
        tabs = [
            ("all", "All"),
            (self.host_platform, self.host_platform.capitalize()),
            (other, other.capitalize()),
        ]
        specs = [(label, f"tab:{key}", key == self.filter_platform) for key, label in tabs]
        rendered = " " + self._buttons(specs, row, 1, w)
        col = visible_len(rendered)
        hint = "a cycle · ? help · * quick pick"
        if col + len(hint) + 2 <= w:
            rendered += f"{VIOLET}{hint}{RESET}"
        return rendered

    def _status_bar(self, w: int) -> str:
        items = self.visible()
        name = self.values.get("name", "-")
        segs = [
            f"{SKY}host: {LIME}{self.ctx.platform}/{self.ctx.privilege_label}",
            f"{AMBER}filter: {YELLOW}{self.filter_platform}",
            f"{GREEN}{len(items)}/{len(self.techs)}",
            f"{MAGENTA}instance: {PINK}{name}",
            f"{SKY}action: {AMBER}{self.action}",
            f"{BLUE}view: {CYAN}{self.view_kind}",
        ]
        line = ""
        for seg in segs:
            candidate = seg if not line else line + f"{STATUS_BG}   " + seg
            if visible_len(candidate) > w:
                break
            line = candidate
        return self._fill(w, STATUS_BG, line + f"{STATUS_BG}{TEXT}")

    def _command_box(self, w: int, row: int) -> List[str]:
        inner = max(1, w - 4)
        if self.pending:
            buttons = self._buttons(
                [("y Yes", "confirm:y", True), ("n No", "confirm:n", False)], row, 2, w - 2
            )
            room = max(4, inner - visible_len(buttons))
            content = buttons + f"{AMBER}{BOLD}{clip_plain(self.message, room)}{RESET}"
        elif self.mode == "form":
            p = self.tech.params[self.field_index]
            prompt = f"{ACCENT}{BOLD}{p.key}{RESET} {MUTED}›{RESET} "
            room = max(1, inner - visible_len(prompt))
            content = prompt + self._editable(self.buffer, self.cursor_pos, room)
        elif self.mode == "out":
            specs = [
                ("c Copy", "copy", False),
                ("g Generate", "generate", False),
                ("p Script" if self.view_kind == "commands" else "p Commands", "toggle_kind", False),
                ("t Install/Remove", "toggle_action", False),
                ("i Install", "install", False),
                ("r Remove", "remove", False),
                ("s Status", "status", False),
                ("l History", "history", False),
                ("q Back", "back", False),
            ]
            content = self._buttons(specs, row, 2, w - 2)
        else:
            specs = [
                ("Enter Inputs", "open", True),
                ("a Filter", "filter", False),
                ("l History", "history", False),
                ("? Help", "help", False),
                ("q Quit", "quit", False),
            ]
            content = self._buttons(specs, row, 2, w - 2)
        return self._box("Command", w, 3, [content], AMBER)

    def _footer(self, w: int, row: int) -> str:
        if self.mode == "form":
            specs = [("Enter Next", "form_next", True), ("Esc Back", "form_back", False)]
            hint = "type value · empty = default"
        elif self.mode == "out":
            specs = [("? Help", "help", False), ("l History", "history", False), ("q Back", "back", False)]
            hint = "★ quick pick"
        else:
            specs = [("? Help", "help", False), ("q Quit", "quit", False)]
            hint = "j/k or click a row · ★ quick pick"
        rendered = self._buttons(specs, row, 0, w)
        col = visible_len(rendered)
        if col + len(hint) + 2 <= w:
            rendered += f"{SKY}{hint}{RESET}"
        return rendered

    # ----------------------------------------------------------------- boxes
    def _box(self, title: str, width: int, height: int, body: List[str], color: str) -> List[str]:
        title = clip_plain(title, max(1, width - 6))
        prefix = f"╭─ {title} "
        fill = max(0, width - visible_len(prefix) - 1)
        lines = [f"{color}{prefix}{'─' * fill}╮{RESET}"]
        inner = max(1, width - 4)
        for i in range(max(0, height - 2)):
            content = body[i] if i < len(body) else ""
            content = _clip_ansi(content, inner)
            content += " " * max(0, inner - visible_len(content))
            lines.append(f"{color}│{RESET} {content} {color}│{RESET}")
        if height >= 2:
            lines.append(f"{color}╰{'─' * max(0, width - 2)}╯{RESET}")
        return lines

    # ----------------------------------------------------------------- table
    @staticmethod
    def _columns(w: int):
        idw = min(24, max(18, w // 4))
        numw, osw, privw = 3, 7, 6
        base = 30 + idw  # leading/mark/num/id/os/priv/diff plus separators
        show_use = w >= 76
        if show_use:
            remaining = max(16, w - base - 1)
            namew = max(10, remaining // 2)
            usew = max(8, remaining - namew)
        else:
            namew = max(10, w - base)
            usew = 0
        return idw, namew, usew, numw, show_use

    def _table_body(self, inner: int, body_h: int, start_row: int) -> List[str]:
        items = self.visible()
        idw, namew, usew, numw, show_use = self._columns(inner)
        head = (
            f" {'':<1} {'#':>{numw}} {'ID':<{idw}} {'OS':<7} {'PRIV':<6} {'DIFF':<6} {'TECHNIQUE':<{namew}}"
            + (f" {'USE WHEN':<{usew}}" if show_use else "")
        )
        rows = [f"{SKY}{BOLD}{head[:inner]}{RESET}"]
        item_rows = max(0, body_h - 1)
        if not items:
            rows.append(f"{MUTED}no modules for this filter{RESET}")
            return rows[:body_h]
        start = 0
        if len(items) > item_rows:
            start = max(0, min(self.cursor - item_rows // 2, len(items) - item_rows))
        for n in range(start, min(len(items), start + item_rows)):
            t = items[n]
            mark = "*" if t.id in QUICK_PICKS else " "
            prefix = f" {mark} {n + 1:>{numw}} {clip_plain(t.id, idw):<{idw}} "
            ospart = f"{t.platform:<7} "
            privpart = f"{t.privilege:<6} "
            diffpart = f"{t.difficulty_label:<6} "
            rest = f"{clip_plain(t.name, namew):<{namew}}"
            if show_use:
                rest += f" {clip_plain(BEST_FOR.get(t.id, ''), usew):<{usew}}"
            plain = (prefix + ospart + privpart + diffpart + rest + " " * max(0, inner))[:inner]
            self.hits.append((start_row + (n - start), 0, inner + 4, f"row:{n}"))
            if n == self.cursor:
                rows.append(f"{SEL_BG}{SEL_FG}{BOLD}{plain}{RESET}")
            else:
                stripe = ZEBRA if n % 2 == 0 else ""
                markcolor = AMBER if t.id in QUICK_PICKS else FAINT
                oscolor = OS_COLORS.get(t.platform, CYAN)
                privcolor = PRIV_COLORS.get(t.privilege, GREEN)
                diffcolor = DIFF_COLORS.get(t.difficulty, TEXT)
                usetxt = clip_plain(BEST_FOR.get(t.id, ""), usew) if show_use else ""
                body = (
                    f"{stripe}{TEXT} {markcolor}{mark}{TEXT} "
                    f"{BLUE}{n + 1:>{numw}}{TEXT} "
                    f"{oscolor}{clip_plain(t.id, idw):<{idw}}{TEXT} "
                    f"{oscolor}{t.platform:<7}{TEXT} "
                    f"{privcolor}{t.privilege:<6}{TEXT} "
                    f"{diffcolor}{t.difficulty_label:<6}{TEXT} "
                    f"{WHITE}{clip_plain(t.name, namew):<{namew}}{TEXT}"
                )
                if show_use:
                    body += f" {SKY}{usetxt:<{usew}}{TEXT}"
                pad = " " * max(0, inner - visible_len(body))
                rows.append(f"{body}{pad}{RESET}")
        return rows[:body_h]

    # ---------------------------------------------------------------- panels
    def _log(self, tag: str, text: str, tag_color: str, inner: int, text_color: str = TEXT) -> str:
        stamp = datetime.now().strftime("%H:%M:%S")
        prefix_plain = f"{stamp}  {tag:<8} "
        room = max(4, inner - len(prefix_plain))
        return (
            f"{FAINT}{stamp}{RESET}  {tag_color}{tag:<8}{RESET} "
            f"{text_color}{clip_plain(text, room)}{RESET}"
        )

    def _detail_body(self, inner: int, body_h: int) -> List[str]:
        rows: List[str] = []
        if self.mode == "out":
            block: List[str] = [
                self._log(
                    "module",
                    f"{self.tech.id} [{self.action}] {self.view_kind}",
                    ACCENT,
                    inner,
                    WHITE,
                )
            ]
            for raw in self.out_text.splitlines():
                line = raw.replace("\r", "").replace("\t", "    ")
                if line.startswith(("#", "::")):
                    block.append(self._log("note", line, AMBER, inner, ORANGE))
                elif not line.strip():
                    block.append("")
                else:
                    block.append(self._log("cmd", line, BLUE, inner, WHITE))
            limit = max(1, body_h - (1 if self.message else 0))
            max_scroll = max(0, len(block) - limit)
            self.out_scroll = max(0, min(self.out_scroll, max_scroll))
            rows.extend(block[self.out_scroll:self.out_scroll + limit])
            if self.out_scroll > 0 and rows:
                marker = f"{MUTED}… lines {self.out_scroll + 1}-{min(len(block), self.out_scroll + limit)} of {len(block)}{RESET}"
                rows[-1] = marker
        else:
            tech = self.current()
            if tech is None:
                rows.append(self._log("system", "no module selected", MUTED, inner))
            else:
                rows.append(self._log("system", f"{tech.id} — {tech.name}", ACCENT, inner, WHITE))
                keys = ", ".join(p.key for p in tech.params) or "none"
                rows.append(
                    self._log(
                        "info",
                        f"platform {tech.platform} · privilege {tech.privilege} · "
                        f"difficulty {tech.difficulty_label} · inputs {keys}",
                        CYAN,
                        inner,
                        SKY,
                    )
                )
                for ln in wrap_plain(tech.summary, max(10, inner - 18))[: max(1, body_h - 4)]:
                    rows.append(self._log("info", ln, GREEN, inner, WHITE))
                if self.mode == "form":
                    for idx, p in enumerate(tech.params):
                        active = idx == self.field_index
                        value = self.buffer if active else self.values.get(p.key, p.default)
                        marker = f"{AMBER}{BOLD}▸{RESET}" if active else " "
                        keycolor = AMBER + BOLD if active else CYAN
                        valcolor = WHITE if active else LIME
                        rows.append(
                            f"  {marker} {keycolor}{p.key:<14}{RESET} "
                            f"{valcolor}{clip_plain(value, max(1, inner - 20))}{RESET}"
                        )
        if self.message:
            color = GREEN if self.message_kind == "ok" else RED if self.message_kind == "error" else AMBER
            rows.append(f"{color}{clip_plain(self.message, max(4, inner))}{RESET}")
        return rows[:body_h]

    # --------------------------------------------------------------- dialogs
    def _render_view(self, w: int, h: int) -> List[str]:
        base = self._compose(w, h)
        title, lines = self.view or ("", [])
        bw = min(w - 4, 78)
        bh = min(h - 3, len(lines) + 3)
        top_row = max(0, (h - bh) // 2)
        left = max(0, (w - bw) // 2)
        styled: List[str] = []
        for raw in lines:
            text = str(raw).replace("\r", "")
            if text and not text.startswith(" ") and (text.isupper() or text.endswith(":")):
                color = AMBER + BOLD
            elif any(k in text for k in ("[ok]", "INSTALLED", " OK ", "completed")):
                color = GREEN
            elif any(k in text for k in ("[!!]", "[--]", "FAIL", "NOT INSTALLED")):
                color = RED
            elif text.startswith("  "):
                color = SKY
            else:
                color = TEXT
            styled.append(f"{color}{text}{RESET}")
        dialog = self._box(title, bw, bh, styled, ACCENT)
        out = list(base)
        for i, row in enumerate(dialog):
            if top_row + i < h:
                out[top_row + i] = " " * left + _clip_ansi(row, bw) + " " * max(0, w - left - bw)
        self.hits = [(r, 0, w, "view_close") for r in range(h)]
        return out

    def _editable(self, text: str, cursor: int, avail: int) -> str:
        start = 0 if len(text) + 1 <= avail else max(0, cursor - avail + 2)
        chunk = text[start:start + avail]
        rel = max(0, cursor - start)
        if rel >= len(chunk):
            return f"{TEXT}{chunk}{REV} {RESET}"
        return f"{TEXT}{chunk[:rel]}{REV}{chunk[rel]}{RESET}{TEXT}{chunk[rel + 1:]}{RESET}"

    # -------------------------------------------------------------- key map
    def handle_key(self, key: str) -> bool:
        if key == "CTRL_C":
            return False
        if key.startswith("MOUSE:"):
            return self._handle_mouse(key)
        if self.pending is not None:
            if key.lower() == "y":
                action = self.pending
                self.pending = None
                self.execute_action(action)
            elif key.lower() in ("n", "ESC"):
                self.pending = None
                self.set_message("cancelled")
            return True
        if self.mode == "list":
            return self._key_list(key)
        if self.mode == "form":
            return self._key_form(key)
        if self.mode == "out":
            return self._key_out(key)
        return self._key_view(key)

    def _handle_mouse(self, key: str) -> bool:
        parts = key.split(":")
        if len(parts) != 4:
            return True
        try:
            btn, x, y = int(parts[1]), int(parts[2]), int(parts[3])
        except ValueError:
            return True
        if btn in (64, 65):
            if self.mode in ("list", "out"):
                self.handle_key("k" if btn == 64 else "j")
            return True
        if btn != 0:
            return True
        row, col = y - 1, x - 1
        for r0, c0, c1, action in reversed(self.hits):
            if r0 == row and c0 <= col < c1:
                return self._click(action)
        return True

    def _click(self, action: str) -> bool:
        if action.startswith("confirm:"):
            kind = action.split(":", 1)[1]
            pending = self.pending
            self.pending = None
            if kind == "y" and pending:
                self.execute_action(pending)
            else:
                self.set_message("cancelled")
            return True
        if action == "view_close":
            self.mode = self.view_back
            self.set_message("")
            return True
        if action.startswith("tab:"):
            platform = action.split(":", 1)[1]
            other = "windows" if self.host_platform == "linux" else "linux"
            if platform in ("all", self.host_platform, other):
                self.filter_platform = platform
                self.cursor = 0
                if self.mode == "out":
                    self.mode = "list"
                self.set_message("")
            return True
        if action.startswith("row:"):
            try:
                n = int(action.split(":", 1)[1])
            except ValueError:
                return True
            items = self.visible()
            if 0 <= n < len(items):
                if n == self.cursor and self.mode in ("list", "out"):
                    self.mode = "list"
                    self.start_form()
                else:
                    self.cursor = n
                    self.mode = "list"
                    self.set_message("")
            return True
        if action == "open":
            if self.mode == "list" and self.current():
                self.start_form()
        elif action == "filter":
            if self.mode == "list":
                self.cycle_filter()
        elif action == "help":
            self.open_help()
        elif action == "history":
            if self.mode in ("list", "out"):
                self.open_logs()
        elif action == "quit":
            if self.mode == "list":
                return False
            self.mode = "list"
        elif action == "back":
            if self.mode == "out":
                self.mode = "list"
                self.set_message("")
        elif action == "form_next":
            if self.mode == "form":
                self.handle_key("ENTER")
        elif action == "form_back":
            if self.mode == "form":
                self.handle_key("ESC")
        elif action == "copy":
            if self.mode == "out":
                self.copy_out()
        elif action == "generate":
            if self.mode == "out":
                self.generate()
        elif action == "toggle_kind":
            if self.mode == "out":
                self.view_kind = "script" if self.view_kind == "commands" else "commands"
                self.reload_out()
                self.set_message("")
        elif action == "toggle_action":
            if self.mode == "out":
                self.action = "remove" if self.action == "install" else "install"
                self.reload_out()
                self.set_message("")
        elif action in ("install", "remove"):
            if self.mode == "out":
                self.request_action(action)
        elif action == "status":
            if self.mode == "out":
                self.status()
        return True

    def _key_list(self, key: str) -> bool:
        items = self.visible()
        if key in ("j", "DOWN"):
            if items:
                self.cursor = min(len(items) - 1, self.cursor + 1)
        elif key in ("k", "UP"):
            self.cursor = max(0, self.cursor - 1)
        elif key == "a":
            self.cycle_filter()
        elif key in ("ENTER", "e"):
            if self.current():
                self.start_form()
        elif key == "?":
            self.open_help()
        elif key in ("q", "Q"):
            return False
        return True

    def _key_form(self, key: str) -> bool:
        params = self.tech.params
        if key == "ESC":
            self.mode = "list"
            self.set_message("")
            return True
        if key in ("ENTER", "TAB"):
            self.values[params[self.field_index].key] = self.buffer
            self.field_index += 1
            if self.field_index >= len(params):
                self.finish_form()
            else:
                self.buffer = self.values.get(params[self.field_index].key, params[self.field_index].default)
                self.cursor_pos = len(self.buffer)
                self.set_message("")
            return True
        if key == "BACKSPACE":
            if self.cursor_pos > 0:
                self.buffer = self.buffer[:self.cursor_pos - 1] + self.buffer[self.cursor_pos:]
                self.cursor_pos -= 1
        elif key == "CTRL_U":
            self.buffer, self.cursor_pos = "", 0
        elif key in ("LEFT", "RIGHT", "HOME", "END"):
            if key == "LEFT":
                self.cursor_pos = max(0, self.cursor_pos - 1)
            elif key == "RIGHT":
                self.cursor_pos = min(len(self.buffer), self.cursor_pos + 1)
            elif key == "HOME":
                self.cursor_pos = 0
            else:
                self.cursor_pos = len(self.buffer)
        elif len(key) == 1 and key.isprintable():
            self.buffer = self.buffer[:self.cursor_pos] + key + self.buffer[self.cursor_pos:]
            self.cursor_pos += 1
        return True

    def _key_out(self, key: str) -> bool:
        if key in ("q", "Q", "ESC"):
            self.mode = "list"
            self.set_message("")
        elif key in ("j", "DOWN"):
            self.out_scroll += 1
        elif key in ("k", "UP"):
            self.out_scroll = max(0, self.out_scroll - 1)
        elif key == "t":
            self.action = "remove" if self.action == "install" else "install"
            self.reload_out()
            self.set_message("")
        elif key == "p":
            self.view_kind = "script" if self.view_kind == "commands" else "commands"
            self.reload_out()
            self.set_message("")
        elif key == "c":
            self.copy_out()
        elif key == "g":
            self.generate()
        elif key in ("i", "r"):
            self.request_action("install" if key == "i" else "remove")
        elif key == "s":
            self.status()
        elif key == "l":
            self.open_logs()
        elif key == "?":
            self.open_help()
        return True

    def _key_view(self, key: str) -> bool:
        if key in ("q", "ENTER"):
            self.mode = self.view_back
            self.set_message("")
        elif key == "ESC":
            self.mode = "list"
            self.set_message("")
        return True

    # --------------------------------------------------------------- actions
    def start_form(self) -> None:
        self.tech = self.current()
        self.values = dict(self.tech.defaults())
        self.field_index = 0
        param = self.tech.params[0] if self.tech.params else None
        self.buffer = self.values.get(param.key, param.default) if param else ""
        self.cursor_pos = len(self.buffer)
        self.action = "install"
        self.view_kind = "commands"
        self.mode = "form"
        if not self.tech.params:
            self.finish_form()
        self.set_message("")

    def finish_form(self) -> None:
        tech = self.tech
        params, raw_errors = resolve_params(tech, self.values)
        errors = list(raw_errors) + tech.validate(params, self.action)
        if errors:
            self.field_index = 0
            first = params[0] if params else None
            self.buffer = self.values.get(first.key, first.default) if first else ""
            self.cursor_pos = len(self.buffer)
            self.set_message("Invalid: " + "; ".join(errors), "error")
            self.mode = "form"
            return
        self.out_params = params
        self.mode = "out"
        self.reload_out()
        self.set_message("")

    def reload_out(self) -> None:
        self.out_scroll = 0
        try:
            if self.view_kind == "commands":
                self.out_text = render_commands(self.tech, self.action, self.out_params)
            else:
                self.out_text = preview_script(self.tech, self.action, self.out_params)
        except Exception as exc:  # noqa: BLE001 - keep UI alive
            self.out_text = f"error: {exc}"

    def copy_out(self) -> None:
        if not self.out_text:
            self.set_message("nothing to copy", "warn")
            return
        mechanism = copy_to_clipboard(self.out_text)
        self.set_message(f"copied ({mechanism})", "ok")

    def generate(self) -> None:
        from pathlib import Path
        out_dir = str(Path(self.ctx.cwd) / "generated")
        written, errors, _ = write_scripts(self.tech, self.out_params, "both", out_dir, self.ctx)
        if errors:
            self.set_message("generation error: " + "; ".join(errors), "error")
            return
        names = [Path(p).name for _a, p in written]
        self.set_message("generated " + ", ".join(names) + f" in {out_dir}", "ok")

    def request_action(self, action: str) -> None:
        params, raw_errors = resolve_params(self.tech, self.values)
        errors = list(raw_errors) + self.tech.validate(params, action)
        if errors:
            self.set_message("Invalid: " + "; ".join(errors), "error")
            return
        if self.tech.platform != self.ctx.platform:
            self.set_message(f"{self.tech.id} targets {self.tech.platform}; copy/generate its script instead.", "warn")
            return
        if self.tech.privilege in ("root", "admin") and not self.ctx.is_privileged:
            self.set_message(PRIVILEGE_HINT[self.tech.privilege], "warn")
            return
        self.out_params = params
        self.pending = action
        self.set_message(f"{action.capitalize()} {self.tech.id} on this host? [y/N]", "warn")

    def execute_action(self, action: str) -> None:
        result = run_action(self.ctx, self.tech, action, self.out_params)
        lines = [f"[{'OK' if result.success else 'FAILED'}] {result.message}", ""]
        for step in result.results:
            lines.append(f"{'[ok]' if step.ok else '[!!]'} {step.description}")
            if step.output:
                lines.extend("    " + x for x in step.output.splitlines()[:4])
        self.show_view(f"{action.capitalize()} · {self.tech.id}", lines)

    def status(self) -> None:
        params, raw_errors = resolve_params(self.tech, self.values)
        vr = verify_technique(self.ctx, self.tech, params, raw_errors)
        lines = [f"{'INSTALLED' if vr.installed else 'NOT INSTALLED'} - {vr.message}", ""]
        for step in vr.results:
            lines.append(f"{'[ok]' if step.ok else '[--]'} {step.description}")
        self.show_view(f"Status · {self.tech.id}", lines)

    def open_logs(self) -> None:
        entries = read_history(self.ctx, 100)
        lines = []
        for e in reversed(entries):
            lines.append(
                f"{'OK' if e.get('success') else 'FAIL':<5} {str(e.get('action','')):<7} "
                f"{str(e.get('technique','')):<22} {e.get('message','')}"
            )
        self.show_view("Action History", lines or ["No history yet."])

    def open_help(self) -> None:
        self.show_view("Help", [
            "PLAYBOOK",
            "  mouse    click tabs, module rows and buttons (Yes/No too)",
            "  sort     easiest -> expert (difficulty: easy/medium/hard/expert)",
            "  j/k      move between techniques",
            "  *        quick pick (common first choice for that OS)",
            "  a        cycle filter: this OS / all / other OS",
            "  Enter    edit the selected technique's inputs",
            "",
            "INPUTS",
            "  type     enter a value; empty keeps the default",
            "  Enter/Tab next input · Ctrl-U clear · Esc back",
            "",
            "OUTPUT",
            "  c        copy commands to clipboard",
            "  g        write install + remove scripts to ./generated/",
            "  p        switch commands / full script · t install/remove",
            "  j/k      scroll the output panel",
            "  i/r/s    install / remove / status (this host only)",
            "  l        history · q back · ? help",
        ])

    def show_view(self, title: str, lines: List[str]) -> None:
        self.view = (title, lines)
        self.view_back = self.mode
        self.mode = "view"
        self.set_message("")


def run_tui(ctx) -> int:
    import sys

    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        print("sairento tui requires an interactive terminal. Try: sairento list", file=sys.stderr)
        return 2
    return Tui(ctx).run()
