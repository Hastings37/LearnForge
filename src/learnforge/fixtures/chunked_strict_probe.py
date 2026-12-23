"""Operator-owned probes for a historical more-itertools replay."""

import json
import sys
from inspect import signature
from pathlib import Path

sys.path.insert(0, str(Path.cwd()))


def main() -> None:
    import more_itertools

    origin = Path(more_itertools.__file__).resolve()
    if origin != Path.cwd().resolve() / "more_itertools" / "__init__.py":
        raise RuntimeError("Probe must import the current checkout")

    chunked = more_itertools.chunked
    case = sys.argv[1]
    if case == "strict_incomplete_tail":
        if "strict" not in signature(chunked).parameters:
            passed = False
        else:
            batches = iter(chunked(iter(range(5)), 3, strict=True))
            prefix = next(batches, None)
            try:
                next(batches, None)
            except ValueError:
                passed = prefix == [0, 1, 2]
            else:
                passed = False
    elif case == "strict_complete_and_empty":
        passed = (
            "strict" in signature(chunked).parameters
            and list(chunked(iter(range(6)), 3, strict=True)) == [[0, 1, 2], [3, 4, 5]]
            and list(chunked(iter(()), 3, strict=True)) == []
        )
    elif case == "default_lists_and_laziness":
        consumed = []

        def numbers():
            for item in range(5):
                consumed.append(item)
                yield item

        batches = iter(chunked(numbers(), 3))
        started_lazy = not consumed
        first = next(batches, None)
        first_batch_consumption = consumed.copy()
        passed = (
            started_lazy
            and first == [0, 1, 2]
            and first_batch_consumption == [0, 1, 2]
            and list(batches) == [[3, 4]]
            and list(chunked([], 3)) == []
        )
    else:
        raise ValueError(f"Unknown probe {case}")
    print(json.dumps({"passed": passed, "metrics": {}}))
