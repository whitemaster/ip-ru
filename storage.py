"""Private accounting folder checks for POSIX and Windows."""

import os
import subprocess
from pathlib import Path

# Use the built-in Windows PowerShell 5.1 and .NET Framework. Pass the path
# as data, never as part of the script. Apply a protected DACL at creation.
_WINDOWS_FOLDER = r"""
$ErrorActionPreference = 'Stop'
$path = $env:IP_PRIVATE_PATH
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User
if (![IO.Directory]::Exists($path)) {
    $security = New-Object Security.AccessControl.DirectorySecurity
    $security.SetSecurityDescriptorSddlForm("D:P(A;OICI;FA;;;$($sid.Value))")
    [void][IO.Directory]::CreateDirectory($path, $security)
}
$acl = [IO.Directory]::GetAccessControl($path)
if (!$acl.AreAccessRulesProtected) { exit 1 }
$full = $false
foreach ($rule in $acl.GetAccessRules($true, $true, [Security.Principal.SecurityIdentifier])) {
    if ($rule.AccessControlType -ne 'Allow') { continue }
    if ($rule.IdentityReference.Value -ne $sid.Value) { exit 1 }
    if ($rule.FileSystemRights -eq 'FullControl' -and
        $rule.InheritanceFlags.HasFlag([Security.AccessControl.InheritanceFlags]::ContainerInherit) -and
        $rule.InheritanceFlags.HasFlag([Security.AccessControl.InheritanceFlags]::ObjectInherit)) {
        $full = $true
    }
}
if (!$full) { exit 1 }
"""


def default_folder():
    if os.name == "nt":
        return Path(os.environ["LOCALAPPDATA"]) / "ip-ru" / "default"
    return Path.home() / ".local" / "share" / "ip-ru" / "default"


def check_private(folder, create=False):
    if not folder.exists() and not create:
        return
    if os.name == "nt":
        shell = (
            Path(os.environ["SystemRoot"])
            / "System32/WindowsPowerShell/v1.0/powershell.exe"
        )
        result = subprocess.run(
            [str(shell), "-NoProfile", "-NonInteractive", "-Command", _WINDOWS_FOLDER],
            env={**os.environ, "IP_PRIVATE_PATH": str(folder)},
            capture_output=True,
            timeout=30,
        )
        if result.returncode:
            raise ValueError(
                "Нужна отдельная папка NTFS с доступом только для текущего пользователя. Позвольте помощнику создать новую папку."
            )
    else:
        if create:
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        if folder.stat().st_mode & 0o077:
            raise ValueError("Требуется отдельный закрытый каталог 0700")
