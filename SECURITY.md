# Security

AI Video Studio runs on your own computer for one person. These are the protections in place, and how each one is tested (`tests/test_security.py`).

| Risk | Protection | Test |
|---|---|---|
| Gemini key sent anywhere but Google | Every request carrying the key must be HTTPS to `generativelanguage.googleapis.com`; endpoint overrides are cleared from the environment; child processes get no keys | `test_gemini_key_only_goes_to_google` |
| Key readable by other users of the computer | `run.sh` sets `.env` to `600`; 🩺 System check warns otherwise | System check |
| Key committed to git | `.env`, `projects/`, `workspace/`, `logs/`, `backups/` are ignored | `test_secrets_are_ignored_by_git` |
| Another website controlling the app (DNS rebinding, CSRF) | Server listens on 127.0.0.1 only; requests must be addressed to localhost; cross-site POST/PUT/DELETE are refused | `test_only_local_host_is_served`, `test_cross_site_changes_are_refused` |
| Path traversal through project ids | Ids must match `[a-z0-9-]`; checked before any path is built | `test_project_ids_cannot_escape_the_projects_folder` |
| AI-written code (BHIM) harming the computer | Static check, then a macOS sandbox (no network, no reading your files, writes only in its folder, no keys, time and size limits). **No sandbox → no code runs.** | `test_code_never_runs_without_a_sandbox` |
| Instructions hidden in web pages or files (prompt injection) | BHIM treats such text as data; installs outside the vetted list, spending and project approvals need the user | – |
| Malicious XML (billion laughs, external entities) | `defusedxml` for SVG/XML from agents and uploads | `test_xml_bombs_are_refused` |
| Downloads from unexpected sites (SSRF) | Sound effects: HTTPS, allowlisted hosts, also after redirects, size cap | `test_sound_downloads_only_from_allowed_sites` |
| Huge uploads filling the disk | 500 MB caps; System check and Advisor warn below 5 GB free | – |
| Internal details leaking in errors | Users see an error id; tracebacks only in `logs/app.log` | `test_errors_show_an_id_not_a_traceback` |
| Two copies corrupting projects | One studio per projects folder (file lock); `run.sh` starts one worker | `test_a_second_copy_cannot_run_on_the_same_projects` |
| Supply-chain changes on reinstall | `requirements.lock` pins exact versions; installs only when it changes | – |
| Losing work | Delete → 30-day trash; daily backups of all text data; atomic saves; interrupted jobs reconciled | `test_delete_goes_to_trash_and_restores`, `test_backup_has_the_records_but_no_media_or_keys` |

## Remote access (off by default)

A second listener, on a private WireGuard address only, inside your own TLS, serving only devices that sign every request with a key that never leaves their browser. **A paired device has full control, with no passphrase**, so keep it locked and revoke it if lost. Remote AI spending has a daily cap; remote on/off, address and port, connecting a YouTube channel, restarting and `.env` stay on the computer; every change is audited. See [docs/REMOTE_ACCESS_PLAN.md](docs/REMOTE_ACCESS_PLAN.md), [docs/REMOTE_SETUP.md](docs/REMOTE_SETUP.md) and `tests/test_remote.py`.

## Before exposing it beyond this computer in any other way

Don't put the studio on a network as it is. First add:
- login (per-user projects),
- HTTPS,
- CSRF tokens,
- per-user budgets,
- a container sandbox for BHIM's code on Linux.

## Reporting a problem

Open a private issue for the repository owner, or tell them directly. Please don't post keys or project files.
