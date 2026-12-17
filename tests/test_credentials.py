"""credentials.py against a fake keyring: never the real one."""

import types
import unittest

from tests import APP  # noqa: F401
from mpc import credentials
from mpc.credentials import Credentials, keyring_available, keyring_description


class PasswordDeleteError(Exception):
    pass


class SecretService:
    """Stands in for a real backend (its class name must not look like 'fail' or 'plaintext')."""


class FakeKeyring(types.SimpleNamespace):
    def __init__(self, backend=None):
        super().__init__(store={}, errors=types.SimpleNamespace(PasswordDeleteError=PasswordDeleteError),
                         _backend=backend or SecretService())

    def get_keyring(self):
        return self._backend

    def get_password(self, service, user):
        return self.store.get((service, user))

    def set_password(self, service, user, pw):
        self.store[(service, user)] = pw

    def delete_password(self, service, user):
        if (service, user) not in self.store:
            raise PasswordDeleteError
        del self.store[(service, user)]


class CredentialTests(unittest.TestCase):
    def use(self, kr):
        saved = credentials.keyring
        credentials.keyring = kr
        self.addCleanup(setattr, credentials, "keyring", saved)

    def test_saved_under_app_and_service(self):
        kr = FakeKeyring()
        self.use(kr)
        c = Credentials("mp-demo")
        self.assertTrue(c.set_password("qrz", "N1JFU", "secret"))
        self.assertEqual(kr.store, {("mp-demo/qrz", "N1JFU"): "secret"})
        self.assertEqual(Credentials("mp-demo").get_password("qrz", "N1JFU"), "secret")   # a new run
        self.assertIsNone(Credentials("mp-other").get_password("qrz", "N1JFU"))

    def test_empty_password_removes_the_entry(self):
        kr = FakeKeyring()
        self.use(kr)
        c = Credentials("mp-demo")
        c.set_password("qrz", "N1JFU", "secret")
        self.assertTrue(c.set_password("qrz", "N1JFU", ""))
        self.assertEqual(kr.store, {})
        self.assertTrue(c.set_password("qrz", "N1JFU", ""))       # nothing to delete: still fine

    def test_session_copy_and_forget(self):
        kr = FakeKeyring()
        self.use(kr)
        c = Credentials("mp-demo")
        c.set_password("on4kst", "N1JFU", "old")
        kr.store[("mp-demo/on4kst", "N1JFU")] = "new"            # changed behind our back
        self.assertEqual(c.get_password("on4kst", "N1JFU"), "old")  # the keyring is asked once
        c.forget_session("on4kst", "N1JFU")
        self.assertEqual(c.get_password("on4kst", "N1JFU"), "new")

    def test_without_a_keyring_passwords_last_the_session(self):
        self.use(None)
        c = Credentials("mp-demo")
        self.assertFalse(keyring_available())
        self.assertIn("install python3-keyring", keyring_description())
        self.assertFalse(c.set_password("qrz", "N1JFU", "secret"))
        self.assertEqual(c.get_password("qrz", "N1JFU"), "secret")
        self.assertIsNone(Credentials("mp-demo").get_password("qrz", "N1JFU"))   # gone next run

    def test_fail_and_plaintext_backends_are_not_used(self):
        for name in ("fail.Keyring", "PlaintextKeyring"):
            backend = type(name.split(".")[-1], (), {})()
            backend.__class__.__module__ = "keyring.backends." + name.split(".")[0].lower()
            kr = FakeKeyring(backend)
            self.use(kr)
            self.assertFalse(keyring_available(), name)
            self.assertFalse(Credentials("mp-demo").set_password("qrz", "N1JFU", "x"))
            self.assertEqual(kr.store, {})
        self.assertIn("No system keyring", keyring_description())

    def test_no_user_no_password(self):
        self.use(FakeKeyring())
        c = Credentials("mp-demo")
        self.assertIsNone(c.get_password("qrz", ""))
        self.assertFalse(c.set_password("qrz", "", "x"))

    def test_app_name_required(self):
        with self.assertRaises(ValueError):
            Credentials("")


if __name__ == "__main__":
    unittest.main()
