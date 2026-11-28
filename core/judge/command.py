"""Build MiniZinc argv from a RunProfile (DESIGN 4A).

Arguments are produced only from typed profile fields, as a list (never a shell string), so no
path-taking option (-I, --stdlib-dir, -o, --fzn, --param-file, ...) can ever appear.
"""
import re
import shlex
from dataclasses import dataclass

from django.conf import settings

SOLVER_RE = re.compile(r'^[A-Za-z0-9_.-]+$')


@dataclass(frozen=True)
class RunSpec:
    solver: str
    time_limit_ms: int
    threads: int = 1
    seed: int | None = None
    free_search: bool = False
    opt_level: int | None = None
    statistics: bool = False
    memory_mb: int | None = None

    def solver_args(self):
        if not SOLVER_RE.match(self.solver) or self.solver.endswith('.msc'):
            raise ValueError(f'invalid solver id: {self.solver!r}')
        args = ['--solver', self.solver, '--time-limit', str(int(self.time_limit_ms))]
        if self.threads and self.threads > 1:
            args += ['-p', str(int(self.threads))]
        if self.seed is not None:
            args += ['-r', str(int(self.seed))]
        if self.free_search:
            args.append('-f')
        if self.opt_level is not None:
            args.append(f'-O{int(self.opt_level)}')
        if self.statistics:
            args.append('--statistics')
        return args


def spec_for(problem, testcase=None):
    """System default → week profile → problem profile → test override."""
    p = problem.effective_profile()
    spec = RunSpec(
        solver=p.solver if p else settings.JUDGE_DEFAULT_SOLVER,
        time_limit_ms=p.time_limit_ms if p else settings.JUDGE_DEFAULT_TIME_LIMIT_MS,
        threads=p.threads if p else 1,
        seed=p.seed if p else None,
        free_search=p.free_search if p else False,
        opt_level=p.opt_level if p else None,
        statistics=p.statistics if p else False,
        memory_mb=p.memory_mb if p else None,
    )
    if testcase is not None and testcase.time_limit_ms:
        spec = RunSpec(**{**spec.__dict__, 'time_limit_ms': testcase.time_limit_ms})
    return spec


def display_command(problem, testcase=None):
    """The command students can run themselves (internal options such as --output-mode are omitted)."""
    spec = spec_for(problem, testcase)
    argv = ['minizinc', *spec.solver_args(), problem.required_filename]
    if testcase is not None and testcase.data_filename:
        argv.append(testcase.data_filename)
    return shlex.join(argv)


def judge_argv(spec, model_name, data_name=None):
    argv = ['minizinc', *spec.solver_args(), '--output-mode', 'json', '--json-stream', model_name]
    if data_name:
        argv.append(data_name)
    return argv
