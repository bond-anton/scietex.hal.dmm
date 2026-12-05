"""
Base digital multimeter subpackage.

Holds the transport-agnostic pieces every driver shares: the capability model
that advertises what a meter can do, the frozen snapshots it reports, the error
hierarchy, the transport contract, and the driver contract concrete protocols
implement.

Modules:
    capabilities: Defines the capability model and the SCPI spelling enums.
    data: Defines the identity, state and reading structs.
    errors: Defines the errors shared by drivers.
    protocol: Defines the `DigitalMultimeterProtocol` driver contract.
    transport: Defines the `TransportProtocol` byte-pipe contract and the
        message-size limits.

Exports:
    Access: Whether a setting can be read and whether it can be written.
    CommandSet: The SCPI dialect a meter speaks.
    DigitalMultimeterProtocol: The contract every digital multimeter driver
        implements.
    DmmCapabilities: The complete capability set for one meter.
    DmmError: Base class for every error raised by this package.
    DmmSpecifications: Static limit data for one model.
    DmmState: The function, range and switches a meter currently reports.
    FramingError: A response is not one terminated SCPI message.
    FunctionCapabilities: The supported functions and their range tables.
    Identity: The vendor, model, serial and firmware strings of one meter.
    InputImpedance: The selectable DC voltage input impedance.
    InputImpedanceCapabilities: The input impedance switch and its options.
    MAX_ERROR_DRAIN: Largest number of error-queue entries a drain may read.
    MAX_MESSAGE_BYTES: Largest single response a transport may return.
    MeasurementFunction: The measurement functions a meter can select.
    RATE_READINGS_PER_SECOND: Readings per second for each integration rate.
    Range: One fixed measurement range.
    RangeSelector: The range selection sentinels accepted by a command.
    Rate: The integration rate the meter applies to one reading.
    Reading: One measurement value with its unit and function.
    ScpiError: The device reported a SCPI error for a command.
    TransportClosed: The transport was used after it was closed.
    TransportError: The byte pipe failed.
    TransportProtocol: A byte pipe to one instrument.
    TransportTimeout: A transport operation exceeded its deadline.
    UnexpectedResponse: A response cannot belong to the command it answers.
"""

from __future__ import annotations

from .capabilities import (
    RATE_READINGS_PER_SECOND,
    Access,
    CommandSet,
    DmmCapabilities,
    DmmSpecifications,
    FunctionCapabilities,
    InputImpedance,
    InputImpedanceCapabilities,
    MeasurementFunction,
    Range,
    RangeSelector,
    Rate,
)
from .data import DmmState, Identity, Reading
from .errors import (
    DmmError,
    FramingError,
    ScpiError,
    TransportClosed,
    TransportError,
    TransportTimeout,
    UnexpectedResponse,
)
from .protocol import DigitalMultimeterProtocol
from .transport import MAX_ERROR_DRAIN, MAX_MESSAGE_BYTES, TransportProtocol

__all__ = [
    "Access",
    "CommandSet",
    "DigitalMultimeterProtocol",
    "DmmCapabilities",
    "DmmError",
    "DmmSpecifications",
    "DmmState",
    "FramingError",
    "FunctionCapabilities",
    "Identity",
    "InputImpedance",
    "InputImpedanceCapabilities",
    "MAX_ERROR_DRAIN",
    "MAX_MESSAGE_BYTES",
    "MeasurementFunction",
    "RATE_READINGS_PER_SECOND",
    "Range",
    "RangeSelector",
    "Rate",
    "Reading",
    "ScpiError",
    "TransportClosed",
    "TransportError",
    "TransportProtocol",
    "TransportTimeout",
    "UnexpectedResponse",
]
