# Version history — Jellyfin DB Editor

## 1.0.x

### 1.0.5 (2026-12-31)

- Desktop updates verify Ed25519 signatures and SHA-256. A local build such as `1.0.5.1` skips `1.0.5` and accepts the next public stable release.
- On upload, simple metadata edits survive a Jellyfin shutdown when the edited rows are unchanged. Conflicts preserve the working copy for review.
- Fixed startup under Program Files, session backup messages, history exports, temporary WAL/SHM cleanup and service detection after restart.
- Windows setup verifies the WebView2 download and can roll back a failed upgrade. LAN access requires HTTPS and authentication.
- Added stricter image, import and navigation checks. Review the [security settings](https://github.com/falezor/Jellyfin-Database-editor/blob/main/README-extensive.md#security-in-105) before using remote access.

### 1.0.4 (2026-12-28)

- **Database Repair** checks foreign keys on the working copy, restores a missing Jellyfin placeholder and previews orphaned viewing history. Deleting orphaned history forces a backup on upload.
- Experimental recovery links matching episode history using IMDb, TVDB, season and episode. It skips conflicts and never recreates deleted media.
- Hardened Windows administrator operations and restricted SQL imports to the temporary database.

### 1.0.3 (2026-12-23)

- Check public stable releases daily or manually in Settings. Downloads are optional and verified with SHA-256.
- On installed Windows builds, choose Update and restart. Approve UAC once to run the installer without the wizard and reopen the editor as a regular user.
- Export and import .jfbackup files in History to exchange working copies with the Cockpit plugin. Import does not restore the live database.

### 1.0.2 (2026-12-21)

- **Windows services and UAC.** Start and stop the detected Jellyfin service from Connection. Upload, Revert and original-database backup can use one UAC prompt for protected operations. Upload shows a single in-app confirmation before UAC.
- **Connection.** Remembers the last verified Jellyfin port. While Connection is open, it retries in the background about every five seconds until Jellyfin responds. The port dialog opens from **Port…**.
- **Working copy.** Right-click a title to delete it and its displayed descendants after confirmation. The editable lists and API protect Jellyfin's structural folders, generated views and the detached UserData placeholder.
- **Windows interface.** File import uses the system picker and opens a working copy for editing and export. The USER or ADMIN badge is visible at startup. The selected theme persists across launches. Auto is the default, with Dark used when the launcher opens the browser because WebView2 Runtime is missing.
- **Verification.** 71 automated tests passed. The Windows test builds were exercised manually on Windows 10, Windows 11 and Windows Server.
- **Windows installers.** Both installers stay responsive during optional WebView2 setup. The online version downloads the signed bootstrapper without opening a console. The offline version includes the x64 runtime.
- **Desktop packages.** Linux x86_64 AppImage joins the Debian package. macOS users can choose a DMG or PKG for Apple silicon or Intel.

### 1.0.1 (2026-11-24)
- **Backup visibility:** the History window shows the manual-backup and working-copy folders and has buttons to open them in the desktop file manager.
- **Working-copy backups in the list:** backups made with **Back up working copy** now receive an index entry, appear under **Manual backups**, and can be compared, restored and deleted. Older unindexed working-copy files are imported automatically.
- **Unique backup IDs:** backups created in the same second get distinct IDs and filenames across both backup folders.
- **Branding and packaging:** the UI, window title, Windows metadata, README and `.deb` desktop entry consistently use **Jellyfin DB Editor**; technical executable/package names remain `jellyfin-db-editor`.
- **Windows:** WebView2 detection uses the official runtime GUID. This release included a combined x86/x64 installer and an x64 portable package.
- Tests: **52/52** source; updated `.deb` static/API/GUI suites and all packaging CI jobs pass.

### 1.0.0 (2026-11-23)
- **Feature-complete 1.0 milestone:** no new user-facing functionality beyond 0.10.0; this release is the quality/version milestone for the stable line.
- **Compare databases:** the new **Compare** window diffs the current database with a `.bak` or another `.db`. It shows `+` items only in B, `−` items only in A and `~` changed items, with field-level old/new values and a JSON diff for `Data`; a banner warns when the files come from different Jellyfin instances.
- **`.bak` management:** configurable retention, startup prompt when the limit is exceeded, ADMIN/sudo-aware removal and clear removed/failed reporting.
- **UI and packaging:** Auto/Light/Dark theme, consistent startup loading indicator, two-column Settings, Connection text wrapping, dark startup background and a native window with a 800×600 minimum.
- **Port audit:** the desktop launcher binds a random free port on `127.0.0.1`; direct `--no-browser` uses 8099 with fallback 8100–8108. It does not bind Jellyfin's 8096/8920 and does not conflict with common Sonarr/Radarr/Prowlarr, SMB, Cockpit or NFS defaults.
- **Extensive `.deb` tests:** static package checks, install/reinstall/upgrade/remove/purge, CLI/launcher, API, Compare/`.bak`, GUI/WebKit under Xvfb, security/permissions, concurrency and performance.
- Tests: **50/50** source; `.deb` suite **136 tests** (134 pass, 2 skip), install/CLI **134 pass/0 fail**; `v1.0.0` GitHub release with ZIP and `.deb`.
- Documentation update: the changes above.

## 0.9.x

### 0.9.0 (2026-11-20)
- **Basic and advanced item editing:** double-click a list row or any record in the series/tree view. Basic mode edits `Name`, `SortName`, `ProductionYear`, `IndexNumber`, `ParentIndexNumber` and `SeriesName`; **Advanced** adds `Path`, `Data` JSON, hierarchy references and `ForcedSortName`/`OriginalTitle` when present. `Data` must be a JSON object, references must exist, `ParentId` cycles are rejected of any length, and `Id`/`Type` stay read-only.
- **Manual backups:** the History **Backup** button snapshots the live original database (with `-wal`/`-shm`); upload mode snapshots the working copy. A separate **Back up working copy** button saves the working copy to `backups/working-copy/` and is disabled when there are no changes.
- **Restore manual backups:** each backup has **Restore**, using the same safeguards as Upload (Jellyfin stopped, permissions, schema check, `quick_check`, optional `.bak`, atomic replace).
- **Mandatory stop for original backup:** the server refuses an original backup while Jellyfin is running; the UI stops it first and offers to start it again afterwards.
- **Automatic stop/start:** the new Connection option skips stop/start confirmations (including the manual **Stop** button) and restarts Jellyfin after Upload, Restore or original Backup. The stop itself is still performed.
- **Change data folder from Settings:** moves `history/` and `backups/` with progress, validates the target and reloads the original database. Upload-mode databases must be exported or loaded from a path first.
- Tests: 35/35; `v0.9.0` GitHub release with a lightweight ZIP asset.
- Documentation update: the changes above.

## 0.7.x

### 0.7.6 (2026-11-20)
- Public versioning reset: the main line now uses 0.x.x.
- `v0.7.6` GitHub release with a lightweight ZIP asset.
