# Jellyfin DB Editor — functional documentation

**Version:** 1.0.5 (2026-12-31)
This document describes the program from the user's point of view. It is updated with every release. Changelog: [`Versions.md`](Versions.md) (Polish source: [`Wersje.md`](Wersje.md)). Polish extensive documentation: [`README-extensivePL.md`](README-extensivePL.md).

---

## 1. What the program does

Jellyfin DB Editor is a local viewer and cleaner for the `jellyfin.db` SQLite database. It runs on your computer or server, and the interface opens in a browser at `http://127.0.0.1:8099`.

It is intended for:

- browsing libraries, movies, series, seasons and episodes directly from the database — even while Jellyfin is stopped,
- finding items that point to missing files or unavailable disks,
- detecting duplicates and items detached from libraries,
- safely deleting such items from a working copy,
- replacing the Jellyfin database with a backup and version history,
- importing and exporting SQL or the full database as `.db`.

The program **never modifies media files**. The original database is only changed by **Upload** or **Revert**.

Why it exists: Jellyfin 10.10+ may fail to remove a dead item (for example, `FOREIGN KEY constraint failed`), and such an item blocks re-adding the files. This previously had to be done manually with `sqlite3`.

---

### Database Repair

Open a working copy and select **Database Repair**. The **?** button explains the tool.
The scan reports foreign key violations, the system `PLACEHOLDER` and orphaned `UserData` rows.
Restoring a missing placeholder and deleting orphaned history are selected by default when available.
**Deletion clears playback progress and watched status for those rows.** Upload requires a backup for deletion.

Alternatively, experimental recovery links unambiguous episode histories using IMDb, TVDB, season and episode.
It skips duplicates and conflicts. Neither action recreates media items. Review the counts and confirm on the working copy.
Send the repair separately via **Upload**. Investigate remaining violations separately.

## 2. Data safety

Workflow:

1. When a database is loaded, the program creates a **working copy** in `<data_dir>/tmp/jfdb_*`.
2. Browsing, searching and deleting only affect the working copy.
3. **Reload from original** discards changes and fetches a fresh copy.
4. **Upload** replaces the original Jellyfin database with the working copy.
5. **Revert** restores a selected version from history.

Additional safeguards:

- the original is copied together with `-wal`/`-shm` files,
- if the file signature changes during work, the program performs a **rebase** — deletions are replayed by GUID on a fresh copy,
- before Upload, the program checks that Jellyfin is not running,
- the new database must pass `PRAGMA quick_check`,
- tables in the new database are compared with the original; missing tables require confirmation,
- the optional `.bak` backup is created from the **live file**, not from an old snapshot,
- the server listens locally and validates the `Host` header (DNS rebinding protection),
- GET API endpoints and `/img` require the session cookie set by `/` (HttpOnly, SameSite=Strict), or an `X-Token` header; cross-site `<img>` requests cannot use the session,
- the page is served with `X-Frame-Options: DENY`, `frame-ancestors 'none'`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.

Exports and history copies contain the **entire database**, including accounts and password hashes. Do not share them publicly.

---

## 3. Requirements and platforms

- **Python 3** — install Pillow and cryptography with `python3 -m pip install Pillow cryptography`.
- **Graphical browser** — Chromium/Chrome, Edge, Firefox or another modern browser.
- **Jellyfin 10.10+** — EF Core era database schema.
- Read access to the database file; Upload requires write access (or ADMIN mode on Linux).

Platform support:

| Platform | Status | Notes |
|---|---|---|
| Linux | full | sudo, systemd/Docker, `/proc`, `/etc/fstab`, `lsblk` |
| Windows 10/11 x64 | supported | One-time UAC elevation for Jellyfin service control and protected writes. Disk checks use path availability. The file picker uses tkinter. |
| macOS | DMG and PKG for Apple silicon and Intel | no `/proc`; sudo works like on Linux; systemd service control unavailable |

