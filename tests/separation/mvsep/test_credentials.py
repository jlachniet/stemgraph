import keyring.backend
import pytest

from separation.mvsep import credentials


def test_saving_reading_and_removing_the_key(memory_keyring):
    assert credentials.get_key() is None
    credentials.set_key("abc123def456ghi")
    assert credentials.get_key() == "abc123def456ghi"
    assert memory_keyring.passwords == {(credentials.SERVICE, credentials.USERNAME): "abc123def456ghi"}
    credentials.delete_key()
    assert credentials.get_key() is None
    credentials.delete_key()  # removing none is fine


def test_a_broken_password_store_is_reported(monkeypatch):
    class Broken(keyring.backend.KeyringBackend):
        priority = 1

        def get_password(self, service, username):
            raise RuntimeError("locked")

        def set_password(self, service, username, password):
            raise RuntimeError("locked")

        def delete_password(self, service, username):
            raise RuntimeError("locked")

    keyring.set_keyring(Broken())
    for call in (credentials.get_key, lambda: credentials.set_key("x"), credentials.delete_key):
        with pytest.raises(credentials.KeyStoreError):
            call()


def test_only_the_end_of_a_long_key_is_shown():
    assert credentials.hint("0123456789abcdef") == "cdef"
    assert credentials.hint("short") == ""
