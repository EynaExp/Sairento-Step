"""Built-in Windows persistence techniques (legacy v2.0 batch suite + extensions)."""

from .accessibility import AccessibilityTechnique
from .appinit import AppInitTechnique
from .com_hijack import ComHijackTechnique
from .env_var import EnvVarTechnique
from .ifeo import IfeoTechnique
from .netsh import NetshHelperTechnique
from .office_addin import OfficeAddinTechnique
from .onedrive_dll import OneDriveDllTechnique
from .powershell_profile import PowerShellProfileTechnique
from .protocol_handler import ProtocolHandlerTechnique
from .run_key import RunKeyHkcuTechnique, RunKeyHklmTechnique
from .schtask import SchtaskTechnique
from .screensaver import ScreenSaverTechnique
from .service import ServiceTechnique
from .silent_process_exit import SilentProcessExitTechnique
from .startup import StartupFolderTechnique
from .url_file import UrlFileTechnique
from .werfault import WerfaultTechnique
from .win_update import WinUpdateInjectorTechnique
from .winlogon import WinlogonTechnique
from .wmi import WmiTechnique

WINDOWS_TECHNIQUES = [
    RunKeyHkcuTechnique(),
    RunKeyHklmTechnique(),
    EnvVarTechnique(),
    ScreenSaverTechnique(),
    UrlFileTechnique(),
    WerfaultTechnique(),
    ProtocolHandlerTechnique(),
    WmiTechnique(),
    SchtaskTechnique(),
    StartupFolderTechnique(),
    IfeoTechnique(),
    AppInitTechnique(),
    ServiceTechnique(),
    WinlogonTechnique(),
    NetshHelperTechnique(),
    AccessibilityTechnique(),
    WinUpdateInjectorTechnique(),
    OneDriveDllTechnique(),
    ComHijackTechnique(),
    SilentProcessExitTechnique(),
    PowerShellProfileTechnique(),
    OfficeAddinTechnique(),
]
