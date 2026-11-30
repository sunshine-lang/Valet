"""Fixed local fixtures for the browser acceptance run; no network access."""
import os
import sys
import time
from pathlib import Path

mode = sys.argv[1]
if mode == 'reject':
    Path('command-must-not-run.txt').write_text('EXECUTED')
    print('UNEXPECTED_EXECUTION', flush=True)
elif mode == 'background':
    print('READY-20261022', flush=True)
    value = input()
    print('ECHO:' + value, flush=True)
    print('STDERR-20261022', file=sys.stderr, flush=True)
elif mode == 'nonzero':
    print('BEFORE_EXIT', flush=True)
    print('EXPECTED_ERROR', file=sys.stderr, flush=True)
    sys.exit(7)
elif mode in {'timeout', 'cancel', 'cleanup', 'terminate'}:
    Path(mode + '.pid').write_text(str(os.getpid()))
    print(mode.upper() + '_READY', flush=True)
    time.sleep(120)
    Path(mode + '-must-not-finish.txt').write_text('UNEXPECTED_COMPLETION')
else:
    raise ValueError(mode)
