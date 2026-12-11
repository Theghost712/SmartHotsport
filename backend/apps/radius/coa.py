"""RADIUS Disconnect-Request sender (RFC 5176), for ending sessions (FR-136, FR-107).

A small direct implementation: one packet type, three attributes, and a response
check, which avoids a dependency for this one job. Requests go to the router's
tunnel address on port 1700, the RouterOS default (SDD 6.4).
"""

import hashlib
import os
import socket
import struct

DISCONNECT_REQUEST = 40
DISCONNECT_ACK = 41
DISCONNECT_NAK = 42

ATTR_USER_NAME = 1
ATTR_FRAMED_IP_ADDRESS = 8
ATTR_ACCT_SESSION_ID = 44
ATTR_EVENT_TIMESTAMP = 55


class CoaError(Exception):
    pass


def _attribute(kind: int, value: bytes) -> bytes:
    if len(value) > 253:
        raise ValueError("RADIUS attribute too long")
    return struct.pack("!BB", kind, len(value) + 2) + value


def build_disconnect(
    *,
    identifier: int,
    secret: bytes,
    username: str,
    session_id: str | None = None,
    framed_ip: str | None = None,
    timestamp: int | None = None,
) -> bytes:
    attributes = _attribute(ATTR_USER_NAME, username.encode())
    if session_id:
        attributes += _attribute(ATTR_ACCT_SESSION_ID, session_id.encode())
    if framed_ip:
        attributes += _attribute(ATTR_FRAMED_IP_ADDRESS, socket.inet_aton(framed_ip))
    if timestamp is not None:
        attributes += _attribute(ATTR_EVENT_TIMESTAMP, struct.pack("!I", timestamp))
    length = 20 + len(attributes)
    header = struct.pack("!BBH", DISCONNECT_REQUEST, identifier, length)
    # RFC 5176 section 2.3: MD5(Code + Identifier + Length + 16 zero octets + Attributes
    # + Secret).
    authenticator = hashlib.md5(  # noqa: S324 (required by the RADIUS protocol)
        header + bytes(16) + attributes + secret
    ).digest()
    return header + authenticator + attributes


def check_response(packet: bytes, request: bytes, secret: bytes) -> bool:
    """True for a valid Disconnect-ACK matching ``request``; False for a valid NAK."""
    if len(packet) < 20:
        raise CoaError("short response")
    code, identifier, length = struct.unpack("!BBH", packet[:4])
    if identifier != request[1] or length > len(packet):
        raise CoaError("response does not match the request")
    expected = hashlib.md5(  # noqa: S324
        packet[:4] + request[4:20] + packet[20:length] + secret
    ).digest()
    if expected != packet[4:20]:
        raise CoaError("bad response authenticator")
    if code == DISCONNECT_ACK:
        return True
    if code == DISCONNECT_NAK:
        return False
    raise CoaError(f"unexpected response code {code}")


def send_disconnect(
    *,
    host: str,
    port: int,
    secret: str,
    username: str,
    session_id: str | None = None,
    framed_ip: str | None = None,
    timeout: float = 3.0,
    timestamp: int | None = None,
) -> bool:
    identifier = os.urandom(1)[0]
    request = build_disconnect(
        identifier=identifier,
        secret=secret.encode(),
        username=username,
        session_id=session_id,
        framed_ip=framed_ip,
        timestamp=timestamp,
    )
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        for _attempt in range(2):
            sock.sendto(request, (host, port))
            try:
                packet, _ = sock.recvfrom(4096)
            except TimeoutError:
                continue
            return check_response(packet, request, secret.encode())
    raise CoaError("no response")
