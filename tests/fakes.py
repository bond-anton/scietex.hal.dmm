"""Fake transports for the RIGOL DM3000 driver tests.

:class:`FakeTransport` implements the transport contract over a command to
payload routing table. :class:`FakeDmmServer` is a small state machine that
mimics the verified DM3058E replies, including the command-set persistence, the
short ``:FUNC?`` tokens and the full-word ``:RATE:?`` answers.

Both fakes pad the raw reply and split it again before returning, which is the
behaviour of the real transport: the kernel ``usbtmc`` read returns uninitialised
bytes past the terminator.

Classes:
    FakeTransport: A routing-table transport.
    FakeDmmServer: A stateful transport that answers like the device.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Mapping

try:
    from src.scietex.hal.dmm.base.capabilities import (
        InputImpedance,
        MeasurementFunction,
        Rate,
    )
    from src.scietex.hal.dmm.base.errors import TransportClosed, UnexpectedResponse
    from src.scietex.hal.dmm.rigol.dm3000.dialect import (
        FUNCTION_PARAMETERS,
        FUNCTION_RESPONSES,
        RATE_PARAMETERS,
    )
    from src.scietex.hal.dmm.rigol.dm3000.ranges import RANGES
    from src.scietex.hal.dmm.transport.framing import split_message
    from src.scietex.hal.dmm.unit.ut8806.dialect import (
        FUNCTION_PARAMETERS as UT8806_FUNCTION_PARAMETERS,
    )
    from src.scietex.hal.dmm.unit.ut8806.dialect import (
        RANGE_PARAMETERS as UT8806_RANGE_PARAMETERS,
    )
    from src.scietex.hal.dmm.unit.ut8806.ranges import RANGES as UT8806_RANGES
except ImportError:
    from scietex.hal.dmm.base.capabilities import (
        InputImpedance,
        MeasurementFunction,
        Rate,
    )
    from scietex.hal.dmm.base.errors import TransportClosed, UnexpectedResponse
    from scietex.hal.dmm.rigol.dm3000.dialect import (
        FUNCTION_PARAMETERS,
        FUNCTION_RESPONSES,
        RATE_PARAMETERS,
    )
    from scietex.hal.dmm.rigol.dm3000.ranges import RANGES
    from scietex.hal.dmm.transport.framing import split_message
    from scietex.hal.dmm.unit.ut8806.dialect import (
        FUNCTION_PARAMETERS as UT8806_FUNCTION_PARAMETERS,
    )
    from scietex.hal.dmm.unit.ut8806.dialect import (
        RANGE_PARAMETERS as UT8806_RANGE_PARAMETERS,
    )
    from scietex.hal.dmm.unit.ut8806.ranges import RANGES as UT8806_RANGES


class FakeTransport:
    """A transport that answers from a command to payload routing table.

    ``responses`` maps command text without its terminator to the reply payload.
    ``raise_on`` maps command text to an exception raised when that command is
    written or queried. ``padding`` is appended after the terminator of every raw
    reply and discarded by the split, which mirrors the kernel read.

    The fake starts open so a test can drive one driver method without a full
    connect round-trip; :meth:`open` still counts the call.
    """

    def __init__(
        self,
        responses: Mapping[str, str] | None = None,
        *,
        raise_on: Mapping[str, BaseException] | None = None,
        padding: bytes = b"",
    ) -> None:
        self.responses = dict(responses or {})
        self.raise_on = dict(raise_on or {})
        self.padding = padding
        self.writes: list[bytes] = []
        self.queries: list[bytes] = []
        self.open_count = 0
        self.close_count = 0
        self.reset_count = 0
        self._is_open = True

    @property
    def is_open(self) -> bool:
        """Whether the fake connection is open."""
        return self._is_open

    @property
    def written_texts(self) -> list[str]:
        """The written commands as text without their terminator."""
        return [_command_text(command) for command in self.writes]

    @property
    def queried_texts(self) -> list[str]:
        """The queried commands as text without their terminator."""
        return [_command_text(command) for command in self.queries]

    async def open(self) -> None:
        self._is_open = True
        self.open_count += 1

    async def close(self) -> None:
        self._is_open = False
        self.close_count += 1

    async def reset(self) -> None:
        self._require_open()
        self.reset_count += 1

    async def write(self, command: bytes) -> None:
        self._require_open()
        self.writes.append(command)
        text = _command_text(command)
        self._raise_if_configured(text)
        self.handle(text)

    async def query(self, command: bytes, *, timeout: float | None = None) -> bytes:
        self._require_open()
        self.queries.append(command)
        text = _command_text(command)
        self._raise_if_configured(text)
        payload = self.handle(text)
        if payload is None:
            raise UnexpectedResponse(f"fake has no reply for {text!r}")
        raw = payload.encode("ascii") + b"\n" + self.padding
        message, _tail = split_message(raw)
        return message

    def handle(self, text: str) -> str | None:
        """Return the routed payload for one command, or ``None`` when absent."""
        return self.responses.get(text)

    def _require_open(self) -> None:
        if not self._is_open:
            raise TransportClosed("fake transport is not open")

    def _raise_if_configured(self, text: str) -> None:
        failure = self.raise_on.get(text)
        if failure is not None:
            raise failure


def _command_text(command: bytes) -> str:
    return command.decode("ascii").rstrip("\r\n")


_RATE_WORDS = {
    Rate.FAST: "FAST",
    Rate.MEDIUM: "MEDIUM",
    Rate.SLOW: "SLOW",
}
_RATES = {
    "FAST": Rate.FAST,
    "MEDIUM": Rate.MEDIUM,
    "SLOW": Rate.SLOW,
    "F": Rate.FAST,
    "M": Rate.MEDIUM,
    "S": Rate.SLOW,
}
_PARAMETER_FUNCTIONS = {
    parameter.upper(): function for function, parameter in FUNCTION_PARAMETERS.items()
}
_RATE_PARAMETER_FUNCTIONS = {
    parameter.upper(): function for function, parameter in RATE_PARAMETERS.items()
}
_IMPEDANCES = {impedance.value: impedance for impedance in InputImpedance}


class FakeDmmServer(FakeTransport):
    """A stateful fake that answers like a DM3058E.

    The server starts in the ``AGILENT`` command set, so a driver that does not
    send ``CMDSET RIGOL`` first sees every later command rejected, exactly as on
    the real device. ``:FUNC?`` returns the short token, ``:RATE:<f>?`` returns
    the full word, and writing ``10G`` input impedance is accepted while the
    query still answers ``10M``.
    """

    def __init__(
        self,
        *,
        model: str = "DM3058E",
        command_set: str = "AGILENT",
        function: MeasurementFunction = MeasurementFunction.DCV,
        values: Mapping[MeasurementFunction, str] | None = None,
    ) -> None:
        super().__init__(padding=b"\x00\x00\x00\x00")
        self.model = model
        self.command_set = command_set
        self.function = function
        self.values = {MeasurementFunction.DCV: "-1.469016E-03"}
        self.values.update(values or {})
        self.range_indices = {
            item: table[0].index for item, table in RANGES.items() if table
        }
        self.rates = dict.fromkeys(MeasurementFunction, Rate.MEDIUM)
        self.impedance = InputImpedance.MEG10
        self.trigger = "AUTO"
        self.manual = False
        self.errors: deque[tuple[int, str]] = deque()

    def handle(self, text: str) -> str | None:
        """Answer one command from the simulated device state."""
        command = text.strip()
        normalized = (command[1:] if command.startswith(":") else command).upper()

        if normalized == "CMDSET AGILENT":
            self.command_set = "AGILENT"
            return None
        if normalized == "CMDSET RIGOL":
            self.command_set = "RIGOL"
            return None
        if self.command_set != "RIGOL":
            self._push(-110, "Command header error")
            return None

        if normalized == "*IDN?":
            return f"Rigol Technologies,{self.model},DM3R254503429,01.01.00.02.03.01"
        if normalized == "*CLS":
            self.errors.clear()
            return None
        if normalized == "*RST":
            self._reset_state()
            return None
        if normalized == "*OPC?":
            return "1"
        if normalized == "SYST:ERR?":
            return self._pop_error()
        if normalized == "CMDSET?":
            return self.command_set
        if normalized == "TRIG:SOURCE?":
            return self.trigger
        if normalized == "FUNC?":
            return FUNCTION_RESPONSES[self.function]
        if normalized.startswith("FUNC:"):
            self._select_function(normalized[len("FUNC:") :])
            return None
        if normalized in {"MEAS AUTO", "MEAS MANU"}:
            self.manual = normalized == "MEAS MANU"
            return None
        if normalized.startswith("MEAS:VOLT:DC:IMPEDANCE"):
            return self._input_impedance(normalized)
        if normalized.startswith("RATE:"):
            return self._rate(normalized)
        if normalized.endswith("?") and normalized.startswith("MEAS:"):
            return self._measure(normalized)
        if " " in normalized and normalized.startswith("MEAS:"):
            self._select_range(normalized)
            return None

        self._push(-113, "Undefined header; keyword cannot be found")
        return None

    def _select_function(self, parameter: str) -> None:
        function = _PARAMETER_FUNCTIONS.get(parameter)
        if function is None:
            self._push(-113, "Undefined header; keyword cannot be found")
            return
        self.function = function

    def _measure(self, command: str) -> str | None:
        body = command[len("MEAS:") : -1]
        if body.endswith(":RANGE"):
            function = _PARAMETER_FUNCTIONS.get(body[: -len(":RANGE")])
            if function is None:
                self._push(-113, "Undefined header; keyword cannot be found")
                return None
            return str(self.range_indices.get(function, 0))
        function = _PARAMETER_FUNCTIONS.get(body)
        if function is None:
            self._push(-113, "Undefined header; keyword cannot be found")
            return None
        return self.values.get(function, "0.000000E+00")

    def _select_range(self, command: str) -> None:
        head, _, token = command.partition(" ")
        function = _PARAMETER_FUNCTIONS.get(head[len("MEAS:") :])
        table = RANGES.get(function, ()) if function is not None else ()
        if not table:
            self._push(-113, "Undefined header; keyword cannot be found")
            return
        if token == "MIN":
            index = table[0].index
        elif token == "MAX":
            index = table[-1].index
        elif token == "DEF":
            index = table[2].index if len(table) > 2 else table[-1].index
        elif token.isdigit():
            index = int(token)
            if not any(item.index == index for item in table):
                self._push(-222, "Data out of range")
                return
        else:
            self._push(-113, "Undefined header; keyword cannot be found")
            return
        self.range_indices[function] = index

    def _rate(self, command: str) -> str | None:
        head, _, token = command.partition(" ")
        if token:
            function = _RATE_PARAMETER_FUNCTIONS.get(head[len("RATE:") :])
            rate = _RATES.get(token)
            if function is None or rate is None:
                self._push(-113, "Undefined header; keyword cannot be found")
                return None
            self.rates[function] = rate
            return None
        function = _RATE_PARAMETER_FUNCTIONS.get(head[len("RATE:") : -1])
        if function is None:
            self._push(-113, "Undefined header; keyword cannot be found")
            return None
        return _RATE_WORDS[self.rates[function]]

    def _input_impedance(self, command: str) -> str | None:
        if command.endswith("?"):
            return self.impedance.value
        token = command.partition(" ")[2]
        if token not in _IMPEDANCES:
            self._push(-113, "Undefined header; keyword cannot be found")
        return None

    def _reset_state(self) -> None:
        self.function = MeasurementFunction.DCV
        self.range_indices = {
            item: table[0].index for item, table in RANGES.items() if table
        }
        self.rates = dict.fromkeys(MeasurementFunction, Rate.MEDIUM)
        self.trigger = "AUTO"
        self.manual = False
        self.errors.clear()

    def _push(self, code: int, message: str) -> None:
        self.errors.append((code, message))

    def _pop_error(self) -> str:
        if not self.errors:
            return '0,"No error"'
        code, message = self.errors.popleft()
        return f'{code},"{message}"'


_UT8806_RANGE_PARAMETERS = {
    parameter.upper(): function
    for function, parameter in UT8806_RANGE_PARAMETERS.items()
}
_UT8806_FUNCTION_PARAMETERS = {
    parameter.upper(): function
    for function, parameter in UT8806_FUNCTION_PARAMETERS.items()
}
_UT8806_FUNCTION_RESPONSES = {
    function.value.upper(): function for function in MeasurementFunction
}
_UT8806_FUNCTION_RESPONSES["DIOD"] = MeasurementFunction.DIODE


class FakeUt8806Server(FakeTransport):
    """A stateful fake that answers like a UT8806E.

    The server answers the UT8806E SCPI dialect: quoted ``FUNC`` setter and
    ``FUNC?`` response (with the diode token truncated to ``"DIOD"``), full-scale
    range values, ``RANG:AUTO`` booleans, and the ``SYST:ERR:NEXT?`` error
    queue. The bare ``SYST:ERR?`` form is deliberately unanswered, because it
    wedges the real endpoint.
    """

    def __init__(
        self,
        *,
        model: str = "UT8806",
        function: MeasurementFunction = MeasurementFunction.DCV,
        values: Mapping[MeasurementFunction, str] | None = None,
    ) -> None:
        super().__init__(padding=b"\x00\x00\x00\x00")
        self.model = model
        self.function = function
        self.values = {MeasurementFunction.DCV: "+1.04743338E+00"}
        self.values.update(values or {})
        self.full_scales = {
            item: table[0].full_scale for item, table in UT8806_RANGES.items() if table
        }
        self.auto_range = dict.fromkeys(MeasurementFunction, True)
        self.errors: deque[tuple[int, str]] = deque()

    def handle(self, text: str) -> str | None:
        """Answer one command from the simulated device state."""
        command = text.strip()
        normalized = (command[1:] if command.startswith(":") else command).upper()

        if normalized == "*IDN?":
            return f"UNI-T,{self.model},AHM2624330009,SW V0.01.0085"
        if normalized == "*CLS":
            self.errors.clear()
            return None
        if normalized == "*RST":
            self._reset_state()
            return None
        if normalized == "*OPC?":
            return "1"
        if normalized == "SYST:ERR:NEXT?":
            return self._pop_error()
        if normalized == "FUNC?":
            return f'"{self.function.value}"'
        if normalized.startswith("FUNC "):
            self._select_function(normalized[len("FUNC ") :])
            return None
        if normalized.endswith("?") and normalized.startswith("MEAS:"):
            return self._measure(normalized)
        if normalized.endswith(":RANG:AUTO?"):
            return self._auto_range_query(normalized)
        if ":RANG:AUTO " in normalized:
            self._set_auto_range(normalized)
            return None
        if normalized.endswith(":RANG?"):
            return self._range_query(normalized)
        if ":RANG " in normalized:
            self._set_range(normalized)
            return None

        self._push(-113, "Undefined header")
        return None

    def _select_function(self, token: str) -> None:
        parameter = token.strip().strip('"').upper()
        function = _UT8806_FUNCTION_PARAMETERS.get(parameter)
        if function is None:
            self._push(-113, "Undefined header")
            return
        self.function = function

    def _measure(self, command: str) -> str | None:
        body = command[len("MEAS:") : -1]
        function = _UT8806_FUNCTION_PARAMETERS.get(body)
        if function is None:
            self._push(-113, "Undefined header")
            return None
        return self.values.get(function, "+0.00000000E+00")

    def _range_query(self, command: str) -> str | None:
        head = command[: -len(":RANG?")]
        function = _UT8806_RANGE_PARAMETERS.get(head)
        if function is None:
            self._push(-113, "Undefined header")
            return None
        return f"{self.full_scales[function]:+E}"

    def _set_range(self, command: str) -> None:
        head, _, token = command.partition(":RANG ")
        function = _UT8806_RANGE_PARAMETERS.get(head)
        table = UT8806_RANGES.get(function, ()) if function is not None else ()
        if not table:
            self._push(-113, "Undefined header")
            return
        if token == "MIN":
            self.full_scales[function] = table[0].full_scale
        elif token == "MAX":
            self.full_scales[function] = table[-1].full_scale
        elif token == "DEF":
            self.full_scales[function] = (
                table[2].full_scale if len(table) > 2 else table[-1].full_scale
            )
        else:
            try:
                value = float(token)
            except ValueError:
                self._push(-113, "Undefined header")
                return
            if not any(
                abs(item.full_scale - value) <= 1e-6 * abs(item.full_scale)
                for item in table
            ):
                self._push(-222, "Data out of range")
                return
            self.full_scales[function] = value

    def _auto_range_query(self, command: str) -> str | None:
        head = command[: -len(":RANG:AUTO?")]
        function = _UT8806_RANGE_PARAMETERS.get(head)
        if function is None:
            self._push(-113, "Undefined header")
            return None
        return "1" if self.auto_range[function] else "0"

    def _set_auto_range(self, command: str) -> None:
        head, _, token = command.partition(":RANG:AUTO ")
        function = _UT8806_RANGE_PARAMETERS.get(head)
        if function is None:
            self._push(-113, "Undefined header")
            return
        self.auto_range[function] = token in {"ON", "1"}

    def _reset_state(self) -> None:
        self.function = MeasurementFunction.DCV
        self.full_scales = {
            item: table[0].full_scale for item, table in UT8806_RANGES.items() if table
        }
        self.auto_range = dict.fromkeys(MeasurementFunction, True)
        self.errors.clear()

    def _push(self, code: int, message: str) -> None:
        self.errors.append((code, message))

    def _pop_error(self) -> str:
        if not self.errors:
            return '0,"No error"'
        code, message = self.errors.popleft()
        return f'{code},"{message}"'
