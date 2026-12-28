"""Pure UNI-T UT8806E SCPI dialect.

Every builder returns the command header and its parameters without the
terminator; :meth:`UT8806Dialect.encode` appends ``b"\\n"``. Every parser turns
one response payload into a domain value and raises
:class:`~scietex.hal.dmm.base.errors.UnexpectedResponse` when the payload cannot
belong to its command.

The UT8806E speaks a SCPI dialect of its own, distinct from the RIGOL DM3000
family: the function setter takes a quoted short spelling (``FUNC "VOLT:DC"``),
the range commands are ``<function>:RANG`` rather than ``:MEAS:<function>``,
the integration time is NPLC rather than a F/M/S rate, and there is no
``CMDSET`` command. The error queue is queried with ``SYST:ERR:NEXT?``: the
bare ``SYST:ERR?`` form wedges the USBTMC endpoint on this device.

The device reports the selected range as a full-scale value rather than an
index, and reports an overload as the magnitude ``9.9e37`` (the manual's ``*``
marks invalid data). Both are handled by :meth:`UT8806Dialect.parse_reading`.

Constants:
    OVERLOAD_MARKER: The invalid-data marker the manual documents.
    FUNCTION_PARAMETERS: The short spelling shared by ``FUNC`` and ``MEAS``.
    RANGE_PARAMETERS: The short spelling of the range commands per function.

Classes:
    UT8806Dialect: Builders and parsers for the UT8806E command set.
"""

from __future__ import annotations

import math
from typing import Final

from ...base.capabilities import (
    InputImpedance,
    MeasurementFunction,
    RangeSelector,
)
from ...base.data import Identity
from ...base.errors import ScpiError, UnexpectedResponse
from ...transport.framing import encode_command
from .ranges import OVERLOAD_THRESHOLD

OVERLOAD_MARKER: Final = "*"
"""The invalid-data marker the manual documents."""

FUNCTION_PARAMETERS: Final[dict[MeasurementFunction, str]] = {
    function: function.value for function in MeasurementFunction
}
"""The short spelling shared by the ``FUNC`` setter and the ``MEAS`` query."""

RANGE_PARAMETERS: Final[dict[MeasurementFunction, str]] = {
    MeasurementFunction.DCV: "VOLT:DC",
    MeasurementFunction.ACV: "VOLT:AC",
    MeasurementFunction.DCI: "CURR:DC",
    MeasurementFunction.ACI: "CURR:AC",
    MeasurementFunction.RES2W: "RES",
    MeasurementFunction.RES4W: "FRES",
    MeasurementFunction.CAP: "CAP",
    MeasurementFunction.FREQ: "FREQ:VOLT",
    MeasurementFunction.PERIOD: "PER:VOLT",
}
"""The short spelling of the range commands per ranged function."""

_RESPONSE_FUNCTIONS: Final[dict[str, MeasurementFunction]] = {
    **{function.value.upper(): function for function in MeasurementFunction},
    "DIOD": MeasurementFunction.DIODE,
}
"""The ``FUNC?`` token for each function.

The device truncates the diode token to ``"DIOD"``, so that spelling is mapped
explicitly alongside the full enum values.
"""


