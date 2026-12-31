# Jellyfin DB Editor

Browse and repair your local Jellyfin database (`jellyfin.db`) on Windows, Linux or macOS.
Find missing media, fix metadata and compare changes on a working copy before
you apply them to Jellyfin. **Removing database entries never deletes your media files.**

[Downloads](#downloads) · [Quick start](#quick-start) · [Cockpit plugin](#jellyfin-db-editor-for-cockpit) · [Safety](#safety)

## Desktop preview

These screenshots show the editor on Windows and Ubuntu. File pickers, drive
detection and service controls vary by operating system.

<img width="1917" height="1029" alt="Jellyfin DB Editor desktop preview 1" src="https://github.com/user-attachments/assets/f610c610-540a-4f61-b0ca-129047df4c5c" />

<img width="1657" height="901" alt="Jellyfin DB Editor desktop preview 2" src="https://github.com/user-attachments/assets/15a2e91e-18c7-40ad-8e69-963768d8890c" />

<details>
<summary>Show 11 more desktop screenshots</summary>

<img width="311" height="359" alt="Jellyfin DB Editor desktop preview 3" src="https://github.com/user-attachments/assets/33f29a7a-acf3-4102-97c3-793124789994" />

<img width="390" height="88" alt="Jellyfin DB Editor desktop preview 4" src="https://github.com/user-attachments/assets/02e45722-1d53-405d-a514-3d1e052c6f9a" />

<img width="954" height="398" alt="Jellyfin DB Editor desktop preview 5" src="https://github.com/user-attachments/assets/910e8b84-2c53-4964-9738-f0ff85f3462e" />

<img width="946" height="741" alt="Jellyfin DB Editor desktop preview 6" src="https://github.com/user-attachments/assets/e9b21352-0014-4322-a987-00d4cbd13db7" />

<img width="452" height="329" alt="Jellyfin DB Editor desktop preview 7" src="https://github.com/user-attachments/assets/1fab641c-537d-4cf2-be2e-bbf9424b559e" />

<img width="395" height="196" alt="Jellyfin DB Editor desktop preview 8" src="https://github.com/user-attachments/assets/8773b4f5-8420-47ce-b85f-fb95cadcd71f" />

<img width="1003" height="809" alt="Jellyfin DB Editor desktop preview 9" src="https://github.com/user-attachments/assets/0d06799f-2d9e-4ec6-8632-d8fda68f7298" />

<img width="531" height="362" alt="Jellyfin DB Editor desktop preview 10" src="https://github.com/user-attachments/assets/caf127e4-ce72-4d99-8490-a0fda46c76de" />

<img width="788" height="370" alt="Jellyfin DB Editor desktop preview 11" src="https://github.com/user-attachments/assets/c65f7c4e-7c98-453b-bb97-78bbff33fd45" />

<img width="529" height="268" alt="Jellyfin DB Editor desktop preview 12" src="https://github.com/user-attachments/assets/f2577172-ecd4-40e2-ab11-2e684bbbf537" />

<img width="1106" height="281" alt="Jellyfin DB Editor desktop preview 13" src="https://github.com/user-attachments/assets/0218386d-270d-408a-9972-ce35bf587c7d" />

</details>

## Downloads

Version **1.0.5**:

| Package | Download |
|---|---|
| Windows online (x64) | [Download the online installer (.exe)](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/jellyfin-db-editor_1.0.5_windows_x86_x64_setup.exe) |
| Windows offline (x64 WebView2) | [`jellyfin-db-editor_1.0.5_windows_x64_offline_setup.exe`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/jellyfin-db-editor_1.0.5_windows_x64_offline_setup.exe) |
| Windows portable (x64) | [`jellyfin-db-editor_1.0.5_windows_x64_portable.zip`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/jellyfin-db-editor_1.0.5_windows_x64_portable.zip) |
| Debian / Ubuntu | [`jellyfin-db-editor_1.0.5.deb`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/jellyfin-db-editor_1.0.5.deb) |
| Linux AppImage (x86_64) | [`Jellyfin-DB-Editor-1.0.5-x86_64.AppImage`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/Jellyfin-DB-Editor-1.0.5-x86_64.AppImage) |
| macOS Apple silicon (DMG) | [`Jellyfin-DB-Editor-1.0.5-macOS-arm64.dmg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/Jellyfin-DB-Editor-1.0.5-macOS-arm64.dmg) |
| macOS Apple silicon (PKG) | [`Jellyfin-DB-Editor-1.0.5-macOS-arm64.pkg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/Jellyfin-DB-Editor-1.0.5-macOS-arm64.pkg) |
| macOS Intel (DMG) | [`Jellyfin-DB-Editor-1.0.5-macOS-x86_64.dmg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/Jellyfin-DB-Editor-1.0.5-macOS-x86_64.dmg) |
| macOS Intel (PKG) | [`Jellyfin-DB-Editor-1.0.5-macOS-x86_64.pkg`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/Jellyfin-DB-Editor-1.0.5-macOS-x86_64.pkg) |
| Python source | [`jellyfin-db-editor_1.0.5.zip`](https://github.com/falezor/Jellyfin-Database-editor/releases/download/v1.0.5/jellyfin-db-editor_1.0.5.zip) |

Both Windows installers offer optional WebView2 setup and install the editor
for all users. The online version downloads the runtime from Microsoft. The
offline version includes the x64 runtime. Windows and macOS packages lack platform code signatures.

## Platform support

| Platform | Status |
|---|---|
| **Windows 10/11 x64** | **Supported** — native WebView2 window or browser fallback |
| **Linux** | **Supported** — Debian package or x86_64 AppImage with GTK/WebKit, or run the source with a browser |
| **macOS** | Apple silicon and Intel packages. DMG and PKG tested on Apple silicon. |
| **Remote administration** | Use the [Cockpit plugin](#jellyfin-db-editor-for-cockpit) on Linux with systemd. The desktop app listens only on the local computer. |

## Features

- **Database Repair** scans the working copy for broken links. Restore the system placeholder or review orphaned history before recovery or deletion. Upload creates a backup before deleting history.

- **Browse and edit.** Search by title or path and filter by library, item type or disk. Double-click an item in the list or series tree to edit metadata, JSON, paths and hierarchy.
- **Clean up the library.** Find missing files, duplicates and orphaned items. Review disconnected drives before deleting records. Right-click a title to remove it and its displayed descendants after confirmation.
- **Check related tables.** Preview orphaned rows, exclude `UserData` and ignore empty or zero-GUID references.
- **Compare changes.** Compare databases and backups, inspect field and JSON differences and check for warnings about different Jellyfin instances.
- **Manage Jellyfin.** Detect the server port or enter it manually. While **Connection** is open, the editor retries about every five seconds until Jellyfin responds. On supported installations, it can stop Jellyfin for an upload, restore or backup and restart it afterward.
- **Check Windows privileges.** The **USER** or **ADMIN** badge shows how the editor is running. Protected operations can request elevation through UAC.
- **Manage backups.** Save the original database or your working copy. In **History**, compare, restore or delete backups, open their folders and [exchange backups with Cockpit](#exchange-backups-with-cockpit) using `.jfbackup`.
- **Import and export.** Import or export SQL, save a complete `.db` file or generate a manual SQL cleanup script.
- **Customize the editor.** Choose from eight interface languages and Auto, Light or Dark themes. Move the data folder, including history and backups, from **Settings**.
- **Stay up to date.** Check for [stable releases](#desktop-updates) daily or on demand. Installed Windows builds support **Update and restart**.

## Jellyfin DB Editor for Cockpit

Manage Jellyfin directly from your Linux server’s Cockpit panel with
[Jellyfin DB Editor for Cockpit](https://github.com/falezor/cockpit-jellyfin-db-editor).
Browse the library, review edits on a private working copy and manage backups.
The plugin requires a local Jellyfin service managed by systemd.

[Download the GUI or CLI installer](https://github.com/falezor/cockpit-jellyfin-db-editor/releases/latest)

## Desktop updates

Starting with 1.0.5 the updater requires both an Ed25519 signature (the matching `.sig` asset) and SHA-256. Local builds use four numbers, for example `1.0.5.1`. They skip the matching base release and can update to a newer three-part stable version. Install 1.0.5 manually on early test builds without a pinned public key.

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

- Edits and deletions affect a temporary working copy in `<data_dir>/tmp`. Save a working-copy backup before closing the editor if you want to keep unapplied changes.
- **Upload** replaces the original database with your edited copy. **Restore** replaces it with a saved version or backup. Both check schema compatibility and run SQLite's `quick_check`.
- The option to back up the original before **Upload** or **Restore** is **on by default**. If you clear it, the editor skips that safety copy.
- The library editor hides and protects Jellyfin's structural folders, generated views and the placeholder for detached user data. It also guards against deleting records on unavailable drives.
- Manual backups live in `<data_dir>/backups` and working-copy backups in `<data_dir>/backups/working-copy`.
- The desktop app runs a local HTTP server on `127.0.0.1`, validates the `Host` header and protects API and image requests with a session cookie or token.

## Requirements

- **Windows 10/11 x64** uses WebView2 for the desktop window. The editor can open in your default browser if the runtime is missing.
- **Linux** uses GTK/WebKit for the desktop window. The Debian package declares its dependencies. Browser mode is also available.
- **macOS** uses WKWebView. Choose the package that matches your processor.
- **From source**, use Python 3.10 or later and a web browser.

## Quick start

### Windows

Run the installer, or unpack the x64 portable ZIP and start `jellyfin-db-editor.exe`.
The application stores user data outside `Program Files`.

### Linux `.deb`

```bash
sudo apt install ./jellyfin-db-editor_1.0.5.deb
jellyfin-db-editor
```

### Linux AppImage

```bash
chmod +x Jellyfin-DB-Editor-1.0.5-x86_64.AppImage
./Jellyfin-DB-Editor-1.0.5-x86_64.AppImage
```

### macOS

Choose **arm64** for Apple silicon or **x86_64** for Intel. Open the DMG and
drag Jellyfin DB Editor to Applications, or use the PKG installer to choose
an installation destination.

### From source

```bash
python3 -m pip install Pillow cryptography
python3 jf_browser.py
# Default URL: http://127.0.0.1:8099 (the port can change if busy)
```

Optional: `python3 jf_browser.py --db /path/to/jellyfin.db`. On first run, the
setup wizard asks for a data folder and a database.

Local access stays on loopback. For network administration use Cockpit or an SSH
tunnel. Direct LAN use requires HTTPS, a numeric IPv4 address and an interactive
password. See the extended guide for approved elevated artwork directories.

## Documentation

- **[README-extensive.md](README-extensive.md)** — full features, configuration, API and limitations.
- **[Versions.md](Versions.md)** — English version history.
- **[Wersje.md](Wersje.md)** — Polish version history.
- **[README-extensivePL.md](README-extensivePL.md)** — extensive documentation in Polish.
- **[Windows builds](windows/README.md)** and **[Linux and macOS builds](packaging/README.md)** — packaging instructions for a full checkout.

## License

MIT — see [LICENSE](LICENSE).
