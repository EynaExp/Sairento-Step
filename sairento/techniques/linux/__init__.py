"""Built-in Linux persistence techniques."""

from .cron import CronSystemTechnique, CronUserTechnique
from .ld_preload import LdPreloadTechnique
from .pam_exec import PamExecTechnique
from .profile_d import ProfileDTechnique
from .shell_rc import ShellRcTechnique
from .systemd import SystemdSystemTechnique, SystemdUserTechnique
from .xdg_autostart import XdgAutostartTechnique

LINUX_TECHNIQUES = [
    CronUserTechnique(),
    CronSystemTechnique(),
    SystemdSystemTechnique(),
    SystemdUserTechnique(),
    ShellRcTechnique(),
    XdgAutostartTechnique(),
    ProfileDTechnique(),
    LdPreloadTechnique(),
    PamExecTechnique(),
]
