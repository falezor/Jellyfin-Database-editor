# Jellyfin DB Editor

A local viewer and cleaner for Jellyfin's `jellyfin.db`. It runs a small HTTP
server on `127.0.0.1` and opens a native desktop window (WebView2 on Windows,
GTK/WebKit on Linux, WKWebView on macOS) or the default browser. The original database and
media files stay untouched until you explicitly use **Upload** or **Revert**.

## Jellyfin DB Editor for Cockpit

Manage Jellyfin directly from your Linux server’s Cockpit panel with
[Jellyfin DB Editor for Cockpit](https://github.com/falezor/cockpit-jellyfin-db-editor).
Browse the library, review edits on a private working copy and manage backups.
The plugin requires a local Jellyfin service managed by systemd.

[Download the GUI or CLI installer](https://github.com/falezor/cockpit-jellyfin-db-editor/releases/latest)

## Desktop preview
Windows/ubuntu version, should be the same +- on other systems, functionality and file search works differently.

<img width="1917" height="1029" alt="image" src="https://github.com/user-attachments/assets/f610c610-540a-4f61-b0ca-129047df4c5c" />

<img width="1657" height="901" alt="image" src="https://github.com/user-attachments/assets/15a2e91e-18c7-40ad-8e69-963768d8890c" />

<img width="311" height="359" alt="image" src="https://github.com/user-attachments/assets/33f29a7a-acf3-4102-97c3-793124789994" />

<img width="390" height="88" alt="image" src="https://github.com/user-attachments/assets/02e45722-1d53-405d-a514-3d1e052c6f9a" />

<img width="954" height="398" alt="image" src="https://github.com/user-attachments/assets/910e8b84-2c53-4964-9738-f0ff85f3462e" />

<img width="946" height="741" alt="image" src="https://github.com/user-attachments/assets/e9b21352-0014-4322-a987-00d4cbd13db7" />

<img width="452" height="329" alt="image" src="https://github.com/user-attachments/assets/1fab641c-537d-4cf2-be2e-bbf9424b559e" />

<img width="395" height="196" alt="image" src="https://github.com/user-attachments/assets/8773b4f5-8420-47ce-b85f-fb95cadcd71f" />

<img width="1003" height="809" alt="image" src="https://github.com/user-attachments/assets/0d06799f-2d9e-4ec6-8632-d8fda68f7298" />

<img width="531" height="362" alt="image" src="https://github.com/user-attachments/assets/caf127e4-ce72-4d99-8490-a0fda46c76de" />

<img width="788" height="370" alt="image" src="https://github.com/user-attachments/assets/c65f7c4e-7c98-453b-bb97-78bbff33fd45" />

<img width="529" height="268" alt="image" src="https://github.com/user-attachments/assets/f2577172-ecd4-40e2-ab11-2e684bbbf537" />

<img width="1106" height="281" alt="image" src="https://github.com/user-attachments/assets/0218386d-270d-408a-9972-ce35bf587c7d" />


## Downloads

Version **1.0.3**:

| Package | Download |
|---|---|
| Windows online (x64) | [Download the online installer (.exe)](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/jellyfin-db-editor_1.0.3_windows_x86_x64_setup.exe) |
| Windows offline (x64 WebView2) | [`jellyfin-db-editor_1.0.3_windows_x64_offline_setup.exe`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/jellyfin-db-editor_1.0.3_windows_x64_offline_setup.exe) |
| Windows portable (x64) | [`jellyfin-db-editor_1.0.3_windows_x64_portable.zip`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/jellyfin-db-editor_1.0.3_windows_x64_portable.zip) |
| Debian / Ubuntu | [`jellyfin-db-editor_1.0.3.deb`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/jellyfin-db-editor_1.0.3.deb) |
| Linux AppImage (x86_64) | [`Jellyfin-DB-Editor-1.0.3-x86_64.AppImage`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/Jellyfin-DB-Editor-1.0.3-x86_64.AppImage) |
| macOS Apple silicon (DMG) | [`Jellyfin-DB-Editor-1.0.3-macOS-arm64.dmg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/Jellyfin-DB-Editor-1.0.3-macOS-arm64.dmg) |
| macOS Apple silicon (PKG) | [`Jellyfin-DB-Editor-1.0.3-macOS-arm64.pkg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/Jellyfin-DB-Editor-1.0.3-macOS-arm64.pkg) |
| macOS Intel (DMG) | [`Jellyfin-DB-Editor-1.0.3-macOS-x86_64.dmg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/Jellyfin-DB-Editor-1.0.3-macOS-x86_64.dmg) |
| macOS Intel (PKG) | [`Jellyfin-DB-Editor-1.0.3-macOS-x86_64.pkg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/Jellyfin-DB-Editor-1.0.3-macOS-x86_64.pkg) |
| Python source | [`jellyfin-db-editor_1.0.3.zip`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.3/jellyfin-db-editor_1.0.3.zip) |

Both Windows installers offer optional WebView2 setup and install the editor
for all users. The online version downloads the runtime from Microsoft. The
offline version includes the x64 runtime. Windows and macOS packages are unsigned.

## Platform support

| Platform | Status |
|---|---|
| **Windows 10/11 x64** | **Supported** — native WebView2 window or browser fallback |
| **Linux** | **Supported** — Debian package or x86_64 AppImage with GTK/WebKit, or run the source with a browser |
| **macOS** | Apple silicon and Intel packages. DMG and PKG tested on Apple silicon. |
| **Headless server / remote UI** | **Pending** — the current interface is local-desktop oriented; remote/headless access is planned separately |

## Features

- browse libraries, item types, series and movies, with search and per-disk filtering,
- edit basic and advanced metadata (Data JSON, path, hierarchy) from a double-click dialog in the list or series tree,
- **orphan cleaning for related tables** — preview sample rows, skip `UserData`, and ignore empty/zero-GUID references,
- **change the program data folder from Settings** — moves history and backups with progress,
- detect missing files, unmounted or detached disks, duplicates, orphaned items and orphaned rows in related tables,
- safely delete items from a working copy, with protection for unavailable disks,
- **Upload** and **Revert** with a backup, version history and schema validation,
- restore manual backups with the same safeguards as Upload,
- **backup visibility:** the History window shows the manual-backup and working-copy folders with **Open folder** buttons; working-copy backups are listed alongside original backups and can be restored or deleted,
- stop Jellyfin automatically before Upload/Restore/original backup, with an optional no-confirmation mode,
- import/export SQL, export the full database as `.db`, and generate a manual SQL cleanup script,
- **Compare** tab: compare databases and changes; field-level differences, JSON diff and instance warnings,
- **8 interface languages**, portable configuration, native window on Windows, Linux and macOS, with browser fallback.

Screenshots:

<img width="760" height="629" alt="Jellyfin DB Editor editor dialog" src="https://github.com/user-attachments/assets/feee6aca-7439-40e4-ae2d-d0e7a25b5f05" />

<img width="754" height="770" alt="Jellyfin DB Editor metadata fields" src="https://github.com/user-attachments/assets/723020a4-35b2-4116-b1d0-b221bc8a72c6" />

<img width="400" height="83" alt="Jellyfin DB Editor orphan cleaning" src="https://github.com/user-attachments/assets/46d880c8-e25a-4312-b18c-fdf36c181625" />

<img width="675" height="300" alt="Jellyfin DB Editor upload and history" src="https://github.com/user-attachments/assets/d6df1a98-b39e-4e10-b092-76fefc557477" />

<img width="448" height="324" alt="Jellyfin DB Editor connection settings" src="https://github.com/user-attachments/assets/c204bfae-206d-4918-86e6-bdf0b6cd893c" />

<img width="451" height="212" alt="Jellyfin DB Editor SQL tools" src="https://github.com/user-attachments/assets/64285f7e-215a-4a37-b3ca-3ac9e5171742" />

<img width="860" height="666" alt="Jellyfin DB Editor language and theme settings" src="https://github.com/user-attachments/assets/4001eedb-210d-4c04-8456-f574d2bb2257" />

<img width="948" height="733" alt="Jellyfin DB Editor compare view" src="https://github.com/user-attachments/assets/06b40880-0f75-41b4-8dda-e1a42f63294b" />

## Desktop updates

The local desktop UI checks [public stable releases](https://github.com/falezor/Jellyfin-Database-editor/releases/latest) in the background once every 24 hours while open, or on the next launch. **Settings → Updates** lets you disable this check or check manually. The last result and preference are saved beside the settings file. Checks send no database contents or paths to GitHub.

Click the new version in the top bar to see release notes. Download runs only on request, as a regular user. The editor checks the package size and SHA-256 against GitHub release metadata before saving it in a new folder under `~/Downloads`.

Finish database operations and resolve pending edits first. On Windows choose **Update and restart** and approve UAC. The editor closes, verifies the full installer again, runs it without the wizard, checks the installed version and reopens as the original user. If you cancel UAC, reopen the editor manually. macOS and Debian can open their system installer on normal exit. For portable ZIP, source ZIP and AppImage, close the editor and replace the program manually, keeping your data and settings.

## Exchange backups with Cockpit

In **History**, choose **Export .jfbackup** next to a saved snapshot, manual
backup or working-copy backup. **Open backup folder** shows the exported file.
In Cockpit 0.9.1 or later, use **Backups → Import backup**. To transfer a
backup in the other direction, export it from Cockpit and use **History →
Import backup** in the desktop app. Both apps also accept standalone SQLite
backups. Import adds a new copy. Restoring it requires a separate confirmation.

The file contains the entire database, including private account data. It is
unencrypted. SHA-256 detects corruption but cannot authenticate the sender.
Use trusted files only. Media files and server settings outside the database
are excluded. Media paths remain unchanged.

## Safety

- the original database is only changed by **Upload** or **Revert**,
- deletions happen on a working copy in `<data_dir>/tmp`, removed when the program exits,
- the pre-Upload backup is taken from the live file, and the new database passes `quick_check`,
- manual backups are stored in `<data_dir>/backups`; working-copy backups in `<data_dir>/backups/working-copy`,
- the server listens only on `127.0.0.1`, validates the `Host` header and protects API/image reads with a session cookie or token.

## Requirements

### Windows

- Windows 10 or 11 (x64),
- Microsoft Edge WebView2 Runtime for the native window (the installer falls back to the browser if it is missing).

### Linux

- Python 3.10+ and the packages declared by the `.deb`,
- a graphical desktop for the native GTK/WebKit window; browser mode also works.

## Quick start

### Windows

Run the installer, or unpack the x64 portable ZIP and start `jellyfin-db-editor.exe`.
The application stores user data outside `Program Files`.

### Linux `.deb`

```bash
sudo apt install ./jellyfin-db-editor_1.0.3.deb
jellyfin-db-editor
```

### Linux AppImage

```bash
chmod +x Jellyfin-DB-Editor-1.0.3-x86_64.AppImage
./Jellyfin-DB-Editor-1.0.3-x86_64.AppImage
```

### macOS

Choose **arm64** for Apple silicon or **x86_64** for Intel. Open the DMG and
drag Jellyfin DB Editor to Applications, or use the PKG installer to choose
an installation destination.

### From source

```bash
python3 jf_browser.py
# http://127.0.0.1:8099
```

Optional: `python3 jf_browser.py --db /path/to/jellyfin.db`. On first run, the
setup wizard asks for a data folder and a database.

## Documentation

- **[README-extensive.md](README-extensive.md)** — full features, configuration, API and limitations.
- **[Versions.md](Versions.md)** — English version history.
- **[Wersje.md](Wersje.md)** — Polish version history.
- **[README-extensivePL.md](README-extensivePL.md)** — extensive documentation in Polish.
- **[Windows builds](windows/README.md)** and **[Linux and macOS builds](packaging/README.md)** — packaging instructions for a full checkout.

## License

MIT — see [LICENSE](LICENSE).
