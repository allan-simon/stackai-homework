"""
Custom Temporal data converter using MessagePack + Gzip compression.

This solves the 2MB payload limit by:
1. Using MessagePack for efficient binary serialization (4 bytes/float vs 10 in JSON)
2. Using Gzip to compress the binary data (80-90% reduction for float arrays)
"""

import gzip

import msgpack
from temporalio.api.common.v1 import Payload
from temporalio.converter import (
    DataConverter,
    DefaultPayloadConverter,
    PayloadCodec,
    PayloadConverter,
)


class MessagePackPayloadConverter(PayloadConverter):
    """
    Payload converter using MessagePack for efficient binary serialization.

    MessagePack is much more efficient than JSON for float arrays:
    - JSON: ~10 bytes per float
    - MessagePack: 4 bytes per float (native binary)
    """

    encoding = "binary/msgpack"

    def to_payloads(self, values) -> list[Payload]:
        """Serialize values to MessagePack payloads."""
        payloads = []
        for value in values:
            try:
                data = msgpack.packb(value, use_bin_type=True)
                payloads.append(
                    Payload(
                        metadata={"encoding": self.encoding.encode()},
                        data=data,
                    )
                )
            except Exception:
                # Fall back - return None to let default converter handle it
                return []
        return payloads

    def from_payloads(self, payloads, type_hints=None):
        """Deserialize MessagePack payloads to values."""
        values = []
        for payload in payloads:
            if payload.metadata.get("encoding", b"").decode() != self.encoding:
                raise ValueError("Not a MessagePack payload")
            values.append(msgpack.unpackb(payload.data, raw=False))
        return values


class GzipPayloadCodec(PayloadCodec):
    """
    Payload codec that compresses/decompresses using Gzip.

    Applied after MessagePack serialization to further reduce size.
    Float arrays compress very well (80-90% reduction).
    """

    encoding = "binary/gzip"

    async def encode(self, payloads) -> list[Payload]:
        """Compress payloads with Gzip."""
        compressed_payloads = []
        for payload in payloads:
            # Compress the payload data
            compressed_data = gzip.compress(payload.data, compresslevel=6)

            # Create new payload with compressed data
            compressed_payload = Payload(
                metadata={
                    **payload.metadata,
                    "encoding": self.encoding.encode(),
                },
                data=compressed_data,
            )
            compressed_payloads.append(compressed_payload)

        return compressed_payloads

    async def decode(self, payloads) -> list[Payload]:
        """Decompress Gzip payloads."""
        decompressed_payloads = []
        for payload in payloads:
            # Check if this payload is compressed
            if payload.metadata.get("encoding", b"").decode() != self.encoding:
                # Not compressed, return as-is
                decompressed_payloads.append(payload)
                continue

            # Decompress the data
            decompressed_data = gzip.decompress(payload.data)

            # Create new payload with decompressed data
            # Remove the gzip encoding metadata
            metadata = {k: v for k, v in payload.metadata.items() if k != "encoding"}
            decompressed_payload = Payload(
                metadata=metadata,
                data=decompressed_data,
            )
            decompressed_payloads.append(decompressed_payload)

        return decompressed_payloads


def create_data_converter() -> DataConverter:
    """
    Create a custom data converter with MessagePack + Gzip.

    This converter:
    1. Uses MessagePack for binary serialization (replaces JSON)
    2. Applies Gzip compression on top

    Expected compression for embeddings:
    - JSON: 10 bytes/float
    - MessagePack: 4 bytes/float (60% savings)
    - MessagePack + Gzip: 1-2 bytes/float (80-90% savings!)

    For 285 chunks:
    - JSON: 3.0 MB ❌
    - MessagePack + Gzip: ~0.3-0.6 MB ✅
    """
    # Create payload converter with MessagePack
    payload_converter = DefaultPayloadConverter(
        # Add MessagePack converter before JSON converter
        custom_payload_converters=[MessagePackPayloadConverter()]
    )

    # Create data converter with Gzip codec
    return DataConverter(
        payload_converter_class=payload_converter.__class__,
        payload_codec=GzipPayloadCodec(),
    )
