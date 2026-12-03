"""SecurePlay standalone player."""
import argparse
import os
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from client.crypto_verifier import GrantError, PackageError, read_package
from client.drm_client import ActivationDenied, ConnectionFailed, check_connection, unlock_game
from client.game_library import CatalogError, GameLibrary, default_library, fetch_catalog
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


def size_label(size):
    if size >= 1024 * 1024:
        return f"{size / (1024 * 1024):.1f} MiB"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size} B"


class Launcher:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.events = SimpleQueue()
        self.child = None
        self.busy = False
        self.archive = None
        self.package = None
        self.trusted_publisher = args.publisher_key or Path(__file__).with_name("publisher_public_key.pem")
        self.library = GameLibrary(args.library, self.trusted_publisher)
        self.installed = {}
        self.catalog = {}
        self.catalog_address = None
        root.title("SecurePlay DRM")
        root.minsize(665, 530)
        root.geometry("725x640")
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
        style.configure("Treeview", background="#17263e", fieldbackground="#17263e",
                        foreground="#e5edf9", rowheight=29)
        style.map("Treeview", background=[("selected", "#2e5578")])
        style.configure("Treeview.Heading", background="#233954", foreground="#e5edf9")
        body = ttk.Frame(root, padding=(22, 17))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="SecurePlay DRM", style="Brand.TLabel").pack(anchor="w")
        self.address = tk.StringVar(value=args.server)
        ttk.Label(body, text="Server address").pack(anchor="w", pady=(6, 1))
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.address_entry = ttk.Entry(row, textvariable=self.address)
        self.address_entry.pack(side="left", fill="x", expand=True)
        self.refresh_button = ttk.Button(row, text="Refresh catalog", command=self.refresh)
        self.refresh_button.pack(side="right", padx=(8, 0))
        self.connection_state = tk.StringVar(value="Connection pending")
        ttk.Label(body, textvariable=self.connection_state, style="Muted.TLabel").pack(anchor="w", pady=(4, 8))
        if args.dev_http:
            ttk.Label(body, text="DEV ONLY • loopback HTTP is permitted").pack(anchor="w")

        self.tabs = ttk.Notebook(body)
        self.tabs.pack(fill="both", expand=True)
        self.catalog_tab = ttk.Frame(self.tabs, padding=14)
        self.play_tab = ttk.Frame(self.tabs, padding=14)
        self.tabs.add(self.catalog_tab, text="Game catalog")
        self.tabs.add(self.play_tab, text="Activate and play")
        self.make_catalog()
        self.address.trace_add("write", lambda *_: self.catalog_buttons())
        body = self.play_tab
        self.title = tk.StringVar(value="Choose a downloaded game or open a package")
        ttk.Label(body, textvariable=self.title, style="Status.TLabel",
                  wraplength=580).pack(anchor="w", pady=(0, 8))
        packages = ttk.Frame(body)
        packages.pack(fill="x", pady=(0, 12))
        self.import_button = ttk.Button(packages, text="Open downloaded ZIP", command=self.open_zip)
        self.import_button.pack(side="left")
        self.folder_button = ttk.Button(packages, text="Open package folder", command=self.open_folder)
        self.folder_button.pack(side="left", padx=8)
        self.code = tk.StringVar()
        ttk.Label(body, text="Activation code").pack(anchor="w")
        self.code_entry = ttk.Entry(body, textvariable=self.code, show="•", exportselection=False)
        self.code_entry.pack(fill="x", pady=(3, 8))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(4, 10))
        self.play_button = ttk.Button(actions, text="Activate and Play", command=self.play)
        self.play_button.pack(side="left")
        self.check_button = ttk.Button(actions, text="Check connection", command=self.connection)
        self.check_button.pack(side="left", padx=8)
        self.state = tk.StringVar(value="Locked")
        self.detail = tk.StringVar(value="Enter the activation code supplied by the publisher.")
        ttk.Label(body, textvariable=self.state, style="Status.TLabel").pack(anchor="w")
        ttk.Label(body, textvariable=self.detail, wraplength=540).pack(anchor="w")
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
        bundled = Path(__file__).resolve().parent
        package = args.package or (bundled if (bundled / "manifest.json").is_file() else None)
        self.submit(self.startup, self.address.get().strip(), package, args.package is not None)
        root.after(75, self.poll)

    def make_catalog(self):
        tab = self.catalog_tab
        ttk.Label(tab, text="Local game library").pack(anchor="w")
        self.library_path = tk.StringVar(value=str(self.library.root))
        path_field = ttk.Entry(tab, textvariable=self.library_path, state="readonly")
        path_field.pack(fill="x", pady=(3, 10))
        table = ttk.Frame(tab)
        table.pack(fill="both", expand=True)
        self.games = ttk.Treeview(table, columns=("title", "size", "release", "local"), show="headings",
                                  selectmode="browse", height=9)
        for column, label, width in (("title", "Game", 235), ("size", "Size", 75),
                                     ("release", "Release", 100), ("local", "On this device", 145)):
            self.games.heading(column, text=label)
            self.games.column(column, width=width, minwidth=width, stretch=column == "title")
        scroll = ttk.Scrollbar(table, orient="vertical", command=self.games.yview)
        self.games.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.games.pack(side="left", fill="both", expand=True)
        self.games.bind("<<TreeviewSelect>>", lambda event: self.catalog_buttons())
        actions = ttk.Frame(tab)
        actions.pack(fill="x", pady=(10, 5))
        self.download_button = ttk.Button(actions, text="Preload / Download", command=self.download)
        self.download_button.pack(side="left")
        self.select_button = ttk.Button(actions, text="Select downloaded game", command=self.use_download)
        self.select_button.pack(side="left", padx=8)
        management = ttk.Frame(tab)
        management.pack(fill="x", pady=(0, 5))
        self.open_folder_button = ttk.Button(management, text="Open Game Folder", command=self.open_game_folder)
        self.open_folder_button.pack(side="left")
        self.remove_button = ttk.Button(management, text="Remove Downloaded Game", command=self.confirm_removal)
        self.remove_button.pack(side="left", padx=8)
        self.transfer = ttk.Progressbar(tab, mode="determinate")
        self.transfer.pack(fill="x", pady=(4, 3))
        self.catalog_notice = tk.StringVar(value="Loading games…")
        ttk.Label(tab, textvariable=self.catalog_notice, wraplength=575).pack(anchor="w")

    def selected_id(self):
        return next(iter(self.games.selection()), None)

    def catalog_buttons(self):
        game_id = self.selected_id()
        remote, local = self.catalog.get(game_id), self.installed.get(game_id)
        can_use = not self.busy and self.child is None
        current = local is not None and (remote is None or local.matches(remote))
        same_server = self.address.get().strip() == self.catalog_address
        self.download_button.state(["!disabled"] if can_use and remote and not current and same_server
                                   else ["disabled"])
        self.select_button.state(["!disabled"] if can_use and current else ["disabled"])
        local_state = ["!disabled"] if can_use and local else ["disabled"]
        self.open_folder_button.state(local_state)
        self.remove_button.state(local_state)

    def render_catalog(self, selected=None):
        selected = selected or self.selected_id()
        self.games.delete(*self.games.get_children())
        for game_id in dict.fromkeys((*self.catalog, *self.installed)):
            remote, local = self.catalog.get(game_id), self.installed.get(game_id)
            if local:
                local_status = "Downloaded" if not remote or local.matches(remote) else "Update available"
            else:
                local_status = "Not downloaded"
            title = remote.title if remote else local.manifest.title
            size = remote.size if remote else local.size
            release = remote.status if remote else "Unknown"
            self.games.insert("", "end", iid=game_id, values=(title, size_label(size), release, local_status))
        if selected and self.games.exists(selected):
            self.games.selection_set(selected)
            self.games.see(selected)
        self.catalog_buttons()

    def startup(self, address, package, show_package):
        if package:
            try:
                self.inspect_package(package, show_package)
            except PackageError as exc:
                self.events.put(("status", "Package verification failed", str(exc)))
        self.load_catalog(address)

    def refresh(self):
        self.catalog_notice.set("Loading games…")
        self.connection_state.set("Checking server…")
        self.submit(self.load_catalog, self.address.get().strip())

    def load_catalog(self, address):
        try:
            directory = self.library.directory()
        except CatalogError:
            directory = self.library.root
        self.events.put(("library", self.library.scan(), directory))
        try:
            games = fetch_catalog(address, self.args.ca, self.args.dev_http, self.report)
        except (ConnectionFailed, CatalogError) as exc:
            self.events.put(("catalog", {}, None, str(exc)))
            self.events.put(("connection", "Catalog unavailable"))
            return
        self.events.put(("catalog", games, address,
                         "Select a game to download." if games else "No published games."))
        self.events.put(("connection", "Catalog connected"))

    def download(self):
        game = self.catalog.get(self.selected_id())
        address = self.address.get().strip()
        if not game or address != self.catalog_address:
            self.catalog_notice.set("Refresh the catalog for this server before downloading.")
            return
        self.transfer.configure(mode="determinate", maximum=1, value=0)
        self.catalog_notice.set(f"Connecting to download {game.title}…")
        self.reset_checks()
        self.submit(self.download_selected, game, address)

    def download_selected(self, game, address):
        try:
            local = self.library.download(game, address, self.args.ca, self.args.dev_http, self.report,
                                          lambda received, total: self.events.put(("progress", received, total)))
        except (CatalogError, ConnectionFailed, PackageError) as exc:
            self.events.put(("download-error", str(exc)))
            return
        self.events.put(("downloaded", local))

    def use_download(self):
        local = self.installed.get(self.selected_id())
        if local:
            self.select_package(local.path)

    def open_game_folder(self):
        local = self.installed.get(self.selected_id())
        if local is None:
            return
        try:
            path = self.library.local_path(local)
            if not path.is_file():
                self.forget_download(local.manifest.game_id)
                self.catalog_notice.set("The downloaded package is no longer on this device.")
                return
            if os.name == "nt":
                os.startfile(path.parent)
            else:
                self.catalog_notice.set("Open Game Folder is available on Windows.")
        except CatalogError as exc:
            self.catalog_notice.set(str(exc))
        except OSError:
            self.catalog_notice.set("Windows Explorer could not open the game folder.")

    def confirm_removal(self):
        local = self.installed.get(self.selected_id())
        if local and messagebox.askyesno(
            "Remove Downloaded Game",
            f'Remove the local encrypted download of "{local.manifest.title}" from this device?',
            default=messagebox.NO, parent=self.root,
        ):
            self.submit(self.remove_download, local)

    def remove_download(self, local):
        try:
            self.library.remove(local)
        except CatalogError as exc:
            self.events.put(("catalog-notice", str(exc)))
            return
        self.events.put(("removed", local.manifest.game_id))

    def forget_download(self, game_id):
        installed = self.installed.copy()
        installed.pop(game_id, None)
        self.update_library(installed)

    def update_library(self, installed):
        if any(local.path == self.package and game_id not in installed
               for game_id, local in self.installed.items()):
            self.package = None
            self.title.set("Choose a downloaded game or open a package")
            self.code.set("")
            self.reset_checks()
            self.state.set("Locked")
            self.detail.set("This game is no longer downloaded. Select a package to play.")
        self.installed = installed
        self.render_catalog()

    def accept_package(self, path, manifest, show):
        self.package = path.resolve()
        self.title.set(f"{manifest.title}  ·  v{manifest.version}")
        self.code.set("")
        self.state.set("Locked")
        self.detail.set("Enter this game's activation code, then select Activate and Play.")
        if show:
            self.tabs.select(self.play_tab)
            self.code_entry.focus_set()

    def update_progress(self, received, total):
        if total:
            self.transfer.stop()
            self.transfer.configure(mode="determinate", maximum=total, value=received)
            progress = f"{size_label(received)} / {size_label(total)}"
        else:
            if str(self.transfer.cget("mode")) != "indeterminate":
                self.transfer.configure(mode="indeterminate")
                self.transfer.start(50)
            progress = size_label(received)
        phase = "Verifying package" if total and received == total else "Downloading"
        self.catalog_notice.set(f"{phase} · {progress}")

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
        self.package = None
        self.tabs.select(self.play_tab)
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
            self.root.minsize(665, 530)
        else:
            self.inspector.pack(fill="x")
            self.toggle.configure(text="Hide Security Inspector")
            self.root.update_idletasks()
            self.root.minsize(665, max(530, min(self.root.winfo_reqheight(), self.root.winfo_screenheight() - 64)))

    def submit(self, operation, *values):
        self.busy = True
        self.play_button.state(["disabled"])
        self.check_button.state(["disabled"])
        self.import_button.state(["disabled"])
        self.folder_button.state(["disabled"])
        self.refresh_button.state(["disabled"])
        self.address_entry.state(["disabled"])
        self.catalog_buttons()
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

    def inspect_package(self, path, show=True):
        if not self.trusted_publisher.is_file():
            raise PackageError("Start the launcher with a trusted --publisher-key PEM to import a package.")
        package = read_package(path, self.report, self.trusted_publisher)
        self.events.put(("package", path, package.manifest, show))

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
                elif event == "package":
                    self.accept_package(*data)
                elif event == "library":
                    installed, directory = data
                    self.library_path.set(str(directory))
                    self.update_library(installed)
                elif event == "removed":
                    self.forget_download(data[0])
                    self.catalog_notice.set("Local download removed. You can download it again.")
                elif event == "catalog-notice":
                    self.catalog_notice.set(data[0])
                elif event == "catalog":
                    self.catalog, self.catalog_address, notice = data
                    self.catalog_notice.set(notice)
                    self.render_catalog()
                elif event == "progress":
                    self.update_progress(*data)
                elif event == "downloaded":
                    local = data[0]
                    self.installed[local.manifest.game_id] = local
                    self.render_catalog(local.manifest.game_id)
                    self.transfer.stop()
                    self.transfer.configure(mode="determinate", maximum=local.size, value=local.size)
                    self.catalog_notice.set(f"{local.manifest.title} downloaded and verified.")
                    self.accept_package(local.path, local.manifest, True)
                elif event == "download-error":
                    self.transfer.stop()
                    self.transfer.configure(mode="determinate", maximum=1, value=0)
                    self.catalog_notice.set(data[0])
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
            self.refresh_button.state(["!disabled"])
            self.address_entry.state(["!disabled"])
            self.check_button.state(["!disabled"])
            self.catalog_buttons()
            if self.child is None:
                self.import_button.state(["!disabled"])
                self.folder_button.state(["!disabled"])
                self.play_button.state(["!disabled"] if self.package else ["disabled"])
        self.root.after(75, self.poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, help="Path to a package directory or portal download ZIP")
    parser.add_argument("--library", type=Path, default=default_library(),
                        help="Local directory for verified encrypted downloads")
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
