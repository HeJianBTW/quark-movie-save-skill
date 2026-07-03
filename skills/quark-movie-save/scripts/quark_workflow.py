#!/usr/bin/env python3
import argparse
import json
import os
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


RESOURCE_BASE = os.getenv("RESOURCE_BASE", "https://pan.365wp.top")
QUARK_BASE = os.getenv("QUARK_BASE", "https://drive-pc.quark.cn")
DEFAULT_SAVE_DIR_FID = os.getenv("QUARK_SAVE_DIR_FID", "0")
DEFAULT_TIMEOUT = float(os.getenv("REQUEST_TIMEOUT", "30"))
QUARK_PC_UA = os.getenv(
    "QUARK_PC_UA",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/126.0.0.0 Safari/537.36",
)


class WorkflowError(Exception):
    def __init__(self, message, status=400, detail=None):
        super().__init__(message)
        self.status = status
        self.detail = detail


def env(name, default=""):
    return os.getenv(name, default).strip()


def request_json(method, url, *, payload=None, headers=None, timeout=DEFAULT_TIMEOUT):
    data = None
    merged = {
        "User-Agent": "Mozilla/5.0 quark-workflow/1.0",
        "Accept": "application/json, text/plain, */*",
    }
    if headers:
        merged.update(headers)
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        merged.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, headers=merged, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            text = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                raise WorkflowError("remote returned non-json response", 502, text[:500])
            return parsed
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        raise WorkflowError(f"http {exc.code} from upstream", 502, text[:500])
    except urllib.error.URLError as exc:
        raise WorkflowError(f"upstream request failed: {exc.reason}", 502)


def quark_headers(referer="https://pan.quark.cn/"):
    cookie = env("QUARK_COOKIE")
    if not cookie:
        raise WorkflowError("QUARK_COOKIE is not configured", 503)
    return {
        "Cookie": cookie,
        "User-Agent": QUARK_PC_UA,
        "Accept": "application/json, text/plain, */*",
        "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
        "Origin": "https://pan.quark.cn",
        "Referer": referer,
        "Sec-Fetch-Dest": "empty",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Site": "same-site",
    }


def quark_url(path, params=None):
    merged = {"pr": "ucpro", "fr": "pc"}
    if params:
        merged.update(params)
    return f"{QUARK_BASE}{path}?{urllib.parse.urlencode(merged)}"


def extract_pwd_id(share_url):
    path = urllib.parse.urlparse(share_url).path
    parts = [p for p in path.split("/") if p]
    if len(parts) >= 2 and parts[-2] == "s":
        return parts[-1]
    if parts:
        return parts[-1]
    raise WorkflowError("invalid quark share_url")


def search_resource(keyword, disk_type="", page=1, page_size=10):
    params = {
        "keyword": keyword,
        "page": str(page),
        "pageSize": str(page_size),
    }
    if disk_type:
        params["disk_type"] = disk_type
    url = f"{RESOURCE_BASE}/api/interface/search?{urllib.parse.urlencode(params)}"
    return request_json("GET", url)


def extract_share(encrypted_url):
    url = f"{RESOURCE_BASE}/api/transfer-share/transfer-share"
    return request_json("POST", url, payload={"encrypted_url": encrypted_url})


def token_for_share(pwd_id, passcode=""):
    url = quark_url("/1/clouddrive/share/sharepage/token")
    payload = {
        "pwd_id": pwd_id,
        "passcode": passcode or "",
        "support_visit_limit_private_share": True,
    }
    return request_json("POST", url, payload=payload, headers=quark_headers(f"https://pan.quark.cn/s/{pwd_id}"))


def detail_for_share(pwd_id, stoken, pdir_fid="0", page=1, size=50):
    params = {
        "ver": "2",
        "pwd_id": pwd_id,
        "stoken": stoken,
        "pdir_fid": pdir_fid,
        "force": "0",
        "_page": str(page),
        "_size": str(size),
        "_fetch_banner": "1" if pdir_fid == "0" else "0",
        "_fetch_share": "1" if pdir_fid == "0" else "0",
        "fetch_relate_conversation": "1" if pdir_fid == "0" else "0",
        "_fetch_total": "1",
    }
    url = quark_url("/1/clouddrive/share/sharepage/detail", params)
    return request_json("GET", url, headers=quark_headers(f"https://pan.quark.cn/s/{pwd_id}"))