On Windows the program normally runs as the user. Operations that need administrator rights (starting/stopping the Jellyfin Windows service, replacing a protected database, removing protected `.bak` files) start a one-shot helper through UAC. If the whole process/EXE is started elevated, the badge shows `ADMIN`; during a normal launch it shows `USER`.

---

## 4. Quick start

### Linux

```bash
# recommended: stop Jellyfin before editing
sudo systemctl stop jellyfin

sudo python3 jf_browser.py
# open http://127.0.0.1:8099
```

The program still asks for confirmation before Upload if Jellyfin is running.

### Windows

```powershell
python jf_browser.py
```

or launch the script/EXE. The Windows EXE opens the interface in a native
WebView2 window when the runtime is available; otherwise it opens the default
browser and a small control window. Closing either window stops the local
server. If the interface does not open automatically, use the address printed
in the console/log.

When WebView2 is missing, the Windows installer shows an optional checkbox. The
online installer downloads the official Microsoft bootstrapper after
confirmation and shows the download, verification and installation stages on the
installation page. The x64 offline
installer includes the Microsoft WebView2 Standalone Runtime and needs no
internet. If the option is not selected, the app uses the browser fallback.

### Selecting a database

```bash
python3 jf_browser.py --db /var/lib/jellyfin/data/jellyfin.db
```

Without `--db`, the program uses:

1. the path saved in the config (`db_path`),
2. an automatically detected default database,
3. the platform default path.

A path in another platform's format (for example `/var/...` on Windows) is ignored with a warning; the platform default is used instead.

---

## 5. First run and data folder

On first run (no `data_dir` in settings) a **setup wizard** appears:

- it suggests the program directory; if that is not writable — `~/JellyfinDBeditor`,
- it allows choosing a folder through a system dialog,
- it detects typical Jellyfin databases (Windows: `%ProgramData%\Jellyfin\Server\data`, `%LOCALAPPDATA%\jellyfin\data`, `%APPDATA%\Jellyfin\Server\data`; Linux: `/var/lib/jellyfin/data`, `/config/data`, `/data`, `~/jellyfin/data`, program folder),
- it allows selecting a `jellyfin.db` file — the path is saved as `db_path` and used on subsequent starts.
- if the quick read-only check cannot see `BaseItems` because of `-wal`/`-shm` permissions, a lock or an I/O error, the path is accepted and verified again while creating the working copy (the same mechanism as “Reload from original”); a real non-Jellyfin SQLite file is still rejected.

Data layout:

```text
<data_dir>/
  tmp/
    jfdb_XXXX/            # session working copy, removed on exit
      orig/jellyfin.db    # original snapshot
      work.db             # working copy — deletions happen here
  history/
    index.json            # automatic history metadata
    20261117-193000/
      jellyfin.db         # uploaded database copy
  backups/                # manual backups, outside the history limit
```

Settings (`data_dir`, `db_path`, `jf_port`, `jf_service`, `history_max`, `disk_map`) are stored by default in **`jf_browser.settings.json` next to the program** (portable mode). If the program directory is not writable, `~/.config/jf_browser/settings.json` is used.

A new program version in a different folder has no config, so it goes through setup again and creates its own data. This allows several versions to coexist.

### Changing the data folder

Settings → **Change data folder…** moves the program's `history/` and `backups/` to a new location and recreates `tmp/` there after reloading the database. The target must be writable, cannot be the disk root or the home directory, and cannot be inside the current data folder (or contain it). History and backups are moved with progress; the target `history/` and `backups/` must be empty. If a database is loaded from a path, it is reloaded from the original after the move and unsaved working-copy changes are discarded. A database loaded from a file (upload mode) must be exported or loaded from a path first. The Jellyfin database file and media files are not moved.

Other leftover temporary files (`jfdb_*`, `jfup_*`, `jfexp_*`, `import_*`) are removed at startup if they are older than 24 hours.

