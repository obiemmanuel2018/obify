from __future__ import annotations

from typing import Protocol


class OwnerCredentialStoreError(RuntimeError):
    """Raised when the operating-system credential store is unavailable."""


class OwnerCredentialStore(Protocol):
    def get(self, username: str) -> str | None: ...

    def set(self, username: str, credential_json: str) -> None: ...

    def delete(self, username: str) -> bool: ...


class KeyringOwnerCredentialStore:
    """Store OAuth credentials in the operating-system credential vault."""

    def __init__(self, *, service_name: str = "obify.youtube.owner") -> None:
        self.service_name = service_name

    def get(self, username: str) -> str | None:
        keyring, keyring_error, _delete_error = self._keyring()
        try:
            return keyring.get_password(self.service_name, username)
        except keyring_error as exc:
            raise OwnerCredentialStoreError(
                "Windows Credential Manager could not read the YouTube connection."
            ) from exc

    def set(self, username: str, credential_json: str) -> None:
        keyring, keyring_error, _delete_error = self._keyring()
        try:
            keyring.set_password(self.service_name, username, credential_json)
        except keyring_error as exc:
            raise OwnerCredentialStoreError(
                "Windows Credential Manager could not save the YouTube connection."
            ) from exc

    def delete(self, username: str) -> bool:
        keyring, keyring_error, delete_error = self._keyring()
        try:
            keyring.delete_password(self.service_name, username)
            return True
        except delete_error:
            return False
        except keyring_error as exc:
            raise OwnerCredentialStoreError(
                "Windows Credential Manager could not remove the YouTube connection."
            ) from exc

    @staticmethod
    def _keyring():
        try:
            import keyring
            from keyring.errors import KeyringError, PasswordDeleteError
        except ImportError as exc:
            raise OwnerCredentialStoreError(
                "Secure credential storage is unavailable. Install Obify with the youtube extra."
            ) from exc
        return keyring, KeyringError, PasswordDeleteError
