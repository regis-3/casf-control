from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Type, TypeVar
from models import BinaryManifest, TickCompletedEvent
from ops import DEFAULT_OPS, OpContext, OpRegistry

E = TypeVar("E")


class EventBus:
    def __init__(self) -> None:
        self._subs: Dict[Type[Any], List[Callable[[Any], None]]] = defaultdict(list)

    def subscribe(self, event_type: Type[E], handler: Callable[[E], None]) -> Callable[[], None]:
        self._subs[event_type].append(handler)
        return lambda: self._subs[event_type].remove(handler)

    def publish(self, event: Any) -> None:
        for handler in self._subs.get(type(event), ()):
            handler(event)


@dataclass
class ProxyPort:
    read: Optional[Callable[[], float]] = None
    write: Optional[Callable[[float], None]] = None


class ControlEngine:
    def __init__(
        self,
        manifest: BinaryManifest,
        proxies: Optional[Dict[str, ProxyPort]] = None,
        ops: OpRegistry = DEFAULT_OPS,
    ) -> None:
        self.manifest = manifest
        self.ops = ops
        self.events = EventBus()
        self.pool: List[float] = [0.0] * manifest.pool_size
        self._states: List[Dict[str, float]] = [{} for _ in manifest.instructions]
        self._port_age: List[int] = [0] * len(manifest.in_ports)

        proxies = proxies or {}
        self._in_proxies = [
            proxies.get(p.remote_pin) or proxies.get(p.local_pin) or ProxyPort()
            for p in manifest.in_ports
        ]
        self._out_proxies = [
            proxies.get(p.local_pin) or proxies.get(p.remote_pin) or ProxyPort()
            for p in manifest.out_ports
        ]
        self.tick_count: int = 0

    def tick(self) -> Dict[str, float]:
        for idx, (port, proxy) in enumerate(zip(self.manifest.in_ports, self._in_proxies)):
            if proxy.read is not None:
                val = proxy.read()
                if val is not None:
                    self.pool[port.slot_idx] = val
                    self._port_age[idx] = 0
                else:
                    self._port_age[idx] += 1
                    if port.sync_policy == "async_watchdog" and port.watchdog_ticks and self._port_age[idx] > port.watchdog_ticks:
                        if port.fallback_mode == "zero":
                            self.pool[port.slot_idx] = 0.0

        for inst in self.manifest.instructions:
            kernel = self.ops.get(inst.op_type)
            in_vals = [self.pool[s] for s in inst.in_slots]
            ctx = OpContext(
                dt=self.manifest.dt,
                tick=self.tick_count,
                node_path=inst.node_path,
                params=inst.params,
                state=self._states[inst.pc],
                emit_event=self.events.publish,
            )
            self.pool[inst.out_slot] = kernel(in_vals, ctx)

        outputs: Dict[str, float] = {}
        for port, proxy in zip(self.manifest.out_ports, self._out_proxies):
            val = self.pool[port.slot_idx]
            if proxy.write is not None:
                proxy.write(val)
            outputs[port.local_pin] = val

        self.events.publish(TickCompletedEvent(
            tick=self.tick_count,
            domain=self.manifest.target_domain,
            outputs=outputs,
            pool_snapshot=tuple(self.pool),
        ))
        self.tick_count += 1
        return outputs


class MultiRateScheduler:
    def __init__(
        self,
        manifests: List[BinaryManifest],
        hw_proxies: Dict[str, ProxyPort],
        constants: Optional[Dict[str, float]] = None,
    ) -> None:
        self.zoh_bus: Dict[str, float] = dict(constants or {})
        self.engines: Dict[str, ControlEngine] = {}
        self.base_hz = max(m.tick_rate_hz for m in manifests)
        self.master_tick = 0

        for m in manifests:
            merged = dict(hw_proxies)
            for p in m.in_ports:
                if p.remote_pin not in merged:
                    key = p.remote_pin
                    merged[key] = ProxyPort(read=lambda k=key: self.zoh_bus.get(k, 0.0))
            for p in m.out_ports:
                if p.local_pin not in merged and p.remote_pin not in merged:
                    key = p.local_pin
                    merged[key] = ProxyPort(write=lambda v, k=key: self.zoh_bus.update({k: v}))
            self.engines[m.target_domain] = ControlEngine(m, proxies=merged)

    def step_base_tick(self) -> List[str]:
        executed: List[str] = []
        ordered = sorted(self.engines.values(), key=lambda e: e.manifest.tick_rate_hz)
        for eng in ordered:
            divider = self.base_hz // eng.manifest.tick_rate_hz
            if self.master_tick % divider == 0:
                eng.tick()
                executed.append(eng.manifest.target_domain)
        self.master_tick += 1
        return executed


class TaskWatcher:
    """Автоматичний збирач телеметрії з усіх доменів планувальника."""
    def __init__(self, scheduler: MultiRateScheduler) -> None:
        self.latest: Dict[str, float] = {}
        self.history: List[Dict[str, float]] = []

        for dom_name, eng in scheduler.engines.items():
            if eng.manifest.watches:
                eng.events.subscribe(
                    TickCompletedEvent,
                    lambda evt, probes=eng.manifest.watches: self._capture(evt, probes),
                )

    def _capture(self, event: TickCompletedEvent, probes: Dict[str, int]) -> None:
        for label, slot in probes.items():
            self.latest[label] = round(event.pool_snapshot[slot], 4)
        self.history.append({"master_tick": float(event.tick), **self.latest})