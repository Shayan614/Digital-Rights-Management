"""SecurePlay standalone player."""
import argparse
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import tkinter as tk
from tkinter import ttk

from client.crypto_verifier import GrantError, PackageError, read_package
from client.drm_client import ActivationDenied, ConnectionFailed, activate, check_connection
from client.game_loader import start_game

CHECKS = ("Encryption", "Signature algorithm", "Key size", "TLS", "Package signature",
          "Payload integrity", "License status", "Release status", "Challenge validation",
          "Grant verification", "GCM tag", "Decrypted in memory")
DENIAL_STATES = {"awaiting_release": "Awaiting release", "invalid_license": "Invalid license",
                 "malformed": "Invalid license", "rate_limited": "Locked",
                 "wrong_package": "Package verification failed"}


class Launcher:
    def __init__(self, root, args):
        self.root, self.args = root, args
        self.events = SimpleQueue()
        self.child = None
        self.busy = False
        root.title("SecurePlay DRM")
        root.minsize(560, 392)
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
        ttk.Label(body, textvariable=self.title, style="Muted.TLabel").pack(anchor="w", pady=(0, 16))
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
        self.results = {}
        for row, label in enumerate(CHECKS):
            ttk.Label(self.inspector, text=label).grid(row=row, column=0, sticky="w", padx=(0, 16))
            value = tk.StringVar(value="Pending")
            self.results[label] = value
            ttk.Label(self.inspector, textvariable=value, wraplength=340).grid(row=row, column=1, sticky="w")
        self.submit(self.inspect_package)
        root.after(75, self.poll)

    def toggle_inspector(self):
        if self.inspector.winfo_manager():
            self.inspector.pack_forget()
            self.toggle.configure(text="Show Security Inspector")
        else:
            self.inspector.pack(fill="x")
            self.toggle.configure(text="Hide Security Inspector")

    def submit(self, operation, *values):
        self.busy = True
        self.play_button.state(["disabled"])
        self.check_button.state(["disabled"])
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
        except (OSError, RuntimeError):
            self.events.put(("status", "Locked", "The game process could not start."))
        finally:
            self.events.put(("done",))

    def report(self, name, result):
        self.events.put(("check", name, result))

    def inspect_package(self):
        package = read_package(self.args.package, self.report)
        self.events.put(("title", f"{package.manifest.title}  ·  v{package.manifest.version}"))

    def connection(self):
        self.results["TLS"].set("Pending")
        self.connection_state.set("Checking connection…")
        self.submit(self.check_server, self.address.get())

    def check_server(self, address):
        check_connection(address, self.args.ca, self.args.dev_http, self.report)
        self.events.put(("connection", "Activation server reachable"))
        if not self.child:
            self.events.put(("status", "Locked", "Ready to activate."))

    def play(self):
        if self.busy or self.child:
            return
        for value in self.results.values():
            value.set("Pending")
        self.state.set("Locked")
        self.detail.set("Verifying package and requesting authorization…")
        self.connection_state.set("Connection pending")
        self.submit(self.unlock, self.address.get(), self.code.get())
        self.code.set("")

    def unlock(self, address, code):
        source = activate(self.args.package, address, code, self.args.ca, self.args.dev_http,
                          self.report)
        child = start_game(source)
        self.events.put(("child", child))

    def poll(self):
        try:
            while True:
                event, *data = self.events.get_nowait()
                if event == "check":
                    name, value = data
                    self.results[name].set(value)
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
                elif event == "child":
                    self.child = data[0]
                    self.state.set("Game unlocked")
                    self.detail.set("The verified game was started from memory.")
                elif event == "done":
                    self.busy = False
        except Empty:
            pass
        if self.child is not None and (result := self.child.poll()) is not None:
            self.child = None
            self.state.set("Locked")
            self.detail.set("Game closed. Activate again to play." if result == 0
                            else "The game process exited with an error.")
        if not self.busy:
            self.check_button.state(["!disabled"])
            if self.child is None:
                self.play_button.state(["!disabled"])
        self.root.after(75, self.poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, default=Path(__file__).resolve().parent)
    parser.add_argument("--server", default="https://localhost:8443")
    parser.add_argument("--ca", type=Path, help="Trusted CA certificate PEM, outside the package")
    parser.add_argument("--dev-http", action="store_true", help="DEV ONLY: allow HTTP on loopback")
    args = parser.parse_args()
    root = tk.Tk()
    Launcher(root, args)
    root.mainloop()


if __name__ == "__main__":
    main()
