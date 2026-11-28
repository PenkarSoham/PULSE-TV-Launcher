# Part of PULSE TV Launcher. Copyright 2026 Soham Penkar.
# SPDX-License-Identifier: Apache-2.0
"""Full-screen splash shown while the browser starts. Closed by the launcher."""
import tkinter as tk


def main():
    root = tk.Tk()
    root.attributes("-fullscreen", True)
    root.configure(bg="#05060a", cursor="none")
    frame = tk.Frame(root, bg="#05060a")
    frame.place(relx=0.5, rely=0.5, anchor="center")
    tk.Label(frame, text="PULSE", fg="#ffffff", bg="#05060a", font=("DejaVu Sans", 64, "bold")).pack()
    tk.Label(frame, text="Starting…", fg="#4f8cff", bg="#05060a", font=("DejaVu Sans", 20)).pack(pady=20)
    root.after(65000, root.destroy)
    root.mainloop()


if __name__ == "__main__":
    main()
