"""In-process safe operational metrics counters (no raw content or PII labels)."""
from __future__ import annotations

from collections import Counter
from threading import Lock


class MetricsRegistry:
    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()

    def inc(self, metric_name: str, value: int = 1, **labels: str) -> None:
        key = (metric_name, tuple(sorted((k, str(v)) for k, v in labels.items())))
        with self._lock:
            self._counters[key] += value

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            out: dict[str, int] = {}
            for (name, labels), val in self._counters.items():
                if labels:
                    lbl = ",".join(f"{k}={v}" for k, v in labels)
                    out[f"{name}{{{lbl}}}"] = val
                else:
                    out[name] = val
            return out

    def render_prometheus(self) -> str:
        """Render counters in Prometheus text exposition format (0.0.4)."""
        lines: list[str] = []
        emitted_types: set[str] = set()
        with self._lock:
            items = sorted(self._counters.items(), key=lambda kv: kv[0])
        for (name, labels), val in items:
            safe_name = f"ekp_{name}"
            if safe_name not in emitted_types:
                lines.append(f"# TYPE {safe_name} counter")
                emitted_types.add(safe_name)
            if labels:
                lbl = ",".join(f'{k}="{v}"' for k, v in labels)
                lines.append(f"{safe_name}{{{lbl}}} {val}")
            else:
                lines.append(f"{safe_name} {val}")
        return ("\n".join(lines) + "\n") if lines else "# EKP metrics initialized\n"


metrics = MetricsRegistry()
