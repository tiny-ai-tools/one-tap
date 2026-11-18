# One Tap

[English](README.md)

One Tap 是一个 Windows 桌面启动器。把应用、文档、文件夹和网页放进同一个**场景**，就能按你设定的顺序一键打开。例如，「写报告」可以同时准备好写作软件、报告草稿和数据看板。

One Tap 是 Tiny AI Tools 的第一个项目，这个系列用 AI 编写小工具来处理日常任务。

## 第一次使用

界面默认使用简体中文。在首页打开 **设置**，在 **语言** 下选择 **English** 即可切换。界面会立即更新，重启后仍使用所选语言。要切回中文，在英文首页打开 **Settings → Language**，选择 **简体中文**。

1. 双击 Windows x64 独立版 **`dist/One Tap.exe`**。单文件 EXE 自带 Python 和 Tk，也可以按下文的方法从源码运行。
2. 点击 **新建场景**，输入名称。可以从开始菜单搜索软件、拖入快捷方式、选择文件和文件夹，或粘贴网址。
3. 调整启动顺序。双击某项可设置延时或等你确认后再启动。选择标签，保存场景，然后点击 **启动**。
4. 想从桌面启动时，在卡片的 **更多** 菜单中选择 **生成桌面快捷方式**。快捷方式按场景 ID 启动，改名、换启动项后仍能使用。移动 EXE 或源码目录后，请重新生成指向旧位置的快捷方式。

## 存储位置和备份

在首页打开 **设置**，可以看到当前 **`scenes.json`** 的完整路径。该文件保存场景、标签、启动顺序和等待设置。点击 **更改文件夹…** 可选择今后使用的位置。

| 目标位置 | 切换结果 |
| --- | --- |
| 没有 `scenes.json` 的文件夹 | 复制当前场景和标签，保留原文件，以后保存到新位置。 |
| 已有有效 `scenes.json` 的文件夹 | 确认后切换到其中的场景和标签，两处文件都会保留。 |
| 默认文件夹 | 点击 **使用默认位置**，按照相同规则复制或切换。 |

新安装默认使用 `%LOCALAPPDATA%\OneTap\scenes.json`。从旧版升级时，如果还未设置存储位置，且新默认位置没有场景或自定义标签，One Tap 会优先使用已有的旧版文件 `%LOCALAPPDATA%\YijianKaigong\scenes.json`。存储位置偏好单独保存在 `%LOCALAPPDATA%\OneTap\settings.json`，EXE 和源码版共用这项设置。

备份时，复制设置页显示的 `scenes.json`。恢复时，把备份以同名文件放入文件夹，再到设置里选中该文件夹。如果启动时找不到或无法读取之前选定的场景文件，也可以重新定位已有副本。场景引用的程序和文档仍使用各自的原路径。

界面语言是当前 Windows 用户的偏好，单独保存在场景库之外。切换语言会保留你填写的场景名、自定义标签和启动目标。切换场景目录或打开备份后，界面继续使用你选定的语言。

## 日常操作

- 首页默认显示内置 **默认** 标签。点击其他标签可筛选，点击 **全部场景** 可看全部。删除自定义标签后，其中的场景会回到「默认」。
- 点击窗口的 **－** 最小化到 Windows 通知区域，双击托盘图标恢复，右键可退出。图标在时钟旁还是在「隐藏的图标」里，由 Windows 决定。
- 支持应用、Windows 快捷方式、普通文件、文件夹、HTTP(S) 网页和 Steam 链接。直接添加原快捷方式可保留启动参数。对可识别的程序，可按可执行文件完整路径跳过已经运行的实例。
- **已发起启动** 表示 Windows 接受了请求。下一步需要等待程序就绪时，可以设置手动确认。启动失败可重试、跳过或停止后续步骤。

## 开发与打包

以下命令均在本 README 所在目录执行。应用使用 Python 标准库和 Windows API。从源码运行需要 **Windows 版 Python 3.10 或更高版本，并包含 Tkinter**。

| 操作 | 命令 |
| --- | --- |
| 从源码运行 | `python launcher.pyw`，或双击 `Open One Tap.cmd` |
| 运行测试 | `python -m unittest discover -v` |
| 安装到当前虚拟环境 | `python -m pip install -e .` |
| 运行已安装的包 | `python -m one_tap` |

在 Windows x64 的 PowerShell 中执行以下命令可打包独立版。只有构建机器需要安装 PyInstaller。

```powershell
python -m venv .venv-build
.\.venv-build\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\.venv-build\Scripts\python.exe -m PyInstaller --noconfirm OneTap.spec
```

输出文件为 `dist/One Tap.exe`。构建已在 Python 3.12.10 上验证。

```text
one_tap/
├── src/one_tap/       应用源码包和图标
├── tests/             单元测试和 Windows 集成测试
├── launcher.pyw       源码和独立版启动入口
├── Open One Tap.cmd   源码版双击入口
├── OneTap.spec        PyInstaller 构建配置
├── pyproject.toml     Python 包元数据
├── README.md          英文说明
└── README.zh-CN.md    中文说明
```
