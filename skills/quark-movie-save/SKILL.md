---
name: quark-movie-save
description: Search movie resource APIs, choose one high-quality Quark share, and save it into the user's own Quark Drive folder. Use when the user asks an assistant to find/watch/save/transfer a movie, film, or Quark cloud resource, especially with phrases like "save to Quark", "transfer to my drive", "find a movie", "想看电影", "转存到夸克", or "保存到网盘".
---

# Quark Movie Save

Use this skill to help a user save one high-quality movie resource into their own Quark Drive. The user must own or control the configured Quark account and provide their own Quark web cookie.

## Required Runtime

The target machine should have the bundled workflow installed:

```bash
sudo bash skills/quark-movie-save/scripts/install.sh
```

The installer provides:

- `quark-workflow.service`, listening on `127.0.0.1:9012`
- `/usr/local/bin/quark-movie-save`
- `/opt/quark-workflow/set_quark_cookie.py`
- `/opt/quark-workflow/find_quark_folder.py`
- `/etc/quark-workflow.env`

Do not ask for or print the cookie unless the user is actively configuring the service. Treat `QUARK_COOKIE` as a password.

## Configuration Checklist

Before saving for real, verify:

1. `QUARK_COOKIE` is set in `/etc/quark-workflow.env`.
2. `QUARK_MOVIES_FID` is set to the user's target Quark folder fid.
3. `quark-workflow.service` is active.
4. The workflow service is local-only unless the user explicitly secured and exposed it.

Useful commands:

```bash
sudo /opt/quark-workflow/set_quark_cookie.py
sudo /opt/quark-workflow/find_quark_folder.py movies
sudo systemctl restart quark-workflow.service
systemctl is-active quark-workflow.service
curl -fsS http://127.0.0.1:9012/health
```

## Main Workflow

If the user names a movie and wants it saved, run:

```bash
quark-movie-save "MOVIE_NAME"
```

If the user wants to preview candidates or you are validating setup, run:

```bash
quark-movie-save --dry-run --json "MOVIE_NAME"
```

Reply with only the important user-facing result:

- selected resource title
- target folder name
- whether save was submitted or failed
- any concise next step

Do not expose raw JSON, cookies, stokens, API tokens, stack traces, or full upstream responses in normal chat.

## Candidate Quality Rules

The bundled command scores result titles and metadata. Prefer:

- `4K`, `2160p`, `UHD`
- `REMUX`, `BluRay original`, `蓝光原盘`, `原盘`
- `Dolby Vision`, `杜比视界`, `HDR10+`, `HDR10`, `HDR`
- `x265`, `HEVC`, `10bit`
- `Atmos`, `TrueHD`, `DTS-HD`, `7.1`, `5.1`
- bilingual/multi-audio and Chinese/English subtitle labels

Avoid:

- `CAM`, `TS`, `TC`, `HDCAM`, `枪版`, `抢先`, `尝鲜`
- trailers, clips, commentary/explainer results
- low-resolution labels such as `720p`, `480p`, `标清`, `低清`
- TV episodes, series packs, archives, or compressed files when the user asked for a movie

Only one candidate should be saved unless the user explicitly asks for multiple versions.

## Failure Handling

If no resource is found, retry once with alternate title forms such as original title, Chinese title, and release year.

If saving reports `require login [guest]` or similar, do not automatically say the cookie expired. Explain that read login may still work while Quark rejects the write operation. Common causes:

- stale or incomplete Quark web cookie
- VPS IP or cross-region risk checks
- missing browser-like request state
- account-side restrictions

If the user needs to refresh the cookie, instruct them to copy the full `Cookie` request header from a logged-in Quark web Network request and run:

```bash
sudo /opt/quark-workflow/set_quark_cookie.py
```

If upstream reports account risk, ban, or policy restrictions, stop retrying and tell the user this is a Quark account-side limitation.

## Resource Site Contract

By default, the workflow calls `https://pan.365wp.top`. A compatible resource site must expose:

- `GET /api/interface/search`
- `POST /api/transfer-share/transfer-share`

Set `RESOURCE_BASE` in the service environment to use another compatible site.