---

## 6. Interface

### Top bar

`Jellyfin DB Editor` · **Settings** · **Connection** · **History** · **SQL** · **Languages ▾** · 🛠 **Setup**

- **Languages** — switches the interface language immediately; the choice is stored in `localStorage`.
- **🛠 Setup** — reopens the data-folder and database configuration; it can be cancelled.
- The top-right corner always shows the language code and the program version; the mode badge **USER / SUDO / ADMIN / ROOT** appears to their left (see section 11).

### Left panel

- library or type selection,
- sorting: name, problems first, only problems,
- search by name, path and series name,
- disk filter (`Disk: … ✕`),
- item list with thumbnail, name, path and problem reasons,
- **Load more** — loads the next 2000 results; there is no hard 20,000 cap,
- **Upload** — replaces the original database with the working copy.

### Right panel

- title and details of the selected item,
- **Select problems**, optionally including items on red disks,
- **Select all**, **Clear**,
- **Delete selected** — deletes items from the working copy only,
- **SQL script manual** — generates a script for manual execution,
- item tree (series → seasons → episodes).

### Settings

Settings include:

- database status and the number of pending changes,
- data folder and **Change data folder…**,
- reload from original,
- backup-before-Upload toggle,
- loading a database from another path or file,
- exporting the working copy,
- **Orphans in related tables** section,
- **Disks** section,
- history limits and cleanup.

### Editing items

Double-click a list row or any record in the series/tree view to open the editor. Basic fields: `Name`, `SortName`, `ProductionYear`, `IndexNumber`, `ParentIndexNumber`, `SeriesName`. The **Advanced** checkbox exposes `Path`, `Data` JSON, `ParentId`, `TopParentId`, `SeriesId`, `SeasonId`, `PrimaryVersionId`, and `ForcedSortName`/`OriginalTitle` when those columns exist. `Data` must be a JSON object; hierarchy references must exist and `ParentId` cannot create a cycle. `Id` and `Type` stay read-only. Values are validated and saved in a transaction in the working copy; each changed item counts once, and the Upload history records edited items separately from deletions. Advanced changes can damage Jellyfin and may be overwritten by metadata refresh — make a backup. If the original database changes before Upload, the program refuses to rebase edits silently — reload and repeat them.

### Connection

Shows Jellyfin status, port, disk list, service start/stop buttons, ADMIN mode and the **Stop and start Jellyfin automatically** option. The option skips the stop/start confirmations during Upload, restore, original backup and the manual **Stop** button; the stop itself is still performed. On Windows the buttons control the detected Jellyfin Windows service and use a one-shot UAC helper when the user cannot control the service directly. Upload, Revert and original Backup can stop the service, create the backup, replace the database and start the service again in one UAC operation.

### History

Two sections:

- **automatic** — entries created by each Upload (date, version, `−N +M`, missing file, Restore),
- **manual backups** — created with the **Backup** button, outside the history limit; they show differences against the current database.

Each manual backup has a **Restore** button that replaces the original database with that copy (with the same service, permission, schema and `quick_check` safeguards as Upload); it can also be removed with a trash button. "Clear history" removes only automatic entries - manual backups are kept.

### SQL

- import `.sql` and `.sql.gz` (streamed, with progress),
- export `.sql` and `.sql.gz`,
- manual SQL script window with Copy and Download buttons.

### Compare

The **Compare** window (between SQL and Languages) diffs the current database against a `.bak` or another `.db`. It shows `+` items only in B, `−` items only in A, and `~` changed items; click a row to see field-level old/new values and a JSON diff for `Data`. A banner checks whether both files come from the same Jellyfin instance using `data/device.txt` and shared item/user GUIDs. **Show technical fields** includes `DateLastSaved`/`DateLastRefreshed` and re-runs the comparison immediately.

### “Database not loaded” screen

Shown when no database has been loaded. It contains:

