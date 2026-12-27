"""Portable entry point. Both modes share the library beside the executable."""
import logging
import sys
from pathlib import Path

from canvas_player import main

if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["--ipad"]:
            from ipad_player import window
            window()
        else:
            main()
    except Exception as exc:
        from tkinter import messagebox
        log = Path(sys.executable).parent / "player-error.log"
        try:
            logging.basicConfig(filename=log, encoding="utf-8")
            logging.exception("Startup")
        except OSError:
            pass
        messagebox.showerror("MAIVERSE", str(exc))
