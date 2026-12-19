"""The hub's copy of the master's datasets, fed by a sync_struct Subscriber.

The master's `datasets` notifier holds `key -> (persist, value)`. The first
message is the whole database ("init"), then one mod per modification. Most
mods replace a whole key (setitem/delitem on the root); mutate_dataset sends
mods with a path into one key's value. Either way only one top-level key
changes, and that is the key the hub looks at.
"""
import logging
import time

from sipyco.sync_struct import process_mod

logger = logging.getLogger(__name__)


class DatasetState:
    """The datasets as the master publishes them, plus the current and previous value of the watched keys.

    `datasets` is the Subscriber's target. For each watched key, `current`
    holds the value now (None: no such dataset) and `previous` the value it
    had before its last change.

    With a `store` (store.Store), every change of a tracked dataset (watched,
    or persistent) is written to its `changes` table before the listeners
    hear of it; `previous` then comes from the table, so it survives a
    restart of the hub, and the watched keys start from their last stored
    values until the master answers. Without one, `previous` only knows
    changes seen while the hub runs.

    The other persistent datasets (the raw section) are followed too, in
    `raw`: key -> value. Broadcast-only datasets, which scans change on every
    point, are not. Listeners are called with the list of keys that changed
    (watched or raw), or an empty list when only the connection changed.
    """

    def __init__(self, watched_keys, store=None):
        self.watched_keys = list(watched_keys)
        self.store = store
        self.datasets = {}
        self.current = {key: None for key in self.watched_keys}
        self.previous = {key: None for key in self.watched_keys}
        self.changed_at = {key: None for key in self.watched_keys}  # time.time() of the last change seen
        self.raw = {}  # persistent datasets that aren't watched: key -> value
        self.connected = False
        self.listeners = []
        if store is not None:
            self._load_from_store()

    # The two Subscriber callbacks

    def init(self, struct):
        """target_builder: the master sent the whole database (on every (re)connection)."""
        self.datasets = struct
        self.connected = True
        if self.store is not None:
            tracked = {key: entry[1] for key, entry in struct.items()
                       if key in self.current or _is_persistent(entry)}
            self._store_call(self.store.sync, tracked)
        changed = self._refresh(self.watched_keys)
        changed += self._refresh_raw(self.datasets)
        self._notify(changed)
        return self.datasets

    def on_mod(self, mod):
        """notify_cb: called after the Subscriber applied `mod` to `datasets` (also called for init)."""
        if mod["action"] == "init":
            return
        key = changed_key(mod)
        entry = self.datasets.get(key)
        if self.store is not None:
            if key in self.current:
                self._store_call(self.store.record, key, entry[1] if entry else None, entry is not None)
            elif _is_persistent(entry) or key in self.raw:
                persistent = _is_persistent(entry)
                self._store_call(self.store.record, key, entry[1] if persistent else None, persistent)
        if key in self.current:
            self._notify(self._refresh([key]))
        elif key in self.raw or _is_persistent(self.datasets.get(key)):
            # A mod with a path changes the value in place, so it can't be compared: always a change.
            if _is_persistent(entry):
                self.raw[key] = entry[1]
            else:
                del self.raw[key]  # deleted, or no longer persistent
            self._notify([key])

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
                if self.store is not None:
                    self.previous[key] = self._store_call(self.store.previous, key)
                elif self.current[key] is not None:
                    self.previous[key] = self.current[key]
                self.current[key] = value
                self.changed_at[key] = time.time()
                changed.append(key)
        return changed

    def _load_from_store(self):
        """Start the watched keys from their last stored values (shown with "master offline" until it answers)."""
        for key in self.watched_keys:
            latest = self._store_call(self.store.latest, key)
            if latest is None:
                continue
            present, value, when = latest
            self.current[key] = value if present else None
            self.changed_at[key] = when
            self.previous[key] = self._store_call(self.store.previous, key)

    def _store_call(self, method, *args):
        """Call the store, logging instead of raising: a Subscriber callback that raises ends the subscription."""
        try:
            return method(*args)
        except Exception:
            logger.error("changes table: %s failed", method.__name__, exc_info=True)
            return None

    def _refresh_raw(self, datasets):
        """Rebuild `raw` from the whole database; returns the keys that appeared, went or changed."""
        raw = {key: entry[1] for key, entry in datasets.items()
               if key not in self.current and _is_persistent(entry)}
        changed = [key for key in sorted(set(raw) | set(self.raw))
                   if key not in raw or key not in self.raw or not _same(raw[key], self.raw[key])]
        self.raw = raw
        return changed

    def _notify(self, changed):
        for listener in self.listeners:
            listener(changed)


def changed_key(mod):
    """The top-level dataset key a (non-init) mod changes."""
    if mod["path"]:
        return mod["path"][0]
    return mod.get("key")


def _is_persistent(entry):
    """Whether a `datasets` entry, (persist, value) or None, is a persistent dataset."""
    return entry is not None and bool(entry[0])


def _same(a, b):
    # Strings and plain scalars are compared by value; anything else (arrays, lists)
    # by identity, so a numpy array never ends up in a truth test.
    plain = (str, bool, int, float)
    if isinstance(a, plain) and isinstance(b, plain) and type(a) is type(b):
        return a == b or (a != a and b != b)  # NaN equals NaN here
    return a is b
