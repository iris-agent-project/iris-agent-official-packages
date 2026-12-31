"""The library beside this program: Tailscale's client, in Go, by its C names.

Each function answers a string of its own, which is freed here. A call that
waits doesn't hold up the program's other threads.
"""
import ctypes
import json
import os
import platform

HERE = os.path.dirname(os.path.abspath(__file__))


class Client:
    def __init__(self):
        path = os.path.join(HERE, "lib", "libtailscale-%s.so" % platform.machine())
        self.held = ctypes.CDLL(path)
        self.held.ts_free.argtypes, self.held.ts_free.restype = [ctypes.c_void_p], None

    def ask(self, name, *given):
        function = getattr(self.held, name)
        function.argtypes, function.restype = [ctypes.c_char_p] * len(given), ctypes.c_void_p
        at = function(*(one.encode("utf-8") for one in given))
        try:
            return ctypes.string_at(at).decode("utf-8")
        finally:
            self.held.ts_free(at)

    def start(self, identity, name, front):
        """Begins to join the network. It answers "" once it has begun."""
        with open(os.path.join(os.path.dirname(HERE), "manifest.json"), "rb") as file:
            reaches = json.loads(file.read())["wayIn"]["reaches"]
        return self.ask("ts_start", json.dumps({
            "identity": identity, "name": name, "folder": os.path.join(os.environ.get("TMPDIR", "/tmp"), "tailscale"),
            "front": front, "proxy": os.environ["HTTPS_PROXY"], "reaches": reaches}))

    def state(self):
        """How the client stands, or None when it doesn't say."""
        said = self.ask("ts_state")
        return json.loads(said) if said else None

    def identity(self):
        """The machine's identity when it changed since the last call, or
        None. It is a secret."""
        said = self.ask("ts_identity")
        return json.loads(said) if said else None

    def sign_in(self):
        """Asks for a page to sign in at. It comes in a later state."""
        self.ask("ts_sign_in")

    def publish(self, answer):
        return self.ask("ts_publish", answer)

    def sign_out(self):
        return self.ask("ts_sign_out")
