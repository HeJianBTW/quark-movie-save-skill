# Quark Movie Save Skill

Reusable AI-agent skill and local workflow service for searching movie resources, extracting Quark share links, and saving one selected high-quality result into a user's own Quark Drive folder.

The repository does not contain any Quark cookie, account token, or user-specific folder id. Each user must provide their own Quark web cookie and target folder fid.

## What It Does

- Searches a configured resource site API.
- Extracts the final Quark share URL.
- Scores candidate movie resources by quality labels such as `4K`, `REMUX`, `BluRay`, `Dolby Vision`, `HDR10+`, audio tracks, and subtitles.
- Saves the selected result into the user's configured Quark Drive folder.
- Provides a Hermes/Codex-style skill at `skills/quark-movie-save`.

## Install On A VPS

```bash
sudo bash skills/quark-movie-save/scripts/install.sh
sudo /opt/quark-workflow/set_quark_cookie.py
sudo /opt/quark-workflow/find_quark_folder.py movies
sudo sed -i 's/^QUARK_MOVIES_FID=.*/QUARK_MOVIES_FID="PASTE_FOLDER_FID_HERE"/' /etc/quark-workflow.env
sudo systemctl restart quark-workflow.service
```

Then test without saving:

```bash
quark-movie-save --dry-run "Interstellar"
```

Save for real:

```bash
quark-movie-save "Interstellar"
```

## Configure The Resource Site

By default, the service targets:

```text
https://pan.365wp.top
```

Override with:

```bash
RESOURCE_BASE="https://your-resource-site.example"
```

The resource site must expose compatible endpoints:

- `GET /api/interface/search?keyword=...&page=1&pageSize=20&disk_type=quark`
- `POST /api/transfer-share/transfer-share` with `{"encrypted_url":"..."}`

## Security Notes

- Treat `QUARK_COOKIE` as a password.
- Keep `/etc/quark-workflow.env` mode `0600`.
- Keep the workflow service bound to `127.0.0.1`.
- Do not expose this service publicly without authentication and network controls.

