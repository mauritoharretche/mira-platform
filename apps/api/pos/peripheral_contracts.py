"""Transport-independent simulated peripheral inputs. No device transport executes here."""
from dataclasses import dataclass
from enum import Enum
from typing import Protocol
from decimal import Decimal
from datetime import datetime
from uuid import UUID
from catalog.calculations import MassMeasurement

FRESH_SECONDS = 120
FUTURE_SECONDS = 5
SUPPORTED_RESOLUTION_MG = frozenset(n * 10**p for p in range(7) for n in (1, 2, 5) if n * 10**p <= 1_000_000)


class DeviceKind(str, Enum):
    SCANNER = "SCANNER"
    SCALE = "SCALE"
    PRINTER = "PRINTER"
    DRAWER = "DRAWER"


@dataclass(frozen=True)
class AdapterOutcome:
    state: str
    provenance: str = "SIMULATED"
    physically_verified: bool = False


class OutputAdapter(Protocol):
    def submit(self, *, command: str, scenario: str) -> AdapterOutcome: ...


class DeterministicSimulator:
    """A bounded test adapter, never an OS, USB, serial or network command."""
    def submit(self, *, command: str, scenario: str) -> AdapterOutcome:
        if command not in {"PRINT", "DRAWER"} or scenario not in {"SUCCESS", "FAILED", "UNKNOWN"}:
            raise ValueError("Allowlisted simulated action/outcome required")
        return AdapterOutcome({"SUCCESS": "CONFIRMED", "FAILED": "FAILED", "UNKNOWN": "UNKNOWN"}[scenario])


@dataclass(frozen=True)
class CapturedMeasurement(MassMeasurement):
    capture_id: UUID | None = None


def validate_fresh(measurement: MassMeasurement, now: datetime):
    measurement.validate()
    if measurement.net <= 0:
        raise ValueError("Positive sale mass required")
    resolution_mg = measurement.resolution * (1000 if measurement.unit.value == "G" else 1_000_000)
    if resolution_mg not in SUPPORTED_RESOLUTION_MG:
        raise ValueError("Unsupported technical resolution; no legal accuracy claim")
    age = (now - measurement.measured_at).total_seconds()
    if not -FUTURE_SECONDS <= age <= FRESH_SECONDS:
        raise ValueError("Measurement expired or timestamp outside tolerance; explicitly recapture")
    return measurement


@dataclass(frozen=True)
class BarcodeFrame:
    event_id: UUID
    code: str
    source: str = 'KEYBOARD_WEDGE'

    def validate(self):
        from uuid import UUID
        if not isinstance(self.event_id,UUID) or not isinstance(self.code,str) or not self.code or len(self.code)>255 or not self.code.isprintable() or self.source!='KEYBOARD_WEDGE':
            raise ValueError('Bounded explicitly terminated keyboard frame required')
        return self


class BarcodeReader(Protocol):
    def terminate(self, *, event_id: UUID, buffer: str, terminator: str) -> BarcodeFrame: ...


class KeyboardWedgeAdapter:
    def terminate(self, *, event_id, buffer, terminator):
        if terminator not in {'\r','\n'} or not isinstance(buffer,str) or len(buffer)>256 or not buffer.endswith(terminator):
            raise ValueError('Configured termination required, without speed heuristics')
        return BarcodeFrame(event_id,buffer[:-1]).validate()


@dataclass(frozen=True)
class ScaleObservation:
    measurement: MassMeasurement
    device_id: UUID
    generation: int
    stable: bool
    validity: str = 'VALID'
    provenance: str = 'SIMULATED'

    def validate(self, now):
        from uuid import UUID
        if self.measurement.source!='device' or not isinstance(self.device_id,UUID) or type(self.generation) is not int or self.generation<1 or self.stable is not True or self.validity!='VALID' or self.provenance!='SIMULATED':
            raise ValueError('Explicit stable simulated scale observation required')
        validate_fresh(self.measurement,now)
        return self


class WeighingDevice(Protocol):
    def capture(self, *, measurement: MassMeasurement, device_id: UUID, generation: int, stable: bool, now: datetime) -> ScaleObservation: ...


class SimulatedScale:
    def capture(self, *, measurement, device_id, generation, stable, now):
        return ScaleObservation(measurement,device_id,generation,stable).validate(now)


class ReceiptPrinter(Protocol):
    def submit(self, *, scenario: str) -> AdapterOutcome: ...


class CashDrawer(Protocol):
    def submit(self, *, scenario: str) -> AdapterOutcome: ...


class SimulatedPrinter:
    def submit(self, *, scenario):return DeterministicSimulator().submit(command='PRINT',scenario=scenario)


class SimulatedDrawer:
    def submit(self, *, scenario):return DeterministicSimulator().submit(command='DRAWER',scenario=scenario)
