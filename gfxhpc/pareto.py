"""Dominance and non-dominated sorting for minimized objectives."""


def dominates(left: dict, right: dict, objectives: tuple[str, ...]) -> bool:
    return all(left[key] <= right[key] for key in objectives) and any(
        left[key] < right[key] for key in objectives
    )


def front(rows: list[dict], objectives: tuple[str, ...]) -> list[dict]:
    return [row for row in rows if not any(dominates(other, row, objectives) for other in rows)]
