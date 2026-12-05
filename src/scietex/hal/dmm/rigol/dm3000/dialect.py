"""Pure RIGOL DM3000-family SCPI dialect.

Every builder returns the command header and its parameters without the
terminator; :meth:`DM3000Dialect.encode` appends ``b"\\n"``. Every parser turns
one response payload into a domain value and raises
:class:`~scietex.hal.dmm.base.errors.UnexpectedResponse` when the payload cannot
belong to its command.

The device persists the selected command set across sessions, so a meter left in
``AGILENT`` rejects every command below with ``-110``/``-113`` until it is told
``CMDSET RIGOL`` again.

Three spellings coexist and are deliberately not derived from one another: the
``:FUNC:<x>`` setter takes the long parameter form, ``:FUNC?`` answers with a
short token (``2WR`` for two-wire resistance) and ``:MEAS:<x>?`` takes the long
form again. The tables below are explicit for that reason.

Constants:
    FUNCTION_PARAMETERS: The ``:FUNC:<x>`` and ``:MEAS:<x>?`` parameter text.
    FUNCTION_RESPONSES: The ``:FUNC?`` token for each function.
    RATE_PARAMETERS: The functions that accept an integration rate.
    RATE_RESPONSES: The ``:RATE:<f>?`` word for each rate.

Classes:
    DM3000Dialect: Builders and parsers for the RIGOL command set.
"""

from __future__ import annotations

import math
from typing import Final

from ...base.capabilities import (
    CommandSet,
    InputImpedance,
    MeasurementFunction,
    RangeSelector,
    Rate,
)
from ...base.data import Identity
from ...base.errors import ScpiError, UnexpectedResponse
from ...transport.framing import encode_command

FUNCTION_PARAMETERS: Final[dict[MeasurementFunction, str]] = {
    MeasurementFunction.DCV: "VOLT:DC",
    MeasurementFunction.ACV: "VOLT:AC",
    MeasurementFunction.DCI: "CURR:DC",
    MeasurementFunction.ACI: "CURR:AC",
    MeasurementFunction.RES2W: "RES",
    MeasurementFunction.RES4W: "FRES",
    MeasurementFunction.FREQ: "FREQuency",
    MeasurementFunction.PERIOD: "PERiod",
    MeasurementFunction.CAP: "CAPacitance",
    MeasurementFunction.CONT: "CONTinuity",
    MeasurementFunction.DIODE: "DIODe",
}
"""Parameter text shared by the ``:FUNC:<x>`` setter and ``:MEAS:<x>?`` query."""

FUNCTION_RESPONSES: Final[dict[MeasurementFunction, str]] = {
    MeasurementFunction.DCV: "DCV",
    MeasurementFunction.ACV: "ACV",
    MeasurementFunction.DCI: "DCI",
    MeasurementFunction.ACI: "ACI",
    MeasurementFunction.RES2W: "2WR",
    MeasurementFunction.RES4W: "4WR",
    MeasurementFunction.FREQ: "FREQ",
    MeasurementFunction.PERIOD: "PERI",
    MeasurementFunction.CAP: "CAP",
    MeasurementFunction.CONT: "CONT",
    MeasurementFunction.DIODE: "DIODE",
}
"""The short token ``:FUNC?`` answers with, which differs from the setter text."""

_RESPONSE_FUNCTIONS: Final[dict[str, MeasurementFunction]] = {
    token.upper(): function for function, token in FUNCTION_RESPONSES.items()
}

RATE_PARAMETERS: Final[dict[MeasurementFunction, str]] = {
    MeasurementFunction.DCV: "VOLT:DC",
    MeasurementFunction.ACV: "VOLT:AC",
    MeasurementFunction.DCI: "CURR:DC",
    MeasurementFunction.ACI: "CURR:AC",
    MeasurementFunction.RES2W: "RES",
    MeasurementFunction.RES4W: "FRES",
}
"""The functions the device accepts an integration rate for."""

_RATE_RESPONSES: Final[dict[str, Rate]] = {
    "FAST": Rate.FAST,
    "MEDIUM": Rate.MEDIUM,
    "SLOW": Rate.SLOW,
    "F": Rate.FAST,
    "M": Rate.MEDIUM,
    "S": Rate.SLOW,
}

_IMPEDANCE_RESPONSES: Final[dict[str, InputImpedance]] = {
    InputImpedance.MEG10.value: InputImpedance.MEG10,
    InputImpedance.GIG10.value: InputImpedance.GIG10,
}