- buttons to load a path, a file from the computer, or a file through a system dialog,
- language list (PL/EN/DE/FR/ES/RU/IT/NL),
- **⏭** icon — skips the screen and leaves the menu and Settings available.

---

## 7. Search and pagination

The list is sorted alphabetically by title (`Name`), with ties broken by year and Id.

- First fetch: up to **2000** items.
- **Load more** fetches another 2000 and appends them to the list.
- There is no 20,000 cap — you can page to the end of the results.
- The API accepts `limit` (max 5000 per page) and `offset` (no upper limit).
- **Problems first** and **Only problems** must analyse all matching rows, so they may be slower on very large libraries.
- The problem list has a separate limit of 5000; the UI then shows “Problems: 5000 of N items (limit)”.

Search covers name, path and series name. The disk filter can be cleared with ✕.

---

## 8. Problem detection

The program detects:

| Problem | Rule |
|---|---|
| missing file/folder | path exists in the database but not on disk, and the root is `ok`/`unknown` |
| unavailable disk/folder | as above, but the root has a status other than `ok`/`unknown` |
| item outside libraries | row under a folder detached from a library |
| duplicate path | the same (`Path`, `Type`) pair more than once |
| duplicated item | the same (type, case-insensitive name, year) at the top level of a library |
| duplicated episode | the same (`SeriesId`, `ParentIndexNumber`, `IndexNumber`) triple |

File existence is three-state: `True` / `False` / `None`. `None` means no permission and is **not** treated as a missing file — the item gets a warning about incomplete results.

### Disk statuses

| Status | Colour | Meaning |
|---|---|---|
| `ok` | 🟢 | folder exists and is not empty |
| `unmounted_fstab` | 🟠 | listed in fstab, absent from `/proc/mounts` |
| `empty` | 🟠 | empty folder without its own mount |
| `missing_mounted` | 🟠 | disk mounted, folder missing |
| `empty_mounted` | 🟠 | disk mounted, folder empty |
| `missing` | 🔴 | folder missing and no fstab entry |
| `unmounted` | 🟠 | device present in the system but not mounted |
| `detached` | 🔴 | device disappeared from the system |
| `unknown` | ⚪ | not checked (database from another machine / no permission) |
| no items | 🔵 | disk with no database references |

The path → device mapping (`lsblk`) is stored in `disk_map`, so the program can distinguish “unmounted” from “detached”.

### Docker

Run the program in the same container as Jellyfin if you want to see its paths and mounts. On the host, container paths may not exist — statuses then become `unknown`. Grouping by bind mounts and volumes follows destination paths.

---

## 9. Deleting items

- `BaseItems` rows are deleted from the working copy in a transaction, in batches of 500 (max 50,000 per operation).
- **Disk protection:** if the selected item's root has status `missing` (🔴), the server refuses to delete it; the UI offers “delete anyway”.
- An orange root is allowed, but the UI warns.
- “Select problems” skips items on red disks by default; the “all disks” checkbox includes them.
- Deleting a series does not automatically remove its seasons and episodes — use “Select all” in the tree.
- **Orphans in related tables** (for example images) are not removed together with `BaseItems`. Use the separate Settings section — it skips `UserData`, reports columns as `table.column`, counts each table row once even if several columns point to missing items, ignores empty/zero-GUID references, and shows sample rows before cleaning.

### SQL script manual

Instead of clicking Delete, you can generate a script:

- `systemctl stop/start` or `docker stop/start` — depending on the detected service,
- `sqlite3 … DELETE … IN (…)`,
- `SELECT changes(); COMMIT;`.

On Windows the script uses `sc.exe stop/start` when a Jellyfin Windows service is detected; otherwise it contains comments instead of `sudo`/systemd. The script can be copied or downloaded as `.sql`.

---

## 10. Upload, backup and history

### Upload

