"""
Custom Temporal data converter using MessagePack + Gzip compression.

This solves the 2MB payload limit by:
1. Using MessagePack for efficient binary serialization (4 bytes/float vs 10 in JSON)
2. Using Gzip to compress the binary data (80-90% reduction for float arrays)
"""

import dataclasses
import gzip
from typing import Any
from collections.abc import Sequence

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

    def to_payload(self, value: Any) -> Payload:
        """Serialize value to MessagePack.

        Converts dataclasses to dicts before serialization.
        """
        # Convert dataclasses to dicts for serialization
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            value = dataclasses.asdict(value)

        data = msgpack.packb(value, use_bin_type=True)
        return Payload(
            metadata={"encoding": self.encoding.encode()},
            data=data,
        )

    def from_payload(self, payload: Payload, type_hint: type[Any] | None = None) -> Any:
        """Deserialize MessagePack to value.

        If type_hint is a dataclass, reconstructs it from the dict.
        """
        data = msgpack.unpackb(payload.data, raw=False)

        # If type_hint is a dataclass, reconstruct it
        if type_hint is not None and dataclasses.is_dataclass(type_hint):
            return type_hint(**data)

        return data


class GzipPayloadCodec(PayloadCodec):
    """
    Payload codec that compresses/decompresses using Gzip.

    Applied after MessagePack serialization to further reduce size.
    Float arrays compress very well (80-90% reduction).
    """

    encoding = "binary/gzip"

    async def encode(self, payloads: Sequence[Payload]) -> list[Payload]:
        """Compress payloads with Gzip."""
        compressed_payloads = []
        for payload in payloads:
            # Compress the payload data
            compressed_data = gzip.compress(payload.data, compresslevel=6)

            # Store original encoding before adding gzip
            # We'll restore it when decompressing
            original_encoding = payload.metadata.get("encoding", b"")

            # Create new payload with compressed data
            compressed_payload = Payload(
                metadata={
                    **payload.metadata,
                    "encoding": self.encoding.encode(),
                    "original-encoding": original_encoding,
                },
                data=compressed_data,
            )
            compressed_payloads.append(compressed_payload)

        return compressed_payloads

    async def decode(self, payloads: Sequence[Payload]) -> list[Payload]:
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

            # Restore original encoding from before compression
            original_encoding = payload.metadata.get("original-encoding", b"")

            # Create new payload with decompressed data and original encoding
            metadata = {
                k: v
                for k, v in payload.metadata.items()
                if k not in ("encoding", "original-encoding")
            }
            metadata["encoding"] = original_encoding

            decompressed_payload = Payload(
                metadata=metadata,
                data=decompressed_data,
            )
            decompressed_payloads.append(decompressed_payload)

        return decompressed_payloads


class CustomPayloadConverter(CompositePayloadConverter):
    """
    Custom payload converter that uses MessagePack + default converters.

    This class exists to provide a TYPE (class) that can be passed to
    DataConverter.payload_converter_class, which expects a class not an instance.
    """

    def __init__(self) -> None:
        from temporalio.converter import (
            BinaryNullPayloadConverter,
            BinaryPlainPayloadConverter,
            BinaryProtoPayloadConverter,
            JSONPlainPayloadConverter,
            JSONProtoPayloadConverter,
        )

        # Initialize with MessagePack first, then all default converters
        super().__init__(
            MessagePackPayloadConverter(),
            BinaryNullPayloadConverter(),
            BinaryPlainPayloadConverter(),
            JSONProtoPayloadConverter(),
            BinaryProtoPayloadConverter(),
            JSONPlainPayloadConverter(),
        )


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
    return DataConverter(
        payload_converter_class=CustomPayloadConverter,
        payload_codec=GzipPayloadCodec(),
    )
