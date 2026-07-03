#!/usr/bin/env python3
import argparse
import json
import os
import urllib.parse
import urllib.request


QUARK_BASE = os.getenv("QUARK_BASE", "https://drive-pc.quark.cn")
ENV_FILE = os.getenv("QUARK_WORKFLOW_ENV", "/etc/quark-workflow.env")


def read_env_value(name):
    value = os.getenv(name, "").strip()
    if value:
        return value
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, raw = line.split("=", 1)
                if key == name:
                    return raw.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return ""


def request_json(url, cookie):
    req = urllib.request.Request(url, headers={
        "Cookie": cookie,
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json, text/plain, */*",
        "Origin": "https://pan.quark.cn",
        "Referer": "https://pan.quark.cn/",
    })
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def main():
    parser = argparse.ArgumentParser(description="Find a top-level Quark Drive folder fid by name.")
    parser.add_argument("folder", nargs="?", default=os.getenv("QUARK_MOVIES_NAME", "movies"))
    parser.add_argument("--parent-fid", default="0")
    args = parser.parse_args()

    cookie = read_env_value("QUARK_COOKIE")
    if not cookie:
        raise SystemExit("QUARK_COOKIE is missing. Configure /etc/quark-workflow.env first.")

    params = {
        "pr": "ucpro",
        "fr": "pc",
        "pdir_fid": args.parent_fid,
        "_page": "1",
        "_size": "200",
        "_fetch_total": "1",
        "_fetch_sub_dirs": "0",
        "_sort": "file_type:asc,updated_at:desc",
    }
    data = request_json(f"{QUARK_BASE}/1/clouddrive/file/sort?{urllib.parse.urlencode(params)}", cookie)
    if data.get("code") not in (None, 0) or data.get("status") not in (None, 200):
        print(json.dumps(data, ensure_ascii=False, indent=2))
        raise SystemExit("Quark file list request failed.")

    wanted = args.folder.casefold()
    matches = []
    for item in ((data.get("data") or {}).get("list") or []):
        if not item.get("dir"):
            continue
        name = str(item.get("file_name") or "")
        if name.casefold() == wanted:
            matches.append({"file_name": name, "fid": item.get("fid")})

    if not matches:
        folders = [
            {"file_name": str(item.get("file_name") or ""), "fid": item.get("fid")}
            for item in ((data.get("data") or {}).get("list") or [])
            if item.get("dir")
        ]
        print(json.dumps({"found": False, "folder": args.folder, "folders": folders}, ensure_ascii=False, indent=2))
        raise SystemExit(2)

    print(json.dumps({"found": True, "folder": args.folder, "matches": matches}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
