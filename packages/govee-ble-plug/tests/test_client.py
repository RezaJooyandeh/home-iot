import asyncio
import logging
from collections.abc import Callable
from typing import cast
from unittest.mock import AsyncMock, Mock

import pytest
from bleak import BleakClient
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from govee_ble_plug import (
    H5082,
    AuthenticationError,
    H5082Outlet,
    PairingError,
    PlugConnectionError,
    PlugTimeoutError,
    ProtocolError,
)
from govee_ble_plug._client import GattConnection
from govee_ble_plug._unencrypted_plug import (
    AUTH,
    CONTROL,
    FIRMWARE,
    HARDWARE,
    MAC,
    NOTIFY_UUID,
    PAIR,
    WRITE_UUID,
    frame,
)

pytestmark = pytest.mark.asyncio
_KEY = bytes(range(0xF0, 0x100))  # Synthetic fixture, not a device credential.
_PAIR_OK = frame(PAIR, b"\x01" + _KEY)
_AUTH_OK = frame(AUTH)
_BACKEND_LOG = logging.getLogger("tests.fake_backend")

type Notify = Callable[[BleakGATTCharacteristic, bytearray], None]


class FakeClient:
    def __init__(
        self,
        *,
        notify_uuid: str = NOTIFY_UUID,
        write_uuid: str = WRITE_UUID,
        write_with_response: bool = False,
    ) -> None:
        self.notify_uuid = notify_uuid
        self.write_uuid = write_uuid
        self.write_with_response = write_with_response
        self.write = AsyncMock(side_effect=self.auto_ack)
        self.subscribe = AsyncMock()
        self.disconnect = AsyncMock()
        self.notify: Notify | None = None
        self.sender = Mock(spec=BleakGATTCharacteristic)
        self.written = asyncio.Event()

    async def start_notify(self, uuid: str, notify: Notify) -> None:
        assert uuid == self.notify_uuid
        self.notify = notify
        await self.subscribe()

    async def write_gatt_char(self, uuid: str, data: bytes, *, response: bool) -> None:
        assert uuid == self.write_uuid
        assert response is self.write_with_response
        _BACKEND_LOG.debug("write %s / %r", data, data)
        self.written.set()
        await self.write(data)

    def emit(self, data: bytes) -> None:
        assert self.notify is not None
        self.notify(self.sender, bytearray(data))

    async def auto_ack(self, data: bytes) -> None:
        if data.startswith(AUTH):
            self.emit(_AUTH_OK)
        elif data.startswith(CONTROL):
            self.emit(frame(CONTROL))


