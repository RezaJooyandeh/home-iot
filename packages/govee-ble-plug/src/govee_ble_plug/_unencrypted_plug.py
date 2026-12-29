"""Unencrypted Govee plug protocol shared by models: framing, pairing, auth.

A model subclasses UnencryptedPlug and supplies its command frames and their
acknowledgement decoders.
"""

import asyncio
import logging
import operator
from collections.abc import Callable
from functools import reduce
from math import isfinite

from bleak.backends.device import BLEDevice

from ._client import (
    AuthenticationError,
    GattConnection,
    GattSession,
    PairingError,
    PlugTimeoutError,
    ProtocolError,
    ReplyDecoder,
)

NOTIFY_UUID = "00010203-0405-0607-0809-0a0b0c0d2b10"
WRITE_UUID = "00010203-0405-0607-0809-0a0b0c0d2b11"
PAIR = b"\xaa\xb1"
FIRMWARE = b"\xaa\x06"
HARDWARE = b"\xaa\x07\x03"
MAC = b"\xaa\x14"
AUTH = b"\x33\xb2"
CONTROL = b"\x33\x01"
FRAME_SIZE = 20
KEY_SIZE = 16
_ZERO_KEY = bytes(KEY_SIZE)
_NOT_READY = b""
_PAIR_RETRY_INTERVAL = 1.0
_LOGGER = logging.getLogger(__name__)


def checksum(data: bytes | bytearray) -> int:
    return reduce(operator.xor, data, 0)


def frame(prefix: bytes, payload: bytes = b"") -> bytes:
    body = (prefix + payload).ljust(FRAME_SIZE - 1, b"\0")
    return body + bytes([checksum(body)])


class AuthFrame(bytes):
    """Keep the write buffer private in backend diagnostics that format it."""

    def __repr__(self) -> str:
        return "<redacted authentication frame>"

    __str__ = __repr__


def reply(prefix: bytes, decode: ReplyDecoder[bytes]) -> ReplyDecoder[bytes]:
    """Ignore other reply types; validate length and checksum before decoding."""

    def decode_reply(data: bytearray) -> bytes | None:
        if len(data) >= 2 and data[:2] != prefix[:2]:
            return None
        if len(data) != FRAME_SIZE or checksum(data) != 0:
            raise ProtocolError("Invalid notification length or checksum")
        return decode(data)

    return decode_reply


def _pair_reply(data: bytearray) -> bytes | None:
    status = data[2]
    key = bytes(data[3:-1])
    if status == 0:
        return _NOT_READY  # Button not pressed yet; the caller asks again.
    if status != 1:
        raise ProtocolError("Unexpected pairing response subtype")
    if key == _ZERO_KEY:
        raise PairingError("The device returned an empty pairing key")
    return key


def _auth_reply(data: bytearray) -> bytes:
    status = data[2]
    if any(data[3:-1]) or status not in (0, 1):
        raise ProtocolError("Unrecognized authentication acknowledgement")
    if status == 1:
        raise AuthenticationError("The device rejected authentication")
    return b""


def _version_reply(prefix: bytes) -> ReplyDecoder[bytes]:
    """Decode an ASCII version such as "1.00.12" followed by zero padding."""

    def decode(data: bytearray) -> bytes:
        if data[2 : len(prefix)] != prefix[2:]:
            raise ProtocolError("Unrecognized version reply")
        version, _, padding = bytes(data[len(prefix) : -1]).partition(b"\0")
        if not version or any(padding) or not all(0x20 < b < 0x7F for b in version):
            raise ProtocolError("Unrecognized version reply")
        return version

    return decode


def _mac_reply(data: bytearray) -> bytes:
    mac = bytes(data[2:8])
    if not any(mac) or any(data[8:-1]):
        raise ProtocolError("Unrecognized MAC address reply")
    return mac


