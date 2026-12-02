"""SecurePlay standalone player."""
import argparse
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from client.crypto_verifier import GrantError, PackageError, read_package
from client.drm_client import ActivationDenied, ConnectionFailed, check_connection, unlock_game
from client.game_loader import ArchiveGame, start_archive, start_game
from shared.archives import ArchiveError

CHECKS = ("Encryption", "Signature algorithm", "Key size", "TLS", "Package signature",
          "Payload integrity", "License status", "Release status", "Challenge validation",
          "Grant verification", "GCM tag", "Decrypted in memory", "Package type",
          "Game identity", "Publisher key storage")

COLORS = {"success": "#9ce4cc", "failed": "#ffacac", "pending": "#f1c78d", "info": "#c9d6e7"}


def check_color(name, value):
    text = value.lower()
    if any(word in text for word in ("failed", "invalid", "mismatch", "rejected")):
        return COLORS["failed"]
    if text in {"pending", "awaiting release"} or text.startswith("dev only"):
        return COLORS["pending"]
    if name in {"Package type", "Game identity", "Publisher key storage", "Encryption",
                "Signature algorithm", "Key size"}:
        return COLORS["info"]
    return COLORS["success"]
DENIAL_STATES = {"awaiting_release": "Awaiting release", "invalid_license": "Invalid license",
                 "malformed": "Invalid license", "rate_limited": "Locked",
                 "wrong_package": "Package verification failed"}