@pytest.fixture
def transport(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[FakeClient, AsyncMock, BLEDevice]:
    client = FakeClient()
    connect = AsyncMock(return_value=client)
    monkeypatch.setattr("govee_ble_plug._client.establish_connection", connect)
    return client, connect, BLEDevice("02:00:00:00:00:00", None, None)


def plug(device: BLEDevice, *, timeout: float = 0.025) -> H5082:
    return H5082(
        device, io_timeout=timeout, connect_timeout=timeout, pairing_timeout=timeout
    )


async def wait_forever() -> None:
    await asyncio.Event().wait()


async def test_transport_uses_model_supplied_characteristics_and_decoder(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    _, connect, device = transport
    notify_uuid = "00000000-0000-4000-8000-000000000001"
    write_uuid = "00000000-0000-4000-8000-000000000002"
    client = FakeClient(
        notify_uuid=notify_uuid, write_uuid=write_uuid, write_with_response=True
    )
    connect.return_value = client
    connection = GattConnection(
        device,
        name="Synthetic test transport",
        notify_uuid=notify_uuid,
        write_uuid=write_uuid,
        io_timeout=0.1,
        connect_timeout=0.1,
        lock_timeout=0.1,
    )

    def respond(_: bytes) -> None:
        client.emit(b"?")
        client.emit(b"=\x00")

    def decode(data: bytearray) -> int | None:
        return data[1] if data.startswith(b"=") else None

    client.write.side_effect = respond
    async with connection.connect() as session:
        assert (
            await session.exchange(
                b"!", decode, response=True, reply_timeout=0.1, operation="test"
            )
            == 0
        )
    client.disconnect.assert_awaited_once()


async def test_pair_repeats_request_until_button_pressed(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, connect, device = transport
    replies = iter([frame(PAIR), frame(PAIR), _PAIR_OK])

    async def reply(_: bytes) -> None:
        client.emit(_AUTH_OK)
        client.emit(next(replies))

    monkeypatch.setattr("govee_ble_plug._unencrypted_plug._PAIR_RETRY_INTERVAL", 0)
    client.write.side_effect = reply
    ready = Mock()
    assert await plug(device, timeout=1).pair(ready=ready) == _KEY
    ready.assert_called_once_with()
    assert client.write.await_args_list == [((frame(PAIR),),)] * 3
    connect.assert_awaited_once_with(BleakClient, device, "Govee H5082", max_attempts=2)
    client.disconnect.assert_awaited_once()


async def test_pairing_timeout_ignores_unrelated_frames(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport
    client.write.side_effect = lambda _: client.emit(_AUTH_OK)
    with pytest.raises(PlugTimeoutError, match="waiting for pairing"):
        await plug(device).pair()
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    ("reply", "error"),
    [
        (PAIR, ProtocolError),
        (_PAIR_OK[:-1] + bytes([_PAIR_OK[-1] ^ 1]), ProtocolError),
        (frame(PAIR, b"\x02"), ProtocolError),
        (frame(PAIR, b"\x01"), PairingError),
    ],
)
async def test_invalid_pair_reply(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    reply: bytes,
    error: type[Exception],
) -> None:
    client, _, device = transport
    client.write.side_effect = lambda _: client.emit(reply)
    with pytest.raises(error):
        await plug(device).pair()
    client.disconnect.assert_awaited_once()


async def test_cancel_pairing_and_ignore_late_key(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, connect, device = transport
    second = FakeClient()
    connect.side_effect = [client, second]
    ready = asyncio.Event()
    device_client = plug(device, timeout=0.1)
    task = asyncio.create_task(device_client.pair(ready=ready.set))
    await asyncio.wait_for(ready.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    client.disconnect.assert_awaited_once()

    def late_key(_: bytes) -> None:
        client.emit(_PAIR_OK)

    second.write.side_effect = late_key
    with pytest.raises(PlugTimeoutError, match="waiting for pairing"):
        await device_client.pair()
    second.disconnect.assert_awaited_once()


async def test_authentication_request_is_redacted_in_logs(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], caplog: pytest.LogCaptureFixture
) -> None:
    client, _, device = transport
    with caplog.at_level(logging.DEBUG):
        await plug(device).authenticate(_KEY)
    args = client.write.await_args
    assert args is not None
    data = args.args[0]
    body = b"\x33\xb2" + _KEY + b"\0"
    assert data == body + b"\x81"
    assert "redacted" in caplog.text
    assert repr(_KEY)[2:-1] not in caplog.text
    assert _KEY.hex() not in caplog.text
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    ("response", "exception"),
    [
        (frame(AUTH, b"\x01"), AuthenticationError),
        (frame(AUTH, b"\x02"), ProtocolError),
        (frame(AUTH, b"\x00\x01"), ProtocolError),
        (b"", ProtocolError),
        (None, PlugTimeoutError),
    ],
)
async def test_failed_authentication_never_writes_command(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    response: bytes | None,
    exception: type[Exception],
) -> None:
    client, _, device = transport
    if response is None:
        client.write.side_effect = None
    else:
        client.write.side_effect = lambda _: client.emit(response)
    with pytest.raises(exception):
        await plug(device).set_outlet(H5082Outlet.LEFT, True, _KEY)
    assert client.write.await_count == 1
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("key", [b"", bytes(16), bytes(17), "not bytes"])
async def test_bad_keys_fail_before_connecting(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], key: object
) -> None:
    _, connect, device = transport
    with pytest.raises(AuthenticationError, match="16-byte"):
        await plug(device).authenticate(cast("bytes", key))
    connect.assert_not_awaited()


async def test_bad_command_arguments_fail_before_connecting(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    _, connect, device = transport
    with pytest.raises(ValueError, match="outlet"):
        await plug(device).set_outlet(cast("H5082Outlet", "middle"), True, _KEY)
    with pytest.raises(TypeError, match="bool"):
        await plug(device).set_outlet(H5082Outlet.LEFT, cast("bool", 1), _KEY)
    connect.assert_not_awaited()


@pytest.mark.parametrize(
    "limits",
    [
        {"io_timeout": 0.0},
        {"connect_timeout": -1.0},
        {"pairing_timeout": float("inf")},
        {"pairing_timeout": float("nan")},
    ],
)
async def test_invalid_timeout(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], limits: dict[str, float]
) -> None:
    _, _, device = transport
    with pytest.raises(ValueError, match="positive and finite"):
        H5082(device, **limits)


@pytest.mark.parametrize(
    ("outlet", "state", "opcode"),
    [
        (H5082Outlet.LEFT, True, 0x22),
        (H5082Outlet.LEFT, False, 0x20),
        (H5082Outlet.RIGHT, True, 0x11),
        (H5082Outlet.RIGHT, False, 0x10),
    ],
)
async def test_each_command_waits_for_its_ack(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    outlet: H5082Outlet,
    state: bool,
    opcode: int,
) -> None:
    client, _, device = transport
    command_written = asyncio.Event()

    async def receive(data: bytes) -> None:
        if data.startswith(AUTH):
            client.emit(_AUTH_OK)
        else:
            assert data == frame(CONTROL, bytes([opcode]))
            command_written.set()

    client.write.side_effect = receive
    task = asyncio.create_task(
        plug(device, timeout=0.1).set_outlet(outlet, state, _KEY)
    )
    await asyncio.wait_for(command_written.wait(), 1)
    assert not task.done()
    client.emit(_AUTH_OK)  # Cannot satisfy the command waiter.
    client.emit(frame(CONTROL))
    client.emit(frame(CONTROL, b"\x01"))  # Ignored once the waiter is done.
    await task
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    "reply", [CONTROL, frame(CONTROL, b"\x01"), frame(CONTROL, b"\x00\x01")]
)
async def test_command_requires_success_acknowledgement(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], reply: bytes
) -> None:
    client, _, device = transport
    client.write.side_effect = lambda data: client.emit(
        _AUTH_OK if data.startswith(AUTH) else reply
    )
    with pytest.raises(ProtocolError):
        await plug(device).set_outlet(H5082Outlet.LEFT, True, _KEY)
    client.disconnect.assert_awaited_once()


