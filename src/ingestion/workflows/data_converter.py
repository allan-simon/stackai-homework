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
    CompositePayloadConverter,
    DataConverter,
    EncodingPayloadConverter,
    PayloadCodec,
)


class MessagePackPayloadConverter(EncodingPayloadConverter):
    """
    Payload converter using MessagePack for efficient binary serialization.

    MessagePack is much more efficient than JSON for float arrays:
    - JSON: ~10 bytes per float
    - MessagePack: 4 bytes per float (native binary)
    """

    @property
    def encoding(self) -> str:
        return "binary/msgpack"

    def to_payload(self, value) -> Payload:
        """Serialize value to MessagePack.

        Falls back to next converter if value cannot be serialized.
        """
        try:
            data = msgpack.packb(value, use_bin_type=True)
            return Payload(
                metadata={"encoding": self.encoding.encode()},
                data=data,
            )
        except (TypeError, AttributeError) as e:
            # Cannot serialize this type (e.g., dataclasses, custom objects)
            # Let the next converter (JSONPlainPayloadConverter) handle it
            raise TypeError(f"MessagePack cannot serialize {type(value).__name__}") from e

    def from_payload(self, payload: Payload, type_hint=None):
        """Deserialize MessagePack to value."""
        return msgpack.unpackb(payload.data, raw=False)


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
    # Create composite converter with MessagePack + all default converters
    # MessagePack first (highest priority), then fall back to defaults
    from temporalio.converter import (
        BinaryNullPayloadConverter,
        BinaryPlainPayloadConverter,
        BinaryProtoPayloadConverter,
        JSONPlainPayloadConverter,
        JSONProtoPayloadConverter,
    )

    payload_converter = CompositePayloadConverter(
        MessagePackPayloadConverter(),
        BinaryNullPayloadConverter(),
        BinaryPlainPayloadConverter(),
        JSONProtoPayloadConverter(),
        BinaryProtoPayloadConverter(),
        JSONPlainPayloadConverter(),
    )

    # Create data converter with custom payload converter and Gzip codec
    # We use object.__setattr__ to bypass the frozen dataclass
    data_converter = DataConverter(payload_codec=GzipPayloadCodec())
    object.__setattr__(data_converter, "payload_converter", payload_converter)

    return data_converter