class DM3000Dialect:
    """Builders and parsers for the RIGOL DM3000 command set.

    The dialect is a stateless value: one instance serves any number of drivers
    and carries no connection of its own.
    """

    __slots__ = ()

    def encode(self, header: str) -> bytes:
        """
        Encode one command for the wire.

        Args:
            header: Command text without a terminator.

        Returns:
            bytes: ASCII text followed by ``b"\\n"``.
        """
        return encode_command(header)

    def identify(self) -> str:
        """Build the identity query."""
        return "*IDN?"

    def reset(self) -> str:
        """Build the instrument reset."""
        return "*RST"

    def clear_status(self) -> str:
        """Build the status and error-queue clear."""
        return "*CLS"

    def operation_complete(self) -> str:
        """Build the operation-complete query."""
        return "*OPC?"

    def error_query(self) -> str:
        """Build the error-queue query."""
        return "SYST:ERR?"

    def command_set(self) -> str:
        """Build the command-set query."""
        return "CMDSET?"

    def set_command_set(self, command_set: CommandSet) -> str:
        """
        Build the command-set selection.

        Args:
            command_set: The SCPI dialect to select.

        Returns:
            str: The command, such as ``"CMDSET RIGOL"``.
        """
        return f"CMDSET {command_set.value}"

    def function(self) -> str:
        """Build the selected-function query."""
        return ":FUNC?"

    def set_function(self, function: MeasurementFunction) -> str:
        """
        Build the function selection.

        Args:
            function: The function to select.

        Returns:
            str: The command, such as ``":FUNC:VOLT:DC"``.
        """
        return f":FUNC:{FUNCTION_PARAMETERS[function]}"

    def measure(self, function: MeasurementFunction) -> str:
        """
        Build a measurement query for one function.

        ``:MEAS?`` is the new-data flag on this device, not a measurement, so the
        function is always spelled out.

        Args:
            function: The function to measure.

        Returns:
            str: The query, such as ``":MEAS:VOLT:DC?"``.
        """
        return f":MEAS:{FUNCTION_PARAMETERS[function]}?"

    def range_query(self, function: MeasurementFunction) -> str:
        """
        Build the range-index query of one function.

        Args:
            function: The function whose range is queried.

        Returns:
            str: The query, such as ``":MEAS:VOLT:DC:RANGe?"``.
        """
        return f":MEAS:{FUNCTION_PARAMETERS[function]}:RANGe?"

    def set_range(
        self, function: MeasurementFunction, selector: int | RangeSelector
    ) -> str:
        """
        Build the range selection of one function.

        Args:
            function: The function whose range is selected.
            selector: A device range index or a ``MIN``/``MAX``/``DEF`` sentinel.

        Returns:
            str: The command, such as ``":MEAS:VOLT:DC 2"``.
        """
        value = selector.value if isinstance(selector, RangeSelector) else str(selector)
        return f":MEAS:{FUNCTION_PARAMETERS[function]} {value}"

    def set_measure_mode(self, *, auto: bool) -> str:
        """
        Build the auto/manual ranging selection.

        Args:
            auto: ``True`` selects ``:MEAS AUTO``, ``False`` selects
                ``:MEAS MANU``.

        Returns:
            str: The command.
        """
        return ":MEAS AUTO" if auto else ":MEAS MANU"

    def rate_query(self, function: MeasurementFunction) -> str:
        """
        Build the integration-rate query of one function.

        Args:
            function: The function whose rate is queried.

        Returns:
            str: The query, such as ``":RATE:VOLT:DC?"``.

        Raises:
            ValueError: The function accepts no integration rate.
        """
        return f":RATE:{self._rate_parameter(function)}?"

    def set_rate(self, function: MeasurementFunction, rate: Rate) -> str:
        """
        Build the integration-rate selection of one function.

        Args:
            function: The function whose rate is set.
            rate: The integration rate to apply.

        Returns:
            str: The command, such as ``":RATE:VOLT:DC F"``.

        Raises:
            ValueError: The function accepts no integration rate.
        """
        return f":RATE:{self._rate_parameter(function)} {rate.value}"

    def input_impedance_query(self) -> str:
        """Build the DC input-impedance query."""
        return ":MEAS:VOLT:DC:IMPedance?"

    def set_input_impedance(self, impedance: InputImpedance) -> str:
        """
        Build the DC input-impedance selection.

        Args:
            impedance: The impedance to select.

        Returns:
            str: The command, such as ``":MEAS:VOLT:DC:IMPedance 10G"``.
        """
        return f":MEAS:VOLT:DC:IMPedance {impedance.value}"

    def trigger_source(self) -> str:
        """Build the trigger-source query."""
        return ":TRIG:SOURce?"

    def supports_rate(self, function: MeasurementFunction) -> bool:
        """
        Return whether ``function`` accepts an integration rate.

        Args:
            function: The measurement function to test.

        Returns:
            bool: ``True`` for the six DC/AC voltage, current and resistance
            functions.
        """
        return function in RATE_PARAMETERS

    @staticmethod
    def _rate_parameter(function: MeasurementFunction) -> str:
        try:
            return RATE_PARAMETERS[function]
        except KeyError:
            raise ValueError(f"{function.name} accepts no integration rate") from None

    def parse_identity(self, text: str) -> Identity:
        """
        Parse an ``*IDN?`` response.

        Args:
            text: The response payload without its terminator.

        Returns:
            Identity: The vendor, model, serial and firmware strings.

        Raises:
            UnexpectedResponse: The response has fewer than four fields.
        """
        fields = text.split(",", 3)
        if len(fields) < 4:
            raise UnexpectedResponse(f"not an identity response: {text!r}")
        vendor, model, serial, firmware = (field.strip() for field in fields)
        return Identity(
            vendor=vendor,
            model=model,
            serial=serial,
            firmware=firmware,
            raw=text,
        )

    def parse_error(self, text: str) -> ScpiError | None:
        """
        Parse one ``SYST:ERR?`` response.

        Args:
            text: The response payload, such as ``'-113,"Undefined header"'``.

        Returns:
            ScpiError | None: The reported error, or ``None`` for the
            ``0,"No error"`` entry.

        Raises:
            UnexpectedResponse: The response is not a code with a message.
        """
        code_text, separator, remainder = text.strip().partition(",")
        if not separator:
            raise UnexpectedResponse(f"not an error-queue entry: {text!r}")
        try:
            code = int(code_text.strip())
        except ValueError as exc:
            raise UnexpectedResponse(f"not an error-queue entry: {text!r}") from exc
        message = remainder.strip()
        if len(message) >= 2 and message.startswith('"') and message.endswith('"'):
            message = message[1:-1]
        if code == 0:
            return None
        return ScpiError(code, message)

    def parse_function(self, text: str) -> MeasurementFunction:
        """
        Parse a ``:FUNC?`` response.

        Args:
            text: The short token the device answers with, such as ``"2WR"``.

        Returns:
            MeasurementFunction: The matching function.

        Raises:
            UnexpectedResponse: The token is not a known function.
        """
        function = _RESPONSE_FUNCTIONS.get(text.strip().upper())
        if function is None:
            raise UnexpectedResponse(f"not a measurement function: {text!r}")
        return function

    def parse_index(self, text: str) -> int:
        """
        Parse a bare range index.

        Args:
            text: The response payload, such as ``"3"``.

        Returns:
            int: The non-negative range index.

        Raises:
            UnexpectedResponse: The payload is not a non-negative integer.
        """
        try:
            index = int(text.strip())
        except ValueError as exc:
            raise UnexpectedResponse(f"not a range index: {text!r}") from exc
        if index < 0:
            raise UnexpectedResponse(f"not a range index: {text!r}")
        return index

    def parse_rate(self, text: str) -> Rate:
        """
        Parse a ``:RATE:<f>?`` response.

        The device answers with the full word; the single-letter spelling is
        accepted as well.

        Args:
            text: The response payload, such as ``"MEDIUM"``.

        Returns:
            Rate: The matching rate.

        Raises:
            UnexpectedResponse: The payload is not a known rate.
        """
        rate = _RATE_RESPONSES.get(text.strip().upper())
        if rate is None:
            raise UnexpectedResponse(f"not an integration rate: {text!r}")
        return rate

    def parse_float(self, text: str) -> float:
        """
        Parse a measurement value.

        Args:
            text: The response payload in decimal or scientific notation.

        Returns:
            float: The finite value.

        Raises:
            UnexpectedResponse: The payload is not a finite number.
        """
        try:
            value = float(text.strip())
        except ValueError as exc:
            raise UnexpectedResponse(f"not a measurement value: {text!r}") from exc
        if not math.isfinite(value):
            raise UnexpectedResponse(f"not a finite measurement value: {text!r}")
        return value

    def parse_input_impedance(self, text: str) -> InputImpedance:
        """
        Parse an input-impedance query.

        Args:
            text: The response payload, such as ``"10M"``.

        Returns:
            InputImpedance: The matching impedance.

        Raises:
            UnexpectedResponse: The payload is not a selectable impedance.
        """
        impedance = _IMPEDANCE_RESPONSES.get(text.strip().upper())
        if impedance is None:
            raise UnexpectedResponse(f"not an input impedance: {text!r}")
        return impedance

    def parse_command_set(self, text: str) -> CommandSet:
        """
        Parse a ``CMDSET?`` response.

        Args:
            text: The response payload, such as ``"RIGOL"``.

        Returns:
            CommandSet: The matching dialect.

        Raises:
            UnexpectedResponse: The payload is not a known command set.
        """
        try:
            return CommandSet(text.strip().upper())
        except ValueError as exc:
            raise UnexpectedResponse(f"not a command set: {text!r}") from exc
