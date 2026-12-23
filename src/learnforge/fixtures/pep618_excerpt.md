# PEP 618 · Add Optional Length-Checking To zip

Source: [PEP 618, Specification](https://peps.python.org/pep-0618/#specification), Brandt Bucher.

> This error will occur at the point when iteration would normally stop today.

PEP 618 adds an opt-in length check to `zip`. In strict mode, iterables of differing lengths cause a `ValueError` during consumption. The default behavior of `zip` remains compatible.

The motivation also discusses equal-size grouping, where an incomplete final group can matter to the caller. The pilot asks whether the same opt-in design can be adapted to a repository's list-based batch iterator. The repository's existing default behavior is determined from its code and tests.