class Launcher:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.events = SimpleQueue()
        self.child = None
        self.busy = False
        self.archive = None
        self.package = args.package
        self.trusted_publisher = args.publisher_key or Path(__file__).with_name("publisher_public_key.pem")
        root.title("SecurePlay DRM")
        root.minsize(560, 470)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.configure(background="#111c2f")
        style = ttk.Style(root)
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 11), foreground="#e5edf9", background="#111c2f")
        style.configure("TEntry", fieldbackground="#243650", foreground="#ffffff",
                        insertcolor="#ffffff", padding=7)
        style.configure("TButton", background="#284460", padding=(12, 7), borderwidth=0)
        style.map("TButton", background=[("active", "#33577b"), ("disabled", "#202d42")],
                  foreground=[("disabled", "#9aabbd")])
        style.configure("Brand.TLabel", font=("Segoe UI", 24, "bold"))
        style.configure("Status.TLabel", font=("Segoe UI", 14, "bold"), foreground="#9ce4cc")
        style.configure("Muted.TLabel", foreground="#bccce0")
        body = ttk.Frame(root, padding=(26, 20))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="SecurePlay DRM", style="Brand.TLabel").pack(anchor="w")
        self.title = tk.StringVar(value="Reading package…")
        ttk.Label(body, textvariable=self.title, style="Muted.TLabel").pack(anchor="w", pady=(0, 8))
        packages = ttk.Frame(body)
        packages.pack(fill="x", pady=(0, 12))
        self.import_button = ttk.Button(packages, text="Open downloaded ZIP", command=self.open_zip)
        self.import_button.pack(side="left")
        self.folder_button = ttk.Button(packages, text="Open package folder", command=self.open_folder)
        self.folder_button.pack(side="left", padx=8)
        self.address = tk.StringVar(value=args.server)
        self.code = tk.StringVar()
        ttk.Label(body, text="Server address").pack(anchor="w")
        ttk.Entry(body, textvariable=self.address).pack(fill="x", pady=(3, 8))
        ttk.Label(body, text="Activation code").pack(anchor="w")
        ttk.Entry(body, textvariable=self.code, show="•", exportselection=False).pack(fill="x", pady=(3, 8))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(4, 10))
        self.play_button = ttk.Button(actions, text="Activate and Play", command=self.play)
        self.play_button.pack(side="left")
        self.check_button = ttk.Button(actions, text="Check connection", command=self.connection)
        self.check_button.pack(side="left", padx=8)
        self.state = tk.StringVar(value="Locked")
        self.detail = tk.StringVar(value="Enter the activation code supplied by the publisher.")
        self.connection_state = tk.StringVar(value="Connection pending")
        ttk.Label(body, textvariable=self.state, style="Status.TLabel").pack(anchor="w")
        ttk.Label(body, textvariable=self.detail, wraplength=500).pack(anchor="w")
        ttk.Label(body, textvariable=self.connection_state, style="Muted.TLabel").pack(anchor="w")
        if args.dev_http:
            ttk.Label(body, text="DEV ONLY • loopback HTTP is permitted").pack(anchor="w")
        self.toggle = ttk.Button(body, text="Show Security Inspector", command=self.toggle_inspector)
        self.toggle.pack(anchor="w", pady=(12, 0))
        self.inspector = ttk.Frame(body, padding=(0, 6))
        canvas = tk.Canvas(self.inspector, height=166, highlightthickness=0, background="#111c2f")
        scrollbar = ttk.Scrollbar(self.inspector, orient="vertical", command=canvas.yview)
        scrollbar.pack(side="right", fill="y")
        canvas.pack(side="left", fill="x", expand=True)
        canvas.configure(yscrollcommand=scrollbar.set)
        rows = ttk.Frame(canvas)
        region = canvas.create_window((0, 0), window=rows, anchor="nw")
        rows.bind("<Configure>", lambda event: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda event: canvas.itemconfigure(region, width=event.width))

        def scroll(event):
            canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
            return "break"

        canvas.bind("<MouseWheel>", scroll)
        self.results, self.result_labels = {}, {}
        for row, label in enumerate(CHECKS):
            name = ttk.Label(rows, text=label)
            name.grid(row=row, column=0, sticky="nw", padx=(0, 16), pady=2)
            value = tk.StringVar(value="Pending")
            self.results[label] = value
            result = ttk.Label(rows, textvariable=value, wraplength=305, foreground=COLORS["pending"])
            result.grid(row=row, column=1, sticky="w", pady=2)
            self.result_labels[label] = result
            name.bind("<MouseWheel>", scroll)
            result.bind("<MouseWheel>", scroll)
        if self.package and (self.package.is_file() or (self.package / "manifest.json").is_file()):
            self.select_package(self.package)
        else:
            self.package = None
            self.title.set("Select an encrypted game package")
        root.after(75, self.poll)

    def close(self):
        if self.busy or self.archive or isinstance(self.child, ArchiveGame):
            messagebox.showinfo("SecurePlay DRM", "Wait for the current operation or close the game first.")
        else:
            self.root.destroy()

    def open_zip(self):
        path = filedialog.askopenfilename(filetypes=[("SecurePlay package", "*.zip")])
        if path:
            self.select_package(Path(path))

    def open_folder(self):
        path = filedialog.askdirectory()
        if path:
            self.select_package(Path(path))

    def set_check(self, name, text):
        self.results[name].set(text)
        self.result_labels[name].configure(foreground=check_color(name, text))

    def reset_checks(self):
        for name in CHECKS:
            self.set_check(name, "Pending")

    def select_package(self, path):
        self.package = path
        self.title.set("Reading package…")
        self.reset_checks()
        self.code.set("")
        self.state.set("Locked")
        self.detail.set("Checking the package against the trusted publisher key…")
        self.submit(self.inspect_package, path)

    def toggle_inspector(self):
        if self.inspector.winfo_manager():
            self.inspector.pack_forget()
            self.toggle.configure(text="Show Security Inspector")
            self.root.minsize(560, 470)
        else:
            self.inspector.pack(fill="x")
            self.toggle.configure(text="Hide Security Inspector")
            self.root.update_idletasks()
            self.root.minsize(560, min(self.root.winfo_reqheight(), self.root.winfo_screenheight() - 64))

    def submit(self, operation, *values):
        self.busy = True
        self.play_button.state(["disabled"])
        self.check_button.state(["disabled"])
        self.import_button.state(["disabled"])
        self.folder_button.state(["disabled"])
        Thread(target=self.run_task, args=(operation, values), daemon=True).start()

    def run_task(self, operation, values):
        try:
            operation(*values)
        except PackageError as exc:
            self.events.put(("status", "Package verification failed", str(exc)))
        except GrantError as exc:
            self.events.put(("status", "Locked", str(exc)))
        except ActivationDenied as exc:
            self.events.put(("status", DENIAL_STATES[exc.code], str(exc)))
        except ConnectionFailed as exc:
            self.events.put(("connection", "Server unavailable"))
            self.events.put(("status", "Server unavailable", str(exc)))
        except ArchiveError as exc:
            self.events.put(("status", "Package verification failed", str(exc)))
        except (OSError, RuntimeError):
            self.events.put(("status", "Locked", "The game process could not start."))
        finally:
            self.events.put(("done",))

    def report(self, name, result):
        self.events.put(("check", name, result))

    def inspect_package(self, path):
        if not self.trusted_publisher.is_file():
            raise PackageError("Start the launcher with a trusted --publisher-key PEM to import a package.")
        package = read_package(path, self.report, self.trusted_publisher)
        self.events.put(("title", f"{package.manifest.title}  ·  v{package.manifest.version}"))
        self.events.put(("status", "Locked", "Enter the activation code supplied by the publisher."))

    def connection(self):
        self.set_check("TLS", "Pending")
        self.connection_state.set("Checking connection…")
        self.submit(self.check_server, self.address.get())

    def check_server(self, address):
        check_connection(address, self.args.ca, self.args.dev_http, self.report)
        self.events.put(("connection", "Activation server reachable"))
        if not self.child:
            self.events.put(("status", "Locked", "Ready to activate."))

    def play(self):
        if self.busy or self.child or not self.package:
            return
        self.reset_checks()
        self.state.set("Locked")
        self.detail.set("Verifying package and requesting authorization…")
        self.connection_state.set("Connection pending")
        self.submit(self.unlock, self.package, self.address.get(), self.code.get())
        self.code.set("")

    def unlock(self, path, address, code):
        if not self.trusted_publisher.is_file():
            raise PackageError("A trusted publisher PEM is required.")
        manifest, source = unlock_game(path, address, code, self.args.ca, self.args.dev_http,
                                       self.report, trusted_publisher=self.trusted_publisher)
        if getattr(manifest, "package_type", "python") == "zip":
            self.events.put(("archive", manifest, source))
        else:
            child = start_game(source, legacy=manifest.format_version == 1)
            self.events.put(("child", child))

    def launch_archive(self, source, entry):
        self.events.put(("child", start_archive(source, entry)))

    def check_game_exit(self):
        try:
            result = self.child.poll()
        except OSError:
            self.child = None
            self.state.set("Locked")
            self.detail.set("Game closed, but the temporary folder could not be removed.")
            return
        if result is not None:
            self.child = None
            self.state.set("Locked")
            self.detail.set("Game closed. Activate again to play." if result == 0
                            else "The game process exited with an error.")

    def poll(self):
        try:
            while True:
                event, *data = self.events.get_nowait()
                if event == "check":
                    name, value = data
                    self.set_check(name, value)
                    if name == "TLS" and (value.startswith("Certificate") or value.startswith("DEV")):
                        self.connection_state.set("Server responded")
                    if name == "Grant verification" and value.startswith("Signature,"):
                        self.state.set("Authorization successful")
                        self.detail.set("Authenticating encrypted game…")
                elif event == "status":
                    self.state.set(data[0])
                    self.detail.set(data[1])
                elif event == "title":
                    self.title.set(data[0])
                elif event == "connection":
                    self.connection_state.set(data[0])
                elif event == "archive":
                    self.archive = data
                elif event == "child":
                    self.child = data[0]
                    self.state.set("Game unlocked")
                    self.detail.set("The verified game was started from a temporary folder."
                                    if isinstance(self.child, ArchiveGame)
                                    else "The verified game was started from memory.")
                elif event == "done":
                    self.busy = False
        except Empty:
            pass
        if self.child is not None:
            self.check_game_exit()
        if self.archive and not self.busy:
            manifest, source = self.archive
            approved = messagebox.askyesno(
                "Run portable game?",
                f"Run {manifest.title} ({manifest.entry_point})? The verified archive will be "
                "extracted temporarily and the game will run with your Windows user permissions.",
                default=messagebox.NO,
            )
            self.archive = None
            if approved:
                self.submit(self.launch_archive, source, manifest.entry_point)
            else:
                self.state.set("Locked")
                self.detail.set("Archive launch canceled.")
        if not self.busy:
            self.check_button.state(["!disabled"])
            if self.child is None:
                self.import_button.state(["!disabled"])
                self.folder_button.state(["!disabled"])
                self.play_button.state(["!disabled"] if self.package else ["disabled"])
        self.root.after(75, self.poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=Path(__file__).resolve().parent,
                        help="Path to a package directory or portal download ZIP")
    parser.add_argument("--publisher-key", type=Path, help="Trusted ECDSA public key PEM")
    parser.add_argument("--server", default="https://localhost:8443")
    parser.add_argument("--ca", type=Path, help="Trusted CA certificate PEM, outside the package")
    parser.add_argument("--dev-http", action="store_true", help="DEV ONLY: allow HTTP on loopback")
    args = parser.parse_args()
    root = tk.Tk()
    Launcher(root, args)
    root.mainloop()


if __name__ == "__main__":
    main()