async def test_dropped_and_late_command_ack_cannot_complete_next_command(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    first, connect, device = transport
    second = FakeClient()
    connect.side_effect = [first, second]
    device_client = plug(device)

    async def drop(data: bytes) -> None:
        if data.startswith(AUTH):
            first.emit(_AUTH_OK)

    async def old_ack(data: bytes) -> None:
        if data.startswith(AUTH):
            second.emit(_AUTH_OK)
        else:
            first.emit(frame(CONTROL))

    first.write.side_effect = drop
    second.write.side_effect = old_ack
    for client in (first, second):
        with pytest.raises(PlugTimeoutError, match="waiting for outlet command"):
            await device_client.set_outlet(H5082Outlet.LEFT, True, _KEY)
        assert client.write.await_count == 2
        client.disconnect.assert_awaited_once()
    assert connect.await_count == 2


async def test_commands_are_serialized_through_disconnect(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    first, connect, device = transport
    second = FakeClient()
    connect.side_effect = [first, second]
    cleanup_started, allow_disconnect = asyncio.Event(), asyncio.Event()

    async def pause_disconnect() -> None:
        cleanup_started.set()
        await allow_disconnect.wait()

    first.disconnect.side_effect = pause_disconnect
    client = plug(device, timeout=0.1)
    async with asyncio.TaskGroup() as group:
        group.create_task(client.set_outlet(H5082Outlet.LEFT, True, _KEY))
        await asyncio.wait_for(cleanup_started.wait(), 1)
        group.create_task(client.set_outlet(H5082Outlet.RIGHT, False, _KEY))
        await asyncio.sleep(0)
        assert connect.await_count == 1
        allow_disconnect.set()
    second.disconnect.assert_awaited_once()


async def test_cancel_during_cleanup_holds_lock_until_disconnect_finishes(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, connect, device = transport
    cleanup_started, allow_disconnect = asyncio.Event(), asyncio.Event()
    second = FakeClient()
    connect.side_effect = [client, second]

    async def pause_disconnect() -> None:
        cleanup_started.set()
        await allow_disconnect.wait()

    client.disconnect.side_effect = pause_disconnect
    device_client = plug(device, timeout=0.1)
    task = asyncio.create_task(device_client.authenticate(_KEY))
    await asyncio.wait_for(cleanup_started.wait(), 1)
    task.cancel()
    await asyncio.sleep(0)
    task.cancel()
    next_task = asyncio.create_task(device_client.authenticate(_KEY))
    await asyncio.sleep(0)
    assert not task.done()
    assert connect.await_count == 1
    allow_disconnect.set()
    with pytest.raises(asyncio.CancelledError):
        await task
    await next_task
    second.disconnect.assert_awaited_once()


async def test_lock_acquisition_has_a_deadline(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    _, connect, device = transport
    device_client = plug(device, timeout=0.002)
    lock = device_client._connection._lock
    async with lock:
        with pytest.raises(PlugTimeoutError, match="plug lock"):
            await device_client.authenticate(_KEY)
    connect.assert_not_awaited()


@pytest.mark.parametrize("stage", ["connect", "write"])
async def test_backend_cancellation_is_a_connection_error(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], stage: str
) -> None:
    client, connect, device = transport
    target = connect if stage == "connect" else client.write
    target.side_effect = asyncio.CancelledError
    with pytest.raises(PlugConnectionError, match="backend cancelled"):
        await plug(device).authenticate(_KEY)


@pytest.mark.parametrize("stage", ["connect", "subscribe", "write", "disconnect"])
@pytest.mark.parametrize("stalls", [False, True])
async def test_transport_failures_and_timeouts(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    stage: str,
    stalls: bool,
) -> None:
    client, connect, device = transport
    target = {
        "connect": connect,
        "subscribe": client.subscribe,
        "write": client.write,
        "disconnect": client.disconnect,
    }[stage]

    async def slow(*_: object, **__: object) -> None:
        await wait_forever()

    target.side_effect = slow if stalls else BleakError("unsanitized payload")
    expected = PlugTimeoutError if stalls else PlugConnectionError
    with pytest.raises(expected) as exc:
        await plug(device).authenticate(_KEY)
    assert "unsanitized" not in str(exc.value)
    assert exc.value.__suppress_context__
    if stage == "connect":
        client.disconnect.assert_not_awaited()
    else:
        client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("stalls", [False, True])
async def test_disconnect_failure_preserves_primary_error(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
    caplog: pytest.LogCaptureFixture,
    stalls: bool,
) -> None:
    client, _, device = transport
    client.disconnect.side_effect = wait_forever if stalls else BleakError(_KEY.hex())

    async def malformed_then_fail(data: bytes) -> None:
        assert data.startswith(AUTH)
        client.emit(AUTH)
        raise BleakError(_KEY.hex())

    client.write.side_effect = malformed_then_fail
    with pytest.raises(PlugConnectionError, match="GATT operation"):
        await plug(device).authenticate(_KEY)
    assert "disconnect" in caplog.text
    assert _KEY.hex() not in caplog.text
    client.disconnect.assert_awaited_once()


async def test_firmware_version_needs_no_key(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport

    async def reply(data: bytes) -> None:
        assert data == frame(FIRMWARE)
        client.emit(frame(FIRMWARE, b"1.00.12"))

    client.write.side_effect = reply
    assert await plug(device).firmware_version() == "1.00.12"
    client.write.assert_awaited_once()
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize(
    "payload", [b"", b"1.00\x0112", b"1.00.12\x00\x01", "1.00.é".encode()]
)
async def test_firmware_version_rejects_malformed_reply(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], payload: bytes
) -> None:
    client, _, device = transport

    async def reply(_: bytes) -> None:
        client.emit(frame(FIRMWARE, payload))

    client.write.side_effect = reply
    with pytest.raises(ProtocolError, match="version reply"):
        await plug(device).firmware_version()
    client.disconnect.assert_awaited_once()


async def test_firmware_version_times_out_without_reply(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport
    with pytest.raises(PlugTimeoutError, match="firmware version"):
        await plug(device).firmware_version()
    client.disconnect.assert_awaited_once()


async def test_mac_address_needs_no_key(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport

    async def reply(data: bytes) -> None:
        assert data == frame(MAC)
        client.emit(frame(MAC, bytes.fromhex("02000000ab01")))

    client.write.side_effect = reply
    assert await plug(device).mac_address() == "02:00:00:00:AB:01"
    client.write.assert_awaited_once()
    client.disconnect.assert_awaited_once()


@pytest.mark.parametrize("payload", [b"", bytes.fromhex("02000000ab01") + b"\x01"])
async def test_mac_address_rejects_malformed_reply(
    transport: tuple[FakeClient, AsyncMock, BLEDevice], payload: bytes
) -> None:
    client, _, device = transport

    async def reply(_: bytes) -> None:
        client.emit(frame(MAC, payload))

    client.write.side_effect = reply
    with pytest.raises(ProtocolError, match="MAC"):
        await plug(device).mac_address()
    client.disconnect.assert_awaited_once()


async def test_hardware_version_needs_no_key(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport

    async def reply(data: bytes) -> None:
        assert data == frame(HARDWARE)
        client.emit(frame(HARDWARE, b"1.02.00"))

    client.write.side_effect = reply
    assert await plug(device).hardware_version() == "1.02.00"
    client.disconnect.assert_awaited_once()


async def test_hardware_version_rejects_wrong_subtype(
    transport: tuple[FakeClient, AsyncMock, BLEDevice],
) -> None:
    client, _, device = transport

    async def reply(_: bytes) -> None:
        client.emit(frame(HARDWARE[:2] + b"\x04", b"1.02.00"))

    client.write.side_effect = reply
    with pytest.raises(ProtocolError, match="version reply"):
        await plug(device).hardware_version()
    client.disconnect.assert_awaited_once()
