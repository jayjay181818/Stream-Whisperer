"""Keep the Twitch token and proxy password in the operating system's credential store.

Windows Credential Manager, macOS Keychain, or the Linux Secret Service / KWallet, through
the `keyring` package. Errors raised here never contain a secret: backend exceptions can
include the value they failed to store, so only their type name is passed on.
"""

SERVICE = "StreamWhisperer"

# Third-party backends (keyrings.alt, for example) can be plain-text files.
_SYSTEM_BACKENDS = {
    "keyring.backends.Windows", "keyring.backends.macOS", "keyring.backends.SecretService",
    "keyring.backends.libsecret", "keyring.backends.kwallet",
}

_test_backend = None


class SecretStoreError(Exception):
    """The credential store refused or garbled a request. The message is safe to show."""


class SecretStoreUnavailable(SecretStoreError):
    """There is no usable credential store on this computer."""


def use_test_backend(backend):
    """Make every SecretStore created from now on use this object instead of the real store."""
    global _test_backend
    _test_backend = backend


def _system_backend():
    problem = "no system credential store was found"
    try:
        import keyring
        chosen = keyring.get_keyring()
        for backend in getattr(chosen, "backends", None) or [chosen]:  # "chainer" wraps several
            if type(backend).__module__ in _SYSTEM_BACKENDS:
                return backend
    except ImportError:
        problem = "the 'keyring' package is not installed (run: pip install -r requirements-gui.txt)"
    except Exception as exc:
        problem = f"the credential store could not be opened ({type(exc).__name__})"
    raise SecretStoreUnavailable(problem)


class SecretStore:
    def __init__(self):
        self._backend = _test_backend

    def _call(self, action, method, name, *args):
        if self._backend is None:
            self._backend = _system_backend()
        try:
            # One service per secret: Windows rewrites entries that share a service name.
            return getattr(self._backend, method)(f"{SERVICE}/{name}", name, *args)
        except Exception as exc:
            problem = f"could not {action} the credential store ({type(exc).__name__})"
        # Raised outside the handler so the original exception isn't attached as context.
        raise SecretStoreError(problem)

    def get(self, name):
        """The stored secret, or None if there isn't one."""
        return self._call("read from", "get_password", name)

    def set(self, name, value):
        """Store a secret and read it back. Raises unless the store returns the same value."""
        self._call("write to", "set_password", name, value)
        problem = None
        try:
            if self.get(name) != value:
                problem = "the credential store did not return the value that was saved"
        except SecretStoreError as exc:
            problem = str(exc)
        if problem is None:
            return
        try:
            self.delete(name)  # Don't let a damaged value be loaded next time.
        except SecretStoreError:
            pass
        raise SecretStoreError(problem)

    def delete(self, name):
        """Remove a secret. It is not an error if there is none."""
        if self.get(name) is not None:
            self._call("delete from", "delete_password", name)
