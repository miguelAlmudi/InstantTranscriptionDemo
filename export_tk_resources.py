"""Exporta os recursos zipfs do Tcl/Tk 9 usados pelo Python 3.14 no Windows."""

from pathlib import Path
import shutil
import sys
import tkinter as tk


ROOT = Path(__file__).resolve().parent
TARGET = ROOT / "build_support"


def main() -> int:
    if TARGET.exists():
        shutil.rmtree(TARGET)
    TARGET.mkdir(parents=True)

    root = tk.Tk()
    root.withdraw()
    try:
        tcl_source = root.tk.eval("info library")
        tk_source = root.tk.eval("set tk_library")
        root.tk.call(
            "file", "copy", "-force",
            tcl_source,
            str(TARGET / "tcl9.0"),
        )
        root.tk.call(
            "file", "copy", "-force",
            tk_source,
            str(TARGET / "tk9.0"),
        )
    finally:
        root.destroy()

    binaries = TARGET / "tk_binaries"
    binaries.mkdir()
    dll_dir = Path(sys.base_prefix) / "DLLs"
    candidates = [
        dll_dir / "_tkinter.pyd",
        dll_dir / "libtommath.dll",
        dll_dir / "zlib1.dll",
    ]
    candidates.extend(dll_dir.glob("tcl*.dll"))
    candidates.extend(dll_dir.glob("tk*.dll"))
    for source in dict.fromkeys(candidates):
        if source.is_file():
            shutil.copy2(source, binaries / source.name)

    print(f"Recursos Tcl/Tk exportados para: {TARGET}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
