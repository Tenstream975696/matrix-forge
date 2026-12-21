import json
import os
import subprocess
import threading
import tkinter as tk
from tkinter import messagebox
import urllib.error
import urllib.request
import webbrowser
import zipfile

BASE_URL = "https://matrix-forge.onrender.com"
INSTALL_ROOT = os.path.join(os.path.expanduser("~"), "MatrixForgeGames")

GAMES = {
    "grid": {
        "title": "GRID - The Factory Game",
        "version_url": f"{BASE_URL}/api/grid_version",
        "demo_url": f"{BASE_URL}/static/downloads/grid_demo.zip",
        "exe_name": "GRID.exe",
    },
    "neon_harbor": {
        "title": "Neon Harbor",
        "version_url": f"{BASE_URL}/api/neon_harbor_version",
        "demo_url": f"{BASE_URL}/static/downloads/neon_harbor_demo.zip",
        "exe_name": "NeonHarbor.exe",
    },
}

BG = "#0A182F"
CARD = "#102444"
BORDER = "#224272"
TEXT = "#F0F5FF"
MUTED = "#9CB3D1"
ACCENT = "#00E676"


class MatrixForgeLauncher:
    def __init__(self, root):
        self.root = root
        self.root.title("Matrix Forge Launcher")
        self.root.geometry("760x500")
        self.root.configure(bg=BG)
        self.username = None
        self.owned_games = []
        self.fullscreen = False
        self.root.bind("<F11>", self.toggle_fullscreen)
        self.status_var = tk.StringVar(value="Sign in to sync your Matrix Forge library.")
        self.build_ui()

    def toggle_fullscreen(self, _event=None):
        self.fullscreen = not self.fullscreen
        self.root.attributes("-fullscreen", self.fullscreen)

    def build_ui(self):
        header = tk.Frame(self.root, bg=CARD, height=64, highlightbackground=ACCENT, highlightthickness=1)
        header.pack(fill="x")
        tk.Label(header, text="MATRIX FORGE", fg=ACCENT, bg=CARD, font=("Segoe UI", 16, "bold")).pack(side="left", padx=20, pady=14)
        tk.Button(header, text="Open Website", bg="#1C345C", fg=TEXT, relief="flat", font=("Segoe UI", 10, "bold"),
                  command=lambda: webbrowser.open(BASE_URL)).pack(side="right", padx=16, pady=14)

        login_frame = tk.Frame(self.root, bg=CARD, highlightbackground=BORDER, highlightthickness=1)
        login_frame.pack(fill="x", padx=24, pady=16)

        tk.Label(login_frame, text="Email", fg=MUTED, bg=CARD, font=("Segoe UI", 9, "bold")).grid(row=0, column=0, padx=(16, 6), pady=12)
        self.email_entry = tk.Entry(login_frame, bg=BG, fg=TEXT, insertbackground=ACCENT, relief="flat", width=26)
        self.email_entry.grid(row=0, column=1, padx=6, pady=12, ipady=4)

        tk.Label(login_frame, text="Password", fg=MUTED, bg=CARD, font=("Segoe UI", 9, "bold")).grid(row=0, column=2, padx=(12, 6), pady=12)
        self.pw_entry = tk.Entry(login_frame, show="*", bg=BG, fg=TEXT, insertbackground=ACCENT, relief="flat", width=20)
        self.pw_entry.grid(row=0, column=3, padx=6, pady=12, ipady=4)

        tk.Button(login_frame, text="Log In", bg=ACCENT, fg="#000000", relief="flat", font=("Segoe UI", 10, "bold"),
                  command=self.login).grid(row=0, column=4, padx=14, pady=12)

        cards = tk.Frame(self.root, bg=BG)
        cards.pack(fill="both", expand=True, padx=24, pady=6)

        for idx, (slug, info) in enumerate(GAMES.items()):
            card = tk.Frame(cards, bg=CARD, highlightbackground=BORDER, highlightthickness=1, padx=18, pady=18)
            card.grid(row=0, column=idx, sticky="nsew", padx=8, pady=8)
            cards.columnconfigure(idx, weight=1)
            tk.Label(card, text=info["title"], fg=TEXT, bg=CARD, font=("Segoe UI", 14, "bold")).pack(anchor="w")
            tk.Label(card, text=f"Auto-updates from {BASE_URL}", fg=MUTED, bg=CARD, font=("Segoe UI", 9)).pack(anchor="w", pady=(4, 16))
            tk.Button(card, text="Play / Update", bg=ACCENT, fg="#000000", relief="flat", font=("Segoe UI", 11, "bold"),
                      command=lambda s=slug: self.launch_or_update(s)).pack(fill="x", ipady=6)

        tk.Label(self.root, textvariable=self.status_var, fg=ACCENT, bg=BG, font=("Segoe UI", 10)).pack(pady=10)

    def login(self):
        email = self.email_entry.get().strip()
        password = self.pw_entry.get()
        if not email or not password:
            messagebox.showwarning("Matrix Forge", "Enter both email and password.")
            return
        self.status_var.set("Signing in...")

        def worker():
            try:
                payload = json.dumps({"email": email, "password": password}).encode("utf-8")
                req = urllib.request.Request(
                    f"{BASE_URL}/api/launcher/login",
                    data=payload,
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=10) as resp:
                    data = json.loads(resp.read().decode("utf-8"))
                self.username = data.get("username")
                self.owned_games = data.get("owned_games", [])
                self.root.after(0, lambda: self.status_var.set(
                    f"Signed in as {self.username} | Owned: {', '.join(self.owned_games) or 'Demo access'}"
                ))
            except Exception as exc:
                self.root.after(0, lambda: self.status_var.set(f"Login failed: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def launch_or_update(self, slug):
        info = GAMES[slug]
        game_dir = os.path.join(INSTALL_ROOT, slug)
        os.makedirs(game_dir, exist_ok=True)
        exe_path = os.path.join(game_dir, info["exe_name"])
        zip_path = os.path.join(game_dir, f"{slug}.zip")

        self.status_var.set(f"Preparing {info['title']}...")

        def worker():
            try:
                if not os.path.exists(exe_path):
                    self.root.after(0, lambda: self.status_var.set(f"Downloading {info['title']}..."))
                    urllib.request.urlretrieve(info["demo_url"], zip_path)
                    with zipfile.ZipFile(zip_path, "r") as zf:
                        zf.extractall(game_dir)
                if os.path.exists(exe_path):
                    self.root.after(0, lambda: self.status_var.set(f"Launching {info['title']}..."))
                    subprocess.Popen([exe_path], cwd=game_dir)
                else:
                    self.root.after(0, lambda: self.status_var.set(
                        f"{info['exe_name']} not found after extract. Opening website..."
                    ))
                    webbrowser.open(BASE_URL)
            except Exception as exc:
                self.root.after(0, lambda: self.status_var.set(f"Error: {exc}"))

        threading.Thread(target=worker, daemon=True).start()


def main():
    root = tk.Tk()
    MatrixForgeLauncher(root)
    root.mainloop()


if __name__ == "__main__":
    main()
