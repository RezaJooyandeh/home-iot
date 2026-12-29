# H5082 protocol notes

**Verified on hardware:** manufacturer ID `0x8802` with the 5-byte payload
`ec 00 01 01 SS`, where bit `0x02` of `SS` is the left outlet and `0x01` the
right. **Source-derived:** the local name prefix is `ihoment_H5082_`; the
four-hex-digit suffix is an unverified filter. The decoder requires the
caller's manufacturer ID and exact payload length, since other firmware may
differ.

The observed implementation uses notify characteristic
`00010203-0405-0607-0809-0a0b0c0d2b10` and write characteristic
`00010203-0405-0607-0809-0a0b0c0d2b11`. Requests contain 19 bytes padded
with zeroes and a final XOR of those bytes.

| Request body starts with | Meaning | Reply accepted by this library |
| --- | --- | --- |
| `AA B1` | Request pairing key | `AA B1 01` followed by 16 nonzero-in-aggregate key bytes; subtype `00` means "not ready" until a button press; the library repeats the request (verified on hardware) |
| `AA 06` | Read firmware version | `AA 06` followed by an ASCII version such as `1.00.12` and zero padding; no authentication needed (verified) |
| `AA 07 03` | Read hardware version | `AA 07 03` followed by an ASCII version such as `1.02.00` and zero padding; no authentication needed (verified). `AA 07` alone gets no reply |
| `AA 14` | Read a MAC address | `AA 14` followed by 6 MAC bytes and zero padding; no authentication needed (verified). It differs from the Bluetooth address; that it is the Wi-Fi MAC is unverified |
| `33 B2` followed by key | Authenticate | `33 B2 00` and zero padding; `33 B2 01` is rejection (verified) |
| `33 01 22` / `33 01 20` | Left on / off | `33 01 00` and zero padding (verified) |
| `33 01 11` / `33 01 10` | Right on / off | `33 01 00` and zero padding (verified) |

**Validation policy:** all replies must be 20 bytes and their XOR must be zero;
every hardware reply seen so far satisfied this. Any other status or nonzero
padding is a `ProtocolError`, rather than a prefix being taken as success. The
acknowledgement does not identify which command it answers; one command is in
flight per connection. Failure statuses for outlet commands are unverified.

Unrelated notification types are ignored. One operation owns each
connection; control uses one waiter for authentication and a different waiter
for its single command. Delayed callbacks from a closed session cannot satisfy
another session's waiter. Establishing a connection can be retried, but writes
are not replayed. Each transport/reply phase has a deadline. Once the retry
connector hands over a client, disconnect releases its subscription, with a
bounded cleanup attempt even on cancellation. The connector and backend own
cleanup of connection attempts that fail before a client is returned.
If a transport fails during disconnect, a link may remain open until its
backend or the device releases it.

The key is opaque and caller-owned. The package never logs keys, payloads or
raw transport exceptions. The auth write buffer has a redacted string
representation for Bleak backends that format it directly. Custom backends,
packet dumps, and debug traces below Bleak are outside this boundary; do not
enable raw transport logging during pairing or authentication.

References: [virtuald/govee-ble-plugs](https://github.com/virtuald/govee-ble-plugs/blob/1390781163b6315449108a02b44bb3e5583dbb4f/custom_components/govee-ble-plugs/plugs.py)
and [H5082 reverse-engineering scripts](https://github.com/egold555/Govee-Reverse-Engineering/tree/master/Products/H5082).