1. The program checks whether Jellyfin is running and offers to stop it.
2. On the first Upload in a session it creates the **main session backup (anchor)**; optionally it also creates a `<database>-YYYY-MM-DD_HH-MM-SS.bak` from the live file (only one `.bak` per session).
3. It creates the new database from the working copy and runs `quick_check`.
4. It compares the schema with the original; missing tables require confirmation.
5. It atomically replaces the file, preserving owner and permissions.
6. It removes old `-wal`/`-shm` files, writes a history entry and reloads the database.

Upload is disabled for a database loaded “from the computer” (export-only mode) and when there are no changes.

### History and Revert

- Every Upload stores a full copy in `history/<id>/` and metadata in `index.json`.
- The Jellyfin version is updated on **every successful detection**; the newest value is used for new entries when the server is stopped. If it has never been detected, the entry shows “unknown version” (the version is not stored in `jellyfin.db`).
- The **first Upload in a session** creates a protected **main session backup (anchor)**. It is excluded from the count/size limits and from “Clear history” until the process exits; after the next start it becomes a normal, prunable entry.
- History limit: **1–50**, default **5**. An optional size limit (`history_max_size_mb`, 0 = off) removes the oldest normal entries first; the session anchor is not counted.
- **Revert** restores a selected entry with the same safeguards as Upload (Jellyfin stopped, backup, schema, `quick_check`). It does not create a new history entry.
- A missing copy file is marked next to the date and Restore is disabled.

### Manual backups

The **Backup** button in the History window creates a full copy of the **live original database** (including `-wal`/`-shm`) in `<data_dir>/backups/`. In upload mode, where there is no original path, it snapshots the working copy instead. Backups are outside the history limit and show differences against the current working copy (`+` in the backup / `-` in the database). Each entry has **Restore** (replace the original with this backup) and a trash button. Jellyfin **must be stopped** for an original backup — the program stops it first and offers to start it again afterwards (or restarts it automatically when the Connection option is enabled).

The separate **Back up working copy** button in the right panel saves the current working copy (including edits and deletions) to `<data_dir>/backups/working-copy/`. It is disabled when there are no changes. Working-copy backups are also added to the **Manual backups** list (marked **Working copy**) and can be restored or deleted there. The History window shows both backup folders and has **Open backup folder** / **Open working-copy folder** buttons, so the location is visible instead of only being written to a short-lived message.

Only one `.bak` is created per session (on the first Upload with backup enabled). Optional `bak_keep` keeps the N newest program-created `<database>-*.bak` files; default **10**, 0 = off, max 10. The current session `.bak` is protected. Manual backups in `backups/` are never touched by this cleanup.

---

## 11. Privilege modes

| Mode | Meaning |
|---|---|
| **USER** / LIMITED | normal user; protected writes and service control trigger the Windows UAC helper (one prompt per operation) |
| **SUDO** | active sudo session on Linux (macOS untested); expires after 15 minutes of inactivity |
| **ADMIN** | elevated privileges (Windows UAC, macOS admin group) |
| **ROOT** | program running as root |

- On Linux, the sudo password is passed only on stdin and is never stored.
- The Linux helper process exposes only `ping`, `stat`, `read`, `install`, `remove` and `svc`. The Windows helper has its own fixed operation list (`win_elevation.py`).
- On Windows there is no sudo mode. A one-shot helper (`win_elevation.py`) runs only the requested service/file operation through UAC and exits. The badge shows `USER` or `ADMIN` based on `IsUserAnAdmin()`.
- macOS packages use WebKit. Install the app from a DMG or choose a destination in the PKG installer.

---

## 12. SQL, import and export

- **SQL import** uses Python's SQLite library for `.sql` and `.sql.gz` dumps. The importer accepts ordinary SQLite statements and rejects shell commands, external databases, virtual table creation and unsupported pragmas. The imported database opens as a working copy for export only.
- **SQL export** — full `iterdump()` dump to `.sql` or `.sql.gz`.
- **Database export** — the working copy as `.db`.
- Exports are downloaded through a POST form, so the token does not appear in the URL or browser history. Query string tokens are no longer accepted.

