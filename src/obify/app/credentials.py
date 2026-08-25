"""Secret storage for creator-owned provider and private-release credentials."""

from __future__ import annotations

from dataclasses import dataclass


class CredentialStoreError(RuntimeError):
    """Raised when the operating-system credential vault is unavailable."""


@dataclass(frozen=True)
class CredentialStore:
    """Small keyring adapter that never logs or serializes secret values."""

    service_name: str = "obify.runtime"

    def get(self, name: str) -> str | None:
        keyring, keyring_error, _delete_error = self._keyring()
        try:
            return keyring.get_password(self.service_name, name)
        except keyring_error as exc:
            raise CredentialStoreError("The operating-system credential vault could not read Obify.") from exc

    def set(self, name: str, value: str) -> None:
        if not value or not value.strip():
            raise CredentialStoreError("Credentials must be non-empty.")
        keyring, keyring_error, _delete_error = self._keyring()
        try:
            keyring.set_password(self.service_name, name, value.strip())
        except keyring_error as exc:
            raise CredentialStoreError("The operating-system credential vault could not save Obify.") from exc

    def delete(self, name: str) -> bool:
        keyring, keyring_error, delete_error = self._keyring()
        try:
            keyring.delete_password(self.service_name, name)
            return True
        except delete_error:
            return False
        except keyring_error as exc:
            raise CredentialStoreError("The operating-system credential vault could not remove Obify.") from exc

    @staticmethod
    def _keyring():
        try:
            import keyring
            from keyring.errors import KeyringError, PasswordDeleteError
        except ImportError as exc:
            raise CredentialStoreError("Secure credential storage is unavailable in this Obify runtime.") from exc
        return keyring, KeyringError, PasswordDeleteError


def provider_credential_name(provider: str) -> str:
    """Return a stable vault account name for an allowed provider."""

    normalized = provider.strip().casefold()
    if normalized not in {"fal", "elevenlabs", "openai", "anthropic", "tavily"}:
        raise CredentialStoreError(f"Unsupported Obify provider: {provider}")
    return f"provider.{normalized}"