def collect_top_items(detail):
    data = detail.get("data") or {}
    items = data.get("list") or []
    selected = []
    tokens = []
    for item in items:
        fid = item.get("fid")
        if not fid:
            continue
        selected.append(fid)
        token = item.get("share_fid_token") or item.get("fid_token")
        if token:
            tokens.append(token)
    share = data.get("share") or {}
    first_fid = share.get("first_fid")
    if not selected and first_fid:
        selected.append(first_fid)
    return selected, tokens


def summarize_upstream_error(resp):
    code = resp.get("code")
    message = str(resp.get("message") or resp.get("msg") or "")
    status = resp.get("status")
    text = f"{code} {message}".lower()
    if "guest" in text or "login" in text or "登录" in message:
        diagnosis = (
            "save endpoint did not accept the current login context; "
            "file-list reads may still work with the same cookie"
        )
    elif "risk" in text or "风控" in message or "封禁" in message or "违规" in message:
        diagnosis = "quark account or request was blocked by upstream risk control"
    else:
        diagnosis = "upstream save request failed"
    return {"status": status, "code": code, "message": message, "diagnosis": diagnosis}


def save_share(share_url, *, passcode="", to_pdir_fid=None, fid_list=None, fid_token_list=None):
    pwd_id = extract_pwd_id(share_url)
    token = token_for_share(pwd_id, passcode)
    stoken = ((token.get("data") or {}).get("stoken") or "").strip()
    if not stoken:
        raise WorkflowError("failed to get stoken", 502, token)

    detail = detail_for_share(pwd_id, stoken)
    auto_fids, auto_tokens = collect_top_items(detail)
    fids = fid_list or auto_fids
    tokens = fid_token_list if fid_token_list is not None else auto_tokens
    if not fids:
        raise WorkflowError("no file ids found in share detail", 502, detail)

    payload = {
        "pwd_id": pwd_id,
        "stoken": stoken,
        "pdir_fid": "0",
        "fid_list": fids,
        "fid_token_list": tokens,
        "to_pdir_fid": to_pdir_fid if to_pdir_fid is not None else DEFAULT_SAVE_DIR_FID,
        "scene": "link",
    }
    save_url = quark_url("/1/clouddrive/share/sharepage/save")
    save = request_json("POST", save_url, payload=payload, headers=quark_headers(f"https://pan.quark.cn/s/{pwd_id}"))
    save_error = None
    if save.get("code") not in (None, 0) or (save.get("status") not in (None, 200)):
        save_error = summarize_upstream_error(save)
    return {
        "pwd_id": pwd_id,
        "share_url": share_url,
        "selected_fids": fids,
        "selected_token_count": len(tokens),
        "token_title": (token.get("data") or {}).get("title"),
        "detail_total": (detail.get("metadata") or {}).get("_total"),
        "save_error": save_error,
        "save": save,
    }


def task_status(task_id):
    if not task_id:
        raise WorkflowError("task_id is required")
    params = {"task_id": task_id}
    url = quark_url("/1/clouddrive/task", params)
    return request_json("GET", url, headers=quark_headers())


def search_extract_save(keyword, disk_type="quark", index=0, page_size=5, to_pdir_fid=None):
    search = search_resource(keyword, disk_type=disk_type, page_size=page_size)
    items = ((search.get("data") or {}).get("list") or [])
    if not items:
        raise WorkflowError("no search result found", 404, search)
    if index < 0 or index >= len(items):
        raise WorkflowError("index out of range", 400)
    picked = items[index]
    extracted = extract_share(picked["url"])
    share_url = ((extracted.get("data") or {}).get("share_url") or "").strip()
    if not share_url:
        raise WorkflowError("extract did not return share_url", 502, extracted)
    saved = save_share(share_url, to_pdir_fid=to_pdir_fid)
    return {"picked": picked, "extracted": extracted, "saved": saved}


def public_result(obj):
    # Avoid returning raw cookies or request headers if an upstream echoes them.
    return obj