The SQL window also provides the manual cleanup script (section 9) with Copy and Download buttons.

---

## 13. Configuration and flags

| Flag | Default | Meaning |
|---|---|---|
| `--db` | automatic | database path; order: CLI → config → detected → platform default |
| `--host` | `127.0.0.1` | bind address. LAN requires IPv4, TLS and authentication |
| `--port` | `8099` | port; if busy → next one (up to +9) |
| `--no-browser` | off | do not open the browser |
| `--jf-service` | detected | `systemd:name`, `docker:container_name` or `windows:JellyfinServer` |
| `--jf-port` | from `network.xml` / 8096 | Jellyfin HTTP port, this session only |
| `--no-service-check` | off | do not block Upload while Jellyfin is running |

Environment variables:

| Variable | Meaning |
|---|---|
| `JF_BROWSER_CONFIG` | settings file path |
| `JF_SUDO_CMD` | sudo replacement (testing) |
| `JF_FORCE_LIMITED` | pretend there is no root (testing) |
| `APPIMAGE` | program directory inside an AppImage |

Settings can be changed in the UI (Settings, Setup, Connection, History). The config is portable and lives next to the program when that folder is writable.

---

## 14. Local API

The program exposes a local HTTP API used by the interface. GET endpoints and `/img` require the session cookie set by `/` (HttpOnly, SameSite=Strict), or an `X-Token` header. Most POST operations require the `X-Token` header (the token is injected into the page).

| Route | Method | Description |
|---|---|---|
| `/api/info` | GET | database state, `nodb`, `platform`, `loading`, `setup` |
| `/api/setup` | GET/POST | configuration, `db_default`, `db_options` |
| `/api/types` | GET | libraries or types |
| `/api/list` | GET | list: `type`, `sort`, `q`, `disk`, `limit`, `offset` |
| `/api/tree` | GET | item tree |
| `/api/problems` | GET | problems `{items,total,limit}` |
| `/api/disks` | GET | disks and mount points |
| `/api/export` | POST | working copy `.db` |
| `/api/export-sql` | POST | SQL dump / `.sql.gz` |
| `/api/import-sql` | POST | SQL dump import |
| `/api/orphans` | GET/POST | orphans in related tables; GET includes sample rows, POST `{clean:true}` removes them |
| `/api/open` | POST | open a database from a path |
| `/api/load` | POST | load a database file from the computer |
| `/api/delete` | POST | delete items |
| `/api/upload` | POST | Upload with backup |
| `/api/revert` | POST | restore a history entry |
| `/api/reload` | POST | discard changes |
| `/api/history` | GET/POST | history and cleanup |
| `/api/backup` / `/api/backups` | POST/GET | manual backups, including working-copy backups in the index |
| `/api/openfolder` | POST | open the backup folder (`{working:true}` opens working-copy backups) |
| `/api/settings` | POST | limits and data folder |
| `/api/priv` | GET/POST | privilege mode |
| `/api/service` | GET/POST | Jellyfin service |
| `/api/jellyfin` | GET/POST | Jellyfin detection/port |
| `/api/pickpath` / `/api/pickdir` | POST | system file/folder dialogs |

Errors are returned as JSON `{error}`; a missing database gives `409 {nodb:true}`, and missing privileges give `403 need_admin`.

---

## 15. Languages

The interface and API messages are available in:

**Polish, English, German, French, Spanish, Russian, Italian, Dutch**.

The language can be changed in the top menu or on the “Database not loaded” screen. The choice is remembered by the browser. Server error messages are translated based on the `X-Lang` header.

---

### Changes in 1.0.3

