# Linux tool isolation and governed upgrades

## BHIM Python tools

The health endpoint reports `macos-sandbox-exec`, `linux-bwrap`, `linux-docker`, `linux-rlimit-fallback`, or `unavailable`. macOS retains its existing sandbox profile. Linux probes bubblewrap and then a permitted local Docker daemon with a local image (default `python:3.11-slim`, configurable with `BHIM_SANDBOX_IMAGE`). There is no automatic image pull. Use a trusted image with Python and any third-party tool libraries you need. Restart the studio after provisioning a backend or image to refresh cached probes. Linux OS backends disable networking, isolate temporary files and apply time and resource limits. Docker receives only the job directory and explicit read-only inputs; bubblewrap additionally mounts system and Python runtime files read-only.

Without a working OS backend, execution is refused by default. `BHIM_SANDBOX_FALLBACK=1` permits only basic computations without imports, attributes, file access, dynamic tools or networking. It uses a disposable working directory, a scrubbed environment and hard CPU, address-space and file-size limits. It is not an OS sandbox and does not produce file artifacts.

## Provider cooldowns

Studio Doctor reports local health for Gemini, FFmpeg and YouTube. Three terminal operational failures in ten minutes open a twenty-minute cooldown. Autonomous commissioning and the draft scheduler pause during a cooldown; scheduled measurement skips the affected network provider. Existing checkpoints and manual work are not cleared. Doctor logs high-severity code findings as deduplicated pending proposals; it does not apply them.

## Upgrade verification

Use the local `app.studio.upgrader.UpgradePipeline` class from a clean Git checkout. Pass an operator-reviewed unified Git diff to `verify(proposal_id, patch)`, using a pending Doctor proposal or one returned by `create(title, description)`. Only regular Python source changes under `app/` are accepted. Prepare a **trusted local** Docker image with the repository's locked dependencies including Ruff, pytest and FFmpeg, then set `STUDIO_UPGRADE_IMAGE` to that image. The verifier never pulls an image, runs the patch on the host, exposes production data, publishes a branch, or merges changes. Each gate uses its own network-disabled container with a read-only checkout and scratch space.

The ledger moves through `pending → verifying → verified_ready` or `rejected`. It records bounded output and exit codes from Ruff, targeted pytest and the offline eval runner, plus the base commit, isolated `autonomy/upgrade-<id>` branch, worktree location and rollback instructions. The patch remains staged there for human inspection and commit. Review the actual diff and gate output before opening a PR. After a merge, revert the merged candidate commit using the recorded rollback recipe; review merge-commit mainline selection if applicable. An interrupted verification remains recorded as `verifying` for operator inspection; it is not replayed automatically.

`GET /api/grow/upgrades` reports cooldowns, proposal status and individual gate results without returning local paths or logs. No HTTP write endpoint is provided.
