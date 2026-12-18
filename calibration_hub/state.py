"""The hub's copy of the master's datasets, fed by a sync_struct Subscriber.

The master's `datasets` notifier holds `key -> (persist, value)`. The first
message is the whole database ("init"), then one mod per modification. Most
mods replace a whole key (setitem/delitem on the root); mutate_dataset sends
mods with a path into one key's value. Either way only one top-level key
changes, and that is the key the hub looks at.
"""
import time

from sipyco.sync_struct import process_mod


class DatasetState:
    """The datasets as the master publishes them, plus the current and previous value of the watched keys.

    `datasets` is the Subscriber's target. For each watched key, `current`
    holds the value now (None: no such dataset) and `previous` the value it
    had before its last change while the hub was running (lost on restart;
    the `changes` table will keep it later). Listeners are called with the
    list of watched keys that changed, or an empty list when only the
    connection changed.
    """

    def __init__(self, watched_keys):
        self.watched_keys = list(watched_keys)
        self.datasets = {}
        self.current = {key: None for key in self.watched_keys}
        self.previous = {key: None for key in self.watched_keys}
        self.changed_at = {key: None for key in self.watched_keys}  # time.time() of the last change seen
        self.connected = False
        self.listeners = []

    # The two Subscriber callbacks

    def init(self, struct):
        """target_builder: the master sent the whole database (on every (re)connection)."""
        self.datasets = struct
        self.connected = True
        changed = self._refresh(self.watched_keys)
        self._notify(changed)
        return self.datasets

    def on_mod(self, mod):
        """notify_cb: called after the Subscriber applied `mod` to `datasets` (also called for init)."""
        if mod["action"] == "init":
            return
        key = changed_key(mod)
        if key in self.current:
            self._notify(self._refresh([key]))

    def disconnected(self):
        self.connected = False
        self._notify([])

    # For tests and the fake master: apply a mod the way the Subscriber does

    def apply(self, mod):
        if mod["action"] == "init":
            self.init(mod["struct"])
        else:
            process_mod(self.datasets, mod)
            self.on_mod(mod)

    def _refresh(self, keys):
        """Update current/previous from `datasets` for these keys; returns the ones whose value changed."""
        changed = []
        for key in keys:
            entry = self.datasets.get(key)
            value = entry[1] if entry is not None else None
            if not _same(value, self.current[key]):
                if self.current[key] is not None:
                    self.previous[key] = self.current[key]
                self.current[key] = value
                self.changed_at[key] = time.time()
                changed.append(key)
        return changed

    def _notify(self, changed):
        for listener in self.listeners:
            listener(changed)


def changed_key(mod):
    """The top-level dataset key a (non-init) mod changes."""
    if mod["path"]:
        return mod["path"][0]
    return mod.get("key")


def _same(a, b):
    # Watched values are JSON strings; anything else (arrays) is compared by identity
    # so a numpy array never ends up in a truth test.
    if isinstance(a, str) and isinstance(b, str):
        return a == b
    return a is b
