import os
import pwd
import sys
from pathlib import Path


if len(sys.argv) < 2:
    raise SystemExit("A container command is required")

app_user = pwd.getpwnam("appuser")
if os.geteuid() == 0:
    report_directory = Path("/app/storage/reports")
    report_directory.mkdir(parents=True, exist_ok=True)
    os.chown(report_directory, app_user.pw_uid, app_user.pw_gid)
    os.setgid(app_user.pw_gid)
    os.setuid(app_user.pw_uid)
elif os.geteuid() != app_user.pw_uid:
    raise PermissionError("Container must run as root or appuser")

os.execvpe(sys.argv[1], sys.argv[1:], os.environ)
