"""Calibração da altura dos ombros (persistida em JSON)."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Optional


@dataclass
class Calibration:
    """Altura média dos ombros, em coordenadas normalizadas da imagem (0 = topo, 1 = base)."""

    sitting_y: Optional[float] = None
    standing_y: Optional[float] = None

    def gap(self) -> float:
        if self.sitting_y is None or self.standing_y is None:
            return 0.0
        return self.sitting_y - self.standing_y

    def is_complete(self, min_gap: float = 0.0) -> bool:
        return (
            self.sitting_y is not None
            and self.standing_y is not None
            and abs(self.gap()) >= min_gap
            and self.gap() != 0
        )

    def threshold(self) -> Optional[float]:
        if self.sitting_y is None or self.standing_y is None:
            return None
        return (self.sitting_y + self.standing_y) / 2.0

    # ---------- persistência ----------

    def save(self, path: str | Path) -> None:
        path = Path(path)
        path.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls, path: str | Path) -> "Calibration":
        path = Path(path)
        if not path.exists():
            return cls()
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            return cls(
                sitting_y=_opt_float(data.get("sitting_y")),
                standing_y=_opt_float(data.get("standing_y")),
            )
        except (ValueError, TypeError, AttributeError):
            # arquivo corrompido: começa sem calibração em vez de travar
            return cls()


def _opt_float(v) -> Optional[float]:
    return None if v is None else float(v)
