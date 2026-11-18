# One Tap

[简体中文](README.zh-CN.md)

One Tap is a Windows desktop launcher. Group apps, documents, folders and websites into a **scene**, then open them in order with one click. A report scene might open a writing app, the current report and a dashboard URL.

One Tap is the first project from Tiny AI Tools, a collection of AI-written tools for everyday tasks.

## Getting started

The interface starts in Simplified Chinese. To switch to English, open **设置 (Settings)** on the home page and choose **English** under **语言 (Language)**. The change takes effect immediately, and One Tap remembers your choice the next time it opens. To switch back, select **简体中文** in the same menu.

1. Open **`dist/One Tap.exe`** from a Windows x64 build. The single executable includes Python and Tk. You can also run the source checkout as described below.
2. Choose **+ New scene**, name it and select the apps or files you need. You can search the Start menu, drag in shortcuts, pick a folder or paste a URL.
3. Arrange the launch order. Double-click an item to set a delay or wait for your confirmation. Select a tag, click **Save scene**, then click **Launch**.
4. To launch it from the desktop, open the card’s **More** menu and choose **Create desktop shortcut**. The shortcut follows the scene’s ID through renames and edits. After moving the executable or the source checkout, regenerate shortcuts that point to the old location.

## Storage and backups

Open **Settings** on the home page to see the full path to **`scenes.json`**, which holds scenes, tags, launch order and wait settings. Choose **Change folder…** to select the folder One Tap should use.

| Destination | What happens |
| --- | --- |
| A folder without `scenes.json` | One Tap copies the current scenes and tags there, keeps the original and uses the new copy for future saves. |
| A folder with a valid `scenes.json` | One Tap asks before switching to its contents. Both files are preserved. |
| The default folder | Choose **Use default location**. The same copy or switch rules apply. |

New installations use `%LOCALAPPDATA%\OneTap\scenes.json`. On upgrade, if no location has been selected and the new default library has no scenes or custom tags, One Tap continues using the previous `%LOCALAPPDATA%\YijianKaigong\scenes.json` when present. The EXE and source versions share the location preference in `%LOCALAPPDATA%\OneTap\settings.json`.

To back up, copy the active `scenes.json` from the path shown in Settings. To restore a backup, put it in a folder under that filename and select the folder in Settings. If a previously selected file is unavailable at startup, One Tap lets you locate an existing copy. Referenced apps and documents stay at their original paths.

Language is a per-user preference stored separately from the scene library. Switching languages preserves your scene names, custom tags and launch targets. You can open a backup or choose another scene folder and keep the same interface language.

## Everyday controls

- The home page starts on the built-in **Default** tag. Click another tag to filter, or **All scenes** to see every scene. Removing a custom tag returns its scenes to Default.
- The **－** window button minimizes to the Windows notification area. Double-click the icon to restore the window, or right-click to exit. Windows controls whether the icon appears beside the clock or in the hidden-icons menu.
- Apps, Windows shortcuts, files, folders, HTTP(S) pages and Steam links are supported. Original shortcut arguments are preserved. For identifiable executables, you can skip launch if the same executable path is already running.
- A successful launch status means Windows accepted the request. Use manual confirmation when the next item depends on an app being ready. If a launch fails, you can retry, skip it or stop the remaining steps.

## Development

Run these commands from the directory containing this README. The application uses the Python standard library and Windows APIs. For source use, install **Python 3.10+ for Windows with Tkinter**.

| Task | Command |
| --- | --- |
| Run the checkout | `python launcher.pyw` or double-click `Open One Tap.cmd` |
| Run the tests | `python -m unittest discover -v` |
| Install in an active virtual environment | `python -m pip install -e .` |
| Run the installed package | `python -m one_tap` |

To build the standalone EXE on Windows x64, run the following in PowerShell. The build tool is only needed on the build machine.

```powershell
python -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm OneTap.spec
```

The output is `dist/One Tap.exe`. The build has been verified with Python 3.12.10.

```text
one_tap/
├── src/one_tap/       Application package and icon
├── tests/             Unit and Windows integration tests
├── launcher.pyw       Source and frozen entry point
├── Open One Tap.cmd   Double-click launcher for the source checkout
├── OneTap.spec        PyInstaller build recipe
├── pyproject.toml     Python package metadata
├── README.md          English guide
└── README.zh-CN.md    Chinese guide
```
