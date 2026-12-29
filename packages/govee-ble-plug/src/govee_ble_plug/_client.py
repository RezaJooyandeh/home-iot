"""Reusable connection and notification handling for Govee plugs."""

import asyncio
import logging
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from math import isfinite

from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError
from bleak_retry_connector import establish_connection

_LOGGER = logging.getLogger(__name__)
_TRANSPORT_ERRORS = (BleakError, OSError, EOFError)

type ReplyDecoder[T] = Callable[[bytearray], T | None]


class GoveePlugError(Exception):
    """Base error for Bluetooth and protocol failures."""


class PlugConnectionError(GoveePlugError):
    """Connection, GATT transport, or disconnect failed."""


class PlugTimeoutError(GoveePlugError):
    """A lock, connection, GATT operation, or reply timed out."""


class PairingError(GoveePlugError):
    """The device supplied an unusable pairing key."""


class AuthenticationError(GoveePlugError):
    """The key is unusable or the device reported authentication rejection."""


class ProtocolError(GoveePlugError):
    """The matching notification was invalid or unexpected."""


class GattSession:
    def __init__(self, client: BleakClient, io_timeout: float, write_uuid: str) -> None:
        self._client = client
        self._io_timeout = io_timeout
        self._write_uuid = write_uuid
        self._receive: Callable[[bytearray], None] | None = None

    def notify(self, _: BleakGATTCharacteristic, data: bytearray) -> None:
        if self._receive is not None:
            self._receive(data)

    async def exchange[T](
        self,
        request: bytes,
        decode: ReplyDecoder[T],
        *,
        response: bool,
        reply_timeout: float,
        operation: str,
        ready: Callable[[], None] | None = None,
    ) -> T:
        """Exchange one request; the decoder returns None to keep waiting."""
        future: asyncio.Future[T] = asyncio.get_running_loop().create_future()

        def receive(data: bytearray) -> None:
            if future.done():
                return
            try:
                reply = decode(data)
            except GoveePlugError as exc:
                future.set_exception(exc)
            else:
                if reply is not None:
                    future.set_result(reply)

        self._receive = receive
        try:
            try:
                async with asyncio.timeout(self._io_timeout):
                    await self._client.write_gatt_char(
                        self._write_uuid, request, response=response
                    )
            except TimeoutError:
                raise PlugTimeoutError(f"Timed out writing {operation}") from None
            if ready is not None and not future.done():
                ready()
            try:
                async with asyncio.timeout(reply_timeout):
                    return await future
            except TimeoutError:
                raise PlugTimeoutError(f"Timed out waiting for {operation}") from None
        finally:
            self._receive = None
            if future.done() and not future.cancelled():
                # A write can fail after a synchronous notification has arrived.
                future.exception()
            else:
                future.cancel()


class GattConnection:
    """Own the lock, retry connection setup, and clean up each session."""

    def __init__(
        self,
        device: BLEDevice,
        *,
        name: str,
        notify_uuid: str,
        write_uuid: str,
        io_timeout: float,
        connect_timeout: float,
        lock_timeout: float,
    ) -> None:
        if any(
            not isfinite(value) or value <= 0
            for value in (io_timeout, connect_timeout, lock_timeout)
        ):
            raise ValueError("Timeouts must be positive and finite")
        self._device = device
        self._name = name
        self._notify_uuid = notify_uuid
        self._write_uuid = write_uuid
        self._io_timeout = io_timeout
        self._connect_timeout = connect_timeout
        self._lock_timeout = lock_timeout
        self._lock = asyncio.Lock()

    @asynccontextmanager
    async def connect(self) -> AsyncGenerator[GattSession]:
        try:
            async with asyncio.timeout(self._lock_timeout):
                await self._lock.acquire()
        except TimeoutError:
            raise PlugTimeoutError("Timed out waiting for the plug lock") from None

        client = None
        failed = True
        try:
            try:
                async with asyncio.timeout(self._connect_timeout):
                    client = await establish_connection(
                        BleakClient, self._device, self._name, max_attempts=2
                    )
            except TimeoutError:
                raise PlugTimeoutError("Timed out connecting to the plug") from None
            session = GattSession(client, self._io_timeout, self._write_uuid)
            try:
                async with asyncio.timeout(self._io_timeout):
                    await client.start_notify(self._notify_uuid, session.notify)
            except TimeoutError:
                raise PlugTimeoutError(
                    "Timed out subscribing to notifications"
                ) from None
            yield session
            failed = False
        except _TRANSPORT_ERRORS:
            raise PlugConnectionError(
                "Bluetooth connection or GATT operation failed"
            ) from None
        except asyncio.CancelledError:
            # The WinRT backend reports an OS-cancelled GATT operation this way.
            task = asyncio.current_task()
            if task is None or task.cancelling():
                raise
            raise PlugConnectionError(
                "The Bluetooth backend cancelled a connection or GATT operation"
            ) from None
        finally:
            try:
                if client is not None:
                    await self._disconnect(client, failed=failed)
            finally:
                self._lock.release()

    async def _disconnect(self, client: BleakClient, *, failed: bool) -> None:
        async def disconnect() -> None:
            async with asyncio.timeout(self._io_timeout):
                await client.disconnect()  # Bleak releases notifications on disconnect.

        # Finish bounded cleanup even if cancellation arrives during disconnect.
        cleanup = asyncio.create_task(disconnect())
        cancelled = False
        while not cleanup.done():
            try:
                await asyncio.shield(cleanup)
            except asyncio.CancelledError:
                cancelled = True
            except (TimeoutError, *_TRANSPORT_ERRORS):
                break
        try:
            cleanup.result()
        except TimeoutError:
            if not (failed or cancelled):
                raise PlugTimeoutError(
                    "Timed out disconnecting from the plug"
                ) from None
            _LOGGER.warning("Timed out disconnecting from %s", self._name)
        except _TRANSPORT_ERRORS:
            if not (failed or cancelled):
                raise PlugConnectionError("Bluetooth disconnect failed") from None
            _LOGGER.warning("Bluetooth disconnect failed for %s", self._name)
        if cancelled:
            raise asyncio.CancelledError
