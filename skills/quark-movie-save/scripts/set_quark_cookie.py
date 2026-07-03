#!/usr/bin/env python3
import getpass
import os
import stat
import subprocess
from pathlib import Path


ENV_PATH = Path("/etc/quark-workflow.env")


def systemd_quote(value: str) -> str:
    return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'


def update_env(path: Path, key: str, value: str):
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    new_line = f"{key}={systemd_quote(value)}"
    replaced = False
    out = []
    for line in lines:
        if line.startswith(f"{key}="):
            out.append(new_line)
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(new_line)
    path.write_text("\n".join(out) + "\n", encoding="utf-8")
    os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)


def main():
    cookie = getpass.getpass("Paste QUARK_COOKIE, then press Enter: ").strip()
    if not cookie:
        raise SystemExit("empty cookie; nothing changed")
    update_env(ENV_PATH, "QUARK_COOKIE", cookie)
    subprocess.run(["systemctl", "restart", "quark-workflow.service"], check=True)
    subprocess.run(["systemctl", "is-active", "quark-workflow.service"], check=True)
    print("QUARK_COOKIE updated and quark-workflow.service restarted.")


if __name__ == "__main__":
    main()