class UnencryptedPlug:
    """Pairing, authentication, and authenticated commands for one plug."""

    def __init__(
        self,
        device: BLEDevice,
        *,
        name: str,
        io_timeout: float,
        connect_timeout: float,
        pairing_timeout: float,
    ) -> None:
        if not isfinite(pairing_timeout) or pairing_timeout <= 0:
            raise ValueError("Timeouts must be positive and finite")
        self._name = name
        self._io_timeout = io_timeout
        self._pairing_timeout = pairing_timeout
        self._connection = GattConnection(
            device,
            name=name,
            notify_uuid=NOTIFY_UUID,
            write_uuid=WRITE_UUID,
            io_timeout=io_timeout,
            connect_timeout=connect_timeout,
            lock_timeout=connect_timeout
            + max(pairing_timeout + 3 * io_timeout, 6 * io_timeout),
        )

    async def pair(self, *, ready: Callable[[], None] | None = None) -> bytes:
        """Return an opaque key; call ready() so the user presses the plug's button.

        The plug answers "not ready" until its button is pressed and only sends
        a key in reply to a later request, so the request repeats until then.
        """
        async with self._connection.connect() as session:
            prompted = False

            def prompt() -> None:
                nonlocal prompted
                prompted = True
                if ready is not None:
                    ready()

            try:
                async with asyncio.timeout(self._pairing_timeout):
                    while True:
                        key = await session.exchange(
                            frame(PAIR),
                            reply(PAIR, _pair_reply),
                            response=False,
                            reply_timeout=self._pairing_timeout,
                            operation="pairing",
                            ready=None if prompted else prompt,
                        )
                        if key != _NOT_READY:
                            return key
                        if not prompted:
                            prompt()
                        _LOGGER.debug(
                            "%s pairing not ready; repeating request", self._name
                        )
                        await asyncio.sleep(_PAIR_RETRY_INTERVAL)
            except TimeoutError:
                raise PlugTimeoutError("Timed out waiting for pairing") from None

    async def authenticate(self, key: bytes) -> None:
        """Validate the supplied key in a short-lived connection."""
        request = self._auth_request(key)
        async with self._connection.connect() as session:
            await self._authenticate(session, request)

    async def firmware_version(self) -> str:
        """Return the firmware version, such as "1.00.12"; no key is needed."""
        version = await self._query(
            FIRMWARE, _version_reply(FIRMWARE), "firmware version"
        )
        return version.decode("ascii")

    async def hardware_version(self) -> str:
        """Return the hardware version, such as "1.02.00"; no key is needed."""
        version = await self._query(
            HARDWARE, _version_reply(HARDWARE), "hardware version"
        )
        return version.decode("ascii")

    async def mac_address(self) -> str:
        """Return the MAC address the plug reports; no key is needed."""
        mac = await self._query(MAC, _mac_reply, "MAC address")
        return mac.hex(":").upper()

    async def _query(
        self, request: bytes, decode: ReplyDecoder[bytes], operation: str
    ) -> bytes:
        async with self._connection.connect() as session:
            return await session.exchange(
                frame(request),
                reply(request, decode),
                response=False,
                reply_timeout=self._io_timeout,
                operation=operation,
            )

    async def _command(
        self,
        command: bytes,
        acknowledge: ReplyDecoder[bytes],
        key: bytes,
        *,
        operation: str,
    ) -> None:
        """Authenticate, send one CONTROL frame, and wait for its acknowledgement."""
        request = self._auth_request(key)
        async with self._connection.connect() as session:
            await self._authenticate(session, request)
            await session.exchange(
                command,
                reply(CONTROL, acknowledge),
                response=False,
                reply_timeout=self._io_timeout,
                operation=operation,
            )

    @staticmethod
    def _auth_request(key: bytes) -> AuthFrame:
        if not isinstance(key, bytes) or len(key) != KEY_SIZE or key == _ZERO_KEY:
            raise AuthenticationError("Expected a nonzero 16-byte pairing key")
        return AuthFrame(frame(AUTH, key))

    async def _authenticate(self, session: GattSession, request: AuthFrame) -> None:
        await session.exchange(
            request,
            reply(AUTH, _auth_reply),
            response=False,
            reply_timeout=self._io_timeout,
            operation="authentication",
        )