class UT8806Dialect:
    """Builders and parsers for the UT8806E command set.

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
        """Build the error-queue query.

        The bare ``SYST:ERR?`` form wedges the USBTMC endpoint on this device;
        only the explicit ``:NEXT`` form replies.
        """
        return "SYST:ERR:NEXT?"

    def function(self) -> str:
        """Build the selected-function query."""
        return "FUNC?"

    def set_function(self, function: MeasurementFunction) -> str:
        """
        Build the function selection.

        Args:
            function: The function to select.

        Returns:
            str: The command, such as ``'FUNC "VOLT:DC"'``.
        """
        return f'FUNC "{FUNCTION_PARAMETERS[function]}"'

    def measure(self, function: MeasurementFunction) -> str:
        """
        Build a measurement query for one function.

        Args:
            function: The function to measure.

        Returns:
            str: The query, such as ``"MEAS:VOLT:DC?"``.
        """
        return f"MEAS:{FUNCTION_PARAMETERS[function]}?"

    def range_query(self, function: MeasurementFunction) -> str:
        """
        Build the range query of one function.

        Args:
            function: The function whose range is queried.

        Returns:
            str: The query, such as ``"VOLT:DC:RANG?"``.

        Raises:
            ValueError: The function accepts no range parameter.
        """
        return f"{self._range_parameter(function)}:RANG?"

    def set_range(
        self, function: MeasurementFunction, selector: float | RangeSelector
    ) -> str:
        """
        Build the range selection of one function.

        Args:
            function: The function whose range is selected.
            selector: A full-scale value or a ``MIN``/``MAX``/``DEF`` sentinel.

        Returns:
            str: The command, such as ``"VOLT:DC:RANG 2.000000E+01"``.

        Raises:
            ValueError: The function accepts no range parameter.
        """
        value = (
            selector.value if isinstance(selector, RangeSelector) else f"{selector:E}"
        )
        return f"{self._range_parameter(function)}:RANG {value}"

    def auto_range_query(self, function: MeasurementFunction) -> str:
        """
        Build the auto-range query of one function.

        Args:
            function: The function whose auto-range state is queried.

        Returns:
            str: The query, such as ``"VOLT:DC:RANG:AUTO?"``.

        Raises:
            ValueError: The function accepts no range parameter.
        """
        return f"{self._range_parameter(function)}:RANG:AUTO?"

    def set_auto_range(self, function: MeasurementFunction, *, enabled: bool) -> str:
        """
        Build the auto-range selection of one function.

        Args:
            function: The function whose auto-range state is set.
            enabled: Whether the meter should pick the range itself.

        Returns:
            str: The command, such as ``"VOLT:DC:RANG:AUTO ON"``.

        Raises:
            ValueError: The function accepts no range parameter.
        """
        state = "ON" if enabled else "OFF"
        return f"{self._range_parameter(function)}:RANG:AUTO {state}"

    def supports_range(self, function: MeasurementFunction) -> bool:
        """
        Return whether ``function`` accepts a range parameter.

        Args:
            function: The measurement function to test.

        Returns:
            bool: ``True`` for every function except continuity and diode.
        """
        return function in RANGE_PARAMETERS

    @staticmethod
    def _range_parameter(function: MeasurementFunction) -> str:
        try:
            return RANGE_PARAMETERS[function]
        except KeyError:
            raise ValueError(f"{function.name} accepts no range parameter") from None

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
        Parse one ``SYST:ERR:NEXT?`` response.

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
        Parse a ``FUNC?`` response.

        The device answers with a quoted short spelling, such as ``"VOLT:DC"``,
        and truncates the diode token to ``"DIOD"``.

        Args:
            text: The response payload.

        Returns:
            MeasurementFunction: The matching function.

        Raises:
            UnexpectedResponse: The token is not a known function.
        """
        token = text.strip().strip('"').strip().upper()
        function = _RESPONSE_FUNCTIONS.get(token)
        if function is None:
            raise UnexpectedResponse(f"not a measurement function: {text!r}")
        return function

    def parse_range_value(self, text: str) -> float:
        """
        Parse a range query response.

        The device answers with the full-scale value, such as
        ``"+2.00000000E+01"``.

        Args:
            text: The response payload.

        Returns:
            float: The finite positive full-scale value.

        Raises:
            UnexpectedResponse: The payload is not a finite positive number.
        """
        try:
            value = float(text.strip())
        except ValueError as exc:
            raise UnexpectedResponse(f"not a range value: {text!r}") from exc
        if not math.isfinite(value) or value <= 0.0:
            raise UnexpectedResponse(f"not a range value: {text!r}")
        return value

    def parse_bool(self, text: str) -> bool:
        """
        Parse a boolean query response.

        Args:
            text: The response payload, such as ``"0"`` or ``"1"``.

        Returns:
            bool: The parsed state.

        Raises:
            UnexpectedResponse: The payload is not a known boolean spelling.
        """
        token = text.strip().upper()
        if token in {"1", "ON", "TRUE"}:
            return True
        if token in {"0", "OFF", "FALSE"}:
            return False
        raise UnexpectedResponse(f"not a boolean: {text!r}")

    def parse_reading(
        self, text: str, *, threshold: float = OVERLOAD_THRESHOLD
    ) -> tuple[float | None, bool]:
        """
        Parse a measurement response.

        The device reports an overload as the magnitude ``9.9e37`` and invalid
        data as ``*``; both mean there is no valid reading.

        Args:
            text: The response payload.
            threshold: The magnitude at or above which the reading is an
                overload.

        Returns:
            tuple[float | None, bool]: The value and the overload flag. The
            invalid-data marker yields ``(None, True)``; a numeric overload
            keeps its value and sets the flag.

        Raises:
            UnexpectedResponse: The payload is neither a finite number nor the
            invalid-data marker.
        """
        stripped = text.strip()
        if stripped == OVERLOAD_MARKER:
            return None, True
        try:
            value = float(stripped)
        except ValueError as exc:
            raise UnexpectedResponse(f"not a measurement value: {text!r}") from exc
        if not math.isfinite(value):
            raise UnexpectedResponse(f"not a finite measurement value: {text!r}")
        return value, abs(value) >= threshold

    def parse_input_impedance(self, text: str) -> InputImpedance:
        """
        Parse an input-impedance response.

        The UT8806E exposes no SCPI command for the input impedance, so this
        parser exists only to satisfy the shared dialect surface and always
        rejects its input.

        Args:
            text: The response payload.

        Raises:
            UnexpectedResponse: Always.
        """
        raise UnexpectedResponse(f"not an input impedance: {text!r}")
