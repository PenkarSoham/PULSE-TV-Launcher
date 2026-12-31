# Releases and updates

PULSE updates itself from the public [GitHub releases](https://github.com/PenkarSoham/PULSE-TV-Launcher/releases) of this repository.

## Branches

| Branch | What it is | Publishing |
|---|---|---|
| `main` | Development. Everything is merged here first. | Pushing runs the tests. Nothing is published. |
| `debug-releases` | Early builds for testing. | **Only by hand**: pushing does nothing. Open **Actions > Release > Run workflow**, choose the `debug-releases` branch, and it publishes a **pre-release** tagged `v<version>-debug.<run>`. |
| `releases` | Stable releases for everyone. | Pushing runs the tests and publishes a **release** tagged `v<version>`. |

The phone app checks its own version each time it connects (`REMOTE_LATEST` and `REMOTE_MIN` in `pulseos/__init__.py`, and `APP_VERSION`
in `remote/www/app.js`, which must equal `version` in `remote/package.json`). Older than `REMOTE_LATEST`: an optional "newer version
available" pop-up. Older than `REMOTE_MIN`: a "needs an update" pop-up. Raise `REMOTE_MIN` only when the TV needs something the old app lacks.
The phone app opened in a browser through the TV is always current and is never checked.

After PULSE updates, the TV shows "PULSE is now version x.y.z" once, with confetti (it remembers `seen_version` in its settings).

Each release carries the phone APK. It is rebuilt only when `remote/` (or the APK workflow) changed since the previous
release; otherwise the previous release's APK is attached again, which saves several minutes.

The version is `__version__` in `pulseos/__init__.py`. A stable release fails if its tag already exists, so raise the
version for every stable release. A debug build is refused once that version is already released as stable
(`v2.1.0-debug.N` is older than `v2.1.0`), so raise the version after each stable release too.

### Publishing

```sh
# a debug build: push the branch, then Actions > Release > Run workflow on debug-releases
git checkout debug-releases && git merge main && git push origin debug-releases

# a stable release: raise __version__ and edit release.json on main first
git checkout releases && git merge main && git push origin releases
```

## Compulsory and optional updates

`release.json` describes the release being published:

```json
{
  "compulsory": false,
  "notes": "What changed, shown on the TV before installing."
}
```

- **Optional** (`"compulsory": false`): PULSE offers the update once per session and keeps working if you choose
  **Later**. It can also be installed from **Settings > Updates > PULSE app** or the phone app.
- **Compulsory** (`"compulsory": true`): PULSE locks the launcher with a **Required PULSE update** screen and installs it
  after a 60-second countdown. Use it when older versions will stop working (for example an API change).

The release workflow writes the choice into the release notes as `<!-- pulse-update: {"compulsory": true} -->`, which is
what PULSE reads. Editing that line in a published release on GitHub changes it for every TV box. If any release
newer than the installed one is compulsory, the update is compulsory, even when a newer optional release exists.

## On the TV box

- **Settings > Updates > Update channel**: *Stable releases* (default) or *Debug releases*, which also gets pre-releases.
- PULSE checks 15 seconds after it starts, then every 12 hours (and from **Check for updates**). When a newer release
  exists it downloads it in the background with `git fetch` of the release tag.
- Installing switches the checkout to the release tag (`git checkout --detach v2.1.0`), installs `requirements.txt`
  and restarts PULSE. If installing the packages fails, the previous version is put back.
- PULSE does not update a checkout with local edits to its files; it reports that instead.
- `PULSE_UPDATE_LOCK=0` turns the lock off on a development copy (a compulsory update is then offered like an optional one).
  `PULSE_UPDATE_REPO`, `PULSE_RELEASES_API` and `PULSE_RELEASES_GIT` point a fork at its own releases.
