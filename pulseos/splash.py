# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Full-screen splash shown while the browser starts. Closed by the launcher."""
import tkinter as tk
from pathlib import Path

BG = "#0a0b0e"
LOGO = Path(__file__).resolve().parent.parent / "static" / "server-logo.png"


def main():
    root = tk.Tk()
    root.attributes("-fullscreen", True)
    root.attributes("-topmost", True)   # stays over the browser's blank window until the TV page has painted
    root.configure(bg=BG, cursor="none")
    frame = tk.Frame(root, bg=BG)
    frame.place(relx=0.5, rely=0.5, anchor="center")
    try:
        logo = tk.PhotoImage(file=str(LOGO))
        logo = logo.subsample(max(1, logo.width() // 220))
        tk.Label(frame, image=logo, bg=BG).pack()
        root.logo = logo
    except tk.TclError:
        pass
    tk.Label(frame, text="PULSE", fg="#f2f3f5", bg=BG, font=("DejaVu Sans", 40, "normal")).pack(pady=(24, 0))
    tk.Label(frame, text="Starting…", fg="#5e8bff", bg=BG, font=("DejaVu Sans", 16)).pack(pady=18)
    root.after(65000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
