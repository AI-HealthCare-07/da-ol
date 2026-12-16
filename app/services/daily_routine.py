"""생활 일과 계산 (REQ-USER-013, 명세 4-10). DB를 쓰지 않는 순수 함수만 둡니다."""

from dataclasses import dataclass
from datetime import time

__all__ = ["DEFAULT_ROUTINE", "Routine"]


@dataclass(frozen=True)
class Routine:
    """하루 일과. 1차는 기본 일과 하나만 씁니다(회원 일과는 2차, REQ-MED-011)."""

    wake: time = time(7, 0)
    breakfast: time = time(8, 0)
    lunch: time = time(12, 30)
    dinner: time = time(18, 30)
    bedtime: time = time(23, 0)

    def meal_time(self, meal: str) -> time:
        return {"breakfast": self.breakfast, "lunch": self.lunch, "dinner": self.dinner}[meal]


DEFAULT_ROUTINE = Routine()
