from pathlib import Path

project = Path(SPECPATH)
source = project / "src"
icon = source / "one_tap" / "launcher.ico"
a = Analysis(
    [str(project / "launcher.pyw")],
    pathex=[str(source)],
    datas=[(str(icon), "one_tap")],
)
exe = EXE(
    PYZ(a.pure),
    a.scripts,
    a.binaries,
    a.datas,
    name="One Tap",
    icon=str(icon),
    console=False,
    upx=False,
)
