import hashlib
import struct

import pytest

from apps.radius import coa

SECRET = b"s3cret"


def response_for(request: bytes, code: int) -> bytes:
    header = struct.pack("!BBH", code, request[1], 20)
    auth = hashlib.md5(header + request[4:20] + SECRET).digest()  # noqa: S324
    return header + auth


def test_request_authenticator_follows_rfc5176():
    packet = coa.build_disconnect(
        identifier=7, secret=SECRET, username="ABCDEFGHJK", session_id="81a00001"
    )
    code, identifier, length = struct.unpack("!BBH", packet[:4])
    assert (code, identifier, length) == (40, 7, len(packet))
    expected = hashlib.md5(packet[:4] + bytes(16) + packet[20:] + SECRET).digest()  # noqa: S324
    assert packet[4:20] == expected
    assert packet[20:22] == bytes([1, 12]) and packet[22:32] == b"ABCDEFGHJK"


def test_ack_nak_and_forged_response():
    request = coa.build_disconnect(identifier=9, secret=SECRET, username="X")
    assert coa.check_response(response_for(request, 41), request, SECRET) is True
    assert coa.check_response(response_for(request, 42), request, SECRET) is False
    forged = bytearray(response_for(request, 41))
    forged[5] ^= 0xFF
    with pytest.raises(coa.CoaError):
        coa.check_response(bytes(forged), request, SECRET)