class Handler(BaseHTTPRequestHandler):
    server_version = "QuarkWorkflow/1.0"

    def do_GET(self):
        try:
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/health":
                self.reply({"ok": True, "service": "quark-workflow"})
            elif parsed.path == "/search":
                self.require_auth()
                self.reply(search_resource(
                    self.one(qs, "keyword", required=True),
                    disk_type=self.one(qs, "disk_type", default=""),
                    page=int(self.one(qs, "page", default="1")),
                    page_size=int(self.one(qs, "pageSize", default="10")),
                ))
            elif parsed.path == "/share/token":
                self.require_auth()
                self.reply(token_for_share(
                    self.one(qs, "pwd_id", required=True),
                    passcode=self.one(qs, "passcode", default=""),
                ))
            else:
                raise WorkflowError("not found", 404)
        except Exception as exc:
            self.reply_error(exc)

    def do_POST(self):
        try:
            self.require_auth()
            body = self.read_body()
            if self.path == "/extract":
                self.reply(extract_share(body.get("encrypted_url", "")))
            elif self.path == "/save":
                self.reply(public_result(save_share(
                    body.get("share_url", ""),
                    passcode=body.get("passcode", ""),
                    to_pdir_fid=body.get("to_pdir_fid"),
                    fid_list=body.get("fid_list"),
                    fid_token_list=body.get("fid_token_list"),
                )))
            elif self.path == "/search-save":
                self.reply(public_result(search_extract_save(
                    body.get("keyword", ""),
                    disk_type=body.get("disk_type", "quark"),
                    index=int(body.get("index", 0)),
                    page_size=int(body.get("pageSize", 5)),
                    to_pdir_fid=body.get("to_pdir_fid"),
                )))
            elif self.path == "/task":
                self.reply(task_status(body.get("task_id", "")))
            else:
                raise WorkflowError("not found", 404)
        except Exception as exc:
            self.reply_error(exc)

    def require_auth(self):
        expected = env("QUARK_WORKFLOW_TOKEN")
        if not expected:
            return
        auth = self.headers.get("Authorization", "")
        api_key = self.headers.get("X-Api-Key", "")
        if auth == f"Bearer {expected}" or api_key == expected:
            return
        raise WorkflowError("unauthorized", 401)

    def read_body(self):
        length = int(self.headers.get("Content-Length", "0") or "0")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            raise WorkflowError("invalid json body")

    def one(self, qs, name, default="", required=False):
        value = (qs.get(name) or [default])[0]
        if required and not value:
            raise WorkflowError(f"{name} is required")
        return value

    def reply(self, obj, status=200):
        data = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def reply_error(self, exc):
        if isinstance(exc, WorkflowError):
            status = exc.status
            obj = {"ok": False, "error": str(exc), "detail": exc.detail}
        else:
            status = 500
            obj = {"ok": False, "error": str(exc), "trace": traceback.format_exc()}
        self.reply(obj, status=status)

    def log_message(self, fmt, *args):
        sys.stderr.write("%s - %s\n" % (self.log_date_time_string(), fmt % args))


def cli(argv):
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="cmd", required=True)

    serve = sub.add_parser("serve")
    serve.add_argument("--host", default=env("BIND_HOST", "127.0.0.1"))
    serve.add_argument("--port", type=int, default=int(env("PORT", "9012")))

    s = sub.add_parser("search")
    s.add_argument("keyword")
    s.add_argument("--disk-type", default="")
    s.add_argument("--page-size", type=int, default=10)

    e = sub.add_parser("extract")
    e.add_argument("encrypted_url")

    sv = sub.add_parser("save")
    sv.add_argument("share_url")
    sv.add_argument("--to-pdir-fid", default=None)

    ses = sub.add_parser("search-save")
    ses.add_argument("keyword")
    ses.add_argument("--disk-type", default="quark")
    ses.add_argument("--index", type=int, default=0)
    ses.add_argument("--page-size", type=int, default=5)
    ses.add_argument("--to-pdir-fid", default=None)

    args = parser.parse_args(argv)
    if args.cmd == "serve":
        httpd = ThreadingHTTPServer((args.host, args.port), Handler)
        print(f"listening on http://{args.host}:{args.port}", flush=True)
        httpd.serve_forever()
    elif args.cmd == "search":
        print(json.dumps(search_resource(args.keyword, args.disk_type, page_size=args.page_size), ensure_ascii=False, indent=2))
    elif args.cmd == "extract":
        print(json.dumps(extract_share(args.encrypted_url), ensure_ascii=False, indent=2))
    elif args.cmd == "save":
        print(json.dumps(save_share(args.share_url, to_pdir_fid=args.to_pdir_fid), ensure_ascii=False, indent=2))
    elif args.cmd == "search-save":
        print(json.dumps(search_extract_save(args.keyword, args.disk_type, args.index, args.page_size, args.to_pdir_fid), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    cli(sys.argv[1:])
