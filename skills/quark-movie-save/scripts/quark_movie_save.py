#!/usr/bin/env python3
import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request


SERVICE_URL = os.getenv("QUARK_WORKFLOW_URL", "http://127.0.0.1:9012")
MOVIES_FID = os.getenv("QUARK_MOVIES_FID", os.getenv("QUARK_SAVE_DIR_FID", "")).strip()
ENV_FILE = os.getenv("QUARK_WORKFLOW_ENV", "/etc/quark-workflow.env")


POSITIVE_PATTERNS = [
    (r"\b4k\b|2160p|uhd|超清", 40),
    (r"蓝光原盘|原盘|remux", 24),
    (r"dolby\s*vision|杜比视界|dv\b", 16),
    (r"hdr10\+|hdr10|hdr", 16),
    (r"blu-?ray|bluray|bd|web-?dl|webrip", 8),
    (r"x265|h\.?265|hevc|10bit|10-bit", 14),
    (r"atmos|truehd|dts|dts-?hd|7\.1|5\.1", 10),
    (r"国英|双语|多音轨|国语|中英|字幕|外挂", 8),
    (r"1080p|1080", 6),
]

NEGATIVE_PATTERNS = [
    (r"枪版|tc\b|ts\b|cam|hdcam|抢先|尝鲜|预告|片段|解说|合集解说", -80),
    (r"720p|720|480p|480|标清|低清", -20),
    (r"压缩包|rar|zip|7z", -8),
    (r"电视剧|剧集|全集|第\d+集", -15),
]

TIE_BREAK_PATTERNS = [
    (r"remux|蓝光原盘|原盘", 8),
    (r"dolby\s*vision|杜比视界|\bdv\b", 6),
    (r"hdr10\+|hdr10", 4),
    (r"atmos|truehd|dts-?hd", 3),
    (r"国英|双语|多音轨|外挂|内封", 2),
]


def load_token():
    token = os.getenv("QUARK_WORKFLOW_TOKEN", "").strip()
    if token:
        return token
    try:
        with open(ENV_FILE, "r", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, value = line.split("=", 1)
                if key == "QUARK_WORKFLOW_TOKEN":
                    return value.strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return ""


def request_json(method, path, token, payload=None, params=None):
    url = SERVICE_URL.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    data = None
    headers = {
        "Accept": "application/json",
        "User-Agent": "quark-movie-save/1.0",
    }
    if token:
        headers["X-Api-Key"] = token
    if payload is not None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        text = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"workflow http {exc.code}: {friendly_error(text)}")


def friendly_error(text):
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return text[:1000]
    detail = data.get("detail")
    if isinstance(detail, str):
        try:
            detail = json.loads(detail)
        except json.JSONDecodeError:
            pass
    if isinstance(detail, dict):
        message = str(detail.get("message") or detail.get("msg") or "")
        code = detail.get("code")
        raw = json.dumps(detail, ensure_ascii=False)
    else:
        message = str(data.get("error") or "")
        code = data.get("code")
        raw = json.dumps(data, ensure_ascii=False)
    lowered = raw.lower()
    if "require login" in lowered or "guest" in lowered or "登录" in raw:
        return (
            f"保存接口未通过登录校验 code={code} message={message or 'require login [guest]'}；"
            "这不等于 Cookie 一定过期，可能是 VPS IP/写操作风控/浏览器态缺少动态参数。"
        )
    return raw[:1000]


def text_of(item):
    fields = [
        item.get("name"),
        item.get("title"),
        item.get("file_name"),
        item.get("content"),
        item.get("description"),
        item.get("remark"),
    ]
    return " ".join(str(x) for x in fields if x)


def score_item(item):
    text = text_of(item).lower()
    score = 0
    tie_break = 0
    reasons = []
    for pattern, value in POSITIVE_PATTERNS:
        if re.search(pattern, text, re.I):
            score += value
            reasons.append(f"+{value}:{pattern}")
    for pattern, value in NEGATIVE_PATTERNS:
        if re.search(pattern, text, re.I):
            score += value
            reasons.append(f"{value}:{pattern}")
    if "quark" in str(item.get("disk_type", "")).lower() or "夸克" in text:
        score += 8
        reasons.append("+8:quark")
    if item.get("url"):
        score += 2
    for pattern, value in TIE_BREAK_PATTERNS:
        if re.search(pattern, text, re.I):
            tie_break += value
    return score, tie_break, reasons