Right-click a title and choose **Delete** to remove it and its displayed descendants from the working copy. Structural Jellyfin folders, generated views and the UserData placeholder are hidden from editing.

Connection remembers the last confirmed port and retries about every five seconds while the window is open and Jellyfin is unavailable. Use **Port…** to change it.

The chosen theme is saved with the editor settings. Auto is the default. The Windows launcher defaults to Dark when a missing WebView2 Runtime makes it open the browser.

## 16. Limitations and notes

- The program does not automatically delete related rows; use the separate orphans section (it skips `UserData`, ignores empty/zero-GUID references and shows sample rows before cleaning).
- Disk checks work best when the program sees the same paths and mounts as Jellyfin. For a database from another machine, statuses may be `unknown`.
- On macOS there is no `/proc` — the program detects a missing folder but not a detached volume.
- systemd `automount` mounts without an fstab entry may not be recognized as expected.
- SQL import without the `sqlite3` CLI uses the slower built-in parser.
- In LIMITED mode, thumbnails from protected folders may not be displayed.
- Problem sorting on very large libraries may be slower — it analyses all matching rows.
- Windows portable and installer builds are described in [the Windows guide](windows/README.md). AppImage is experimental.
- The DMG and PKG builds were tested on Apple silicon. Windows service control through UAC requires Jellyfin to run as a Windows service.

---

## 17. Development and versioning

- Current public version: **1.0.5**.
- Local builds append a numeric revision to the public version. For example, `1.0.4.23`
  skips `1.0.4` and accepts `1.0.5`. Only three-part stable releases are eligible
  for GitHub updates. Windows version fields must be in the range 0–65535.
- Version scheme: `X` - main line / major change, `Y` - new features, `Z` - bugfixes or very small changes. The public main line uses **1.0.x** from 1.0.0; earlier 0.x.x and historical 1.x development releases remain in [`Versions.md`](Versions.md). The current release is `1.0.5`.
- Every public version has a `vX.Y.Z` tag and a GitHub release with a ZIP asset; changes are listed in [`Versions.md`](Versions.md).
- Release ZIPs are lightweight: program, UI, README/license and changelogs; test databases, internal analysis and runtime data are excluded.
- Build a release archive with `python scripts/build_release.py vX.Y.Z`.
- This document is updated with every release.

---

## 18. License

This project is released under the **MIT** license. See [`LICENSE`](LICENSE).

## Security in 1.0.5

Use Cockpit or SSH for remote access. Direct access requires a trusted certificate
for the server IP. Run in a terminal with `--host 192.168.1.20 --tls-cert cert.pem --tls-key key.pem --no-browser`.
Use the account `editor` and enter a password of at least 16 characters at startup.
Five failed attempts temporarily block the address for up to a minute. All clients
share one session. Run updates locally.

Ordinary users can view any readable image, including private photos referenced by
an untrusted database. Elevated reads only allow the Jellyfin metadata directory
under ProgramData or `/var/lib/jellyfin/metadata`, `/config/metadata`, `/metadata`.
Repeat `--image-dir /absolute/path` for additional trusted directories.
JPEG, PNG, BMP, GIF and WebP files up to 50 MiB, 32 MP and 16384 pixels per axis
are converted to static PNG previews up to 1600 pixels per axis.

Imports require space for working copies and are limited to 32 GiB including
expanded SQL. A SQL line or statement is limited to 16 × 1024² characters.
The updater requires an Ed25519 signature alongside the SHA-256 check.
Unsigned updates and builds without a pinned public key cannot auto-install.

### Installation and recovery

Manual cleanup generates a PowerShell script on Windows and a shell script
on macOS and Linux. Check the service and database path and back up your database before running it.
Windows setup stages the application and attempts rollback if deployment or version verification fails.
See `%LOCALAPPDATA%\JellyfinDBEditor\updates.log` for the automatic update result.
If recovery fails (42), preserve the `.jf-update-*` directory. Linux and macOS use native installers.
