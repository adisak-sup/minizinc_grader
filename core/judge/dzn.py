"""Turn MiniZinc JSON output values into .dzn text for the checker.

We generate the .dzn ourselves from parsed values: nothing the student's model prints is copied
verbatim, so the checker only ever sees numbers, booleans, sets and enum identifiers.
"""
import math
import re

IDENT_RE = re.compile(r'^[A-Za-z][A-Za-z0-9_]*$')
MAX_SET_EXPANSION = 100_000


class DznError(ValueError):
    pass


def scalar(v):
    if isinstance(v, bool):
        return 'true' if v else 'false'
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if not math.isfinite(v):
            raise DznError('non-finite float')
        s = repr(v)
        return s if any(c in s for c in '.eE') else s + '.0'
    if isinstance(v, dict) and set(v) == {'set'}:
        return set_literal(v['set'])
    if isinstance(v, dict) and set(v) == {'e'} and isinstance(v['e'], str) and IDENT_RE.match(v['e']):
        return v['e']
    raise DznError(f'unsupported value {str(v)[:40]!r}')


def set_literal(items):
    elems = []
    for it in items:
        if isinstance(it, list) and len(it) == 2 and all(isinstance(x, int) and not isinstance(x, bool) for x in it):
            lo, hi = it
            if hi - lo > MAX_SET_EXPANSION:
                raise DznError('set range too large')
            elems.extend(range(lo, hi + 1))
        else:
            elems.append(scalar(it) if not isinstance(it, int) or isinstance(it, bool) else it)
    return '{' + ','.join(str(e) for e in elems) + '}'


def shape(v):
    dims = []
    while isinstance(v, list):
        dims.append(len(v))
        if not v:
            break
        v = v[0]
    return dims


def flatten(v, dims):
    if len(dims) == 1:
        if len(v) != dims[0] or any(isinstance(x, list) for x in v):
            raise DznError('ragged array')
        return v
    if len(v) != dims[0]:
        raise DznError('ragged array')
    out = []
    for row in v:
        if not isinstance(row, list):
            raise DznError('ragged array')
        out.extend(flatten(row, dims[1:]))
    return out


def value(v):
    if not isinstance(v, list):
        return scalar(v)
    dims = shape(v)
    flat = [scalar(x) for x in flatten(v, dims)] if dims[-1] else []
    body = '[' + ', '.join(flat) + ']'
    if len(dims) == 1:
        return body
    if len(dims) > 6:
        raise DznError('array has too many dimensions')
    ranges = ', '.join(f'1..{d}' for d in dims)
    return f'array{len(dims)}d({ranges}, {body})'


def solution_dzn(solution, names):
    """Return (dzn_text, missing_names). Only the variables in `names` are written."""
    missing = [n for n in names if n not in solution]
    lines = []
    for n in names:
        if n in solution:
            if not IDENT_RE.match(n):
                raise DznError(f'bad variable name {n!r}')
            lines.append(f'{n} = {value(solution[n])};')
    return '\n'.join(lines) + '\n', missing