def choose_best(items):
    ranked = []
    for idx, item in enumerate(items):
        score, tie_break, reasons = score_item(item)
        ranked.append({
            "index": idx,
            "score": score,
            "tie_break": tie_break,
            "name": item.get("name") or item.get("title") or item.get("file_name") or "",
            "url": item.get("url", ""),
            "reasons": reasons[:8],
            "raw": item,
        })
    ranked.sort(key=lambda x: (x["score"], x["tie_break"], -x["index"]), reverse=True)
    return ranked


def summarize_save(save_result):
    save = (((save_result or {}).get("saved") or {}).get("save") or {})
    data = save.get("data") or {}
    save_error = ((save_result or {}).get("saved") or {}).get("save_error")
    return {
        "upstream_code": save.get("code"),
        "upstream_status": save.get("status"),
        "upstream_message": save.get("message"),
        "save_error": save_error,
        "task_id": data.get("task_id") or data.get("taskId"),
        "raw_data": data,
    }


def main(argv):
    parser = argparse.ArgumentParser(description="Search a movie resource and save the best Quark result to the movies folder.")
    parser.add_argument("keyword", help="Movie title or search query")
    parser.add_argument("--page-size", type=int, default=20)
    parser.add_argument("--dry-run", action="store_true", help="Rank results but do not save")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args(argv)

    token = load_token()
    search = request_json("GET", "/search", token, params={
        "keyword": args.keyword,
        "disk_type": "quark",
        "pageSize": args.page_size,
    })
    items = ((search.get("data") or {}).get("list") or [])
    ranked = choose_best(items)
    if not ranked:
        result = {"ok": False, "error": "No Quark resource was found", "keyword": args.keyword}
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 2

    best = ranked[0]
    result = {
        "ok": True,
        "keyword": args.keyword,
        "target_folder": os.getenv("QUARK_MOVIES_NAME", "movies"),
        "target_fid": MOVIES_FID or None,
        "selected": {k: best[k] for k in ("index", "score", "tie_break", "name", "reasons")},
        "candidates": [{k: r[k] for k in ("index", "score", "tie_break", "name", "reasons")} for r in ranked[:5]],
        "dry_run": args.dry_run,
    }

    if not args.dry_run:
        if not MOVIES_FID:
            raise RuntimeError("QUARK_MOVIES_FID is required before saving. Set it to the fid of the target Quark Drive folder.")
        extracted = request_json("POST", "/extract", token, payload={"encrypted_url": best["url"]})
        share_url = ((extracted.get("data") or {}).get("share_url") or "").strip()
        if not share_url:
            raise RuntimeError("提取接口没有返回 share_url")
        saved = request_json("POST", "/save", token, payload={
            "share_url": share_url,
            "to_pdir_fid": MOVIES_FID,
        })
        result["share_url"] = share_url
        result["save"] = summarize_save({"saved": saved})
        task_id = (result["save"] or {}).get("task_id")
        if task_id:
            try:
                result["task"] = request_json("POST", "/task", token, payload={"task_id": task_id})
            except Exception as exc:
                result["task_poll_error"] = str(exc)

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"影片: {args.keyword}")
        print(f"选择: #{best['index']} score={best['score']} tie={best['tie_break']} {best['name']}")
        print(f"Target folder: {result['target_folder']}")
        if args.dry_run:
            print("状态: dry-run，未保存")
        else:
            save_summary = result.get("save") or {}
            save_error = save_summary.get("save_error") or {}
            if save_error:
                print(f"状态: 保存接口未确认成功 code={save_error.get('code')} message={save_error.get('message') or ''}")
                print(f"诊断: {save_error.get('diagnosis') or 'unknown'}")
            else:
                print(f"状态: 已提交保存请求 code={save_summary.get('upstream_code')} message={save_summary.get('upstream_message') or ''}")
            if save_summary.get("task_id"):
                print(f"task_id: {save_summary['task_id']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
