"""Start, stop, or inspect only the project-local PostgreSQL cluster."""
import argparse
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parent.parent
# The cluster lives in .postgres/ at the repository root (gitignored).
CLUSTER = ROOT / '.postgres'
BIN = Path('/opt/homebrew/opt/postgresql@17/bin')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['start', 'stop', 'status'])
    action = parser.parse_args().action
    data = CLUSTER / 'data'
    status = subprocess.run([str(BIN/'pg_ctl'), '-D', str(data), 'status'], capture_output=True, text=True)
    if action == 'status':
        print(status.stdout or status.stderr)
        return
    if action == 'start' and status.returncode == 0:
        print('Project PostgreSQL is already running.')
        return
    if action == 'stop' and status.returncode != 0:
        print('Project PostgreSQL is already stopped.')
        return
    command = [str(BIN/'pg_ctl'), '-D', str(data), '-w', '-t', '30']
    if action == 'start':
        command += ['-l', str(CLUSTER/'server.log'), 'start']
    else:
        command += ['-m', 'fast', 'stop']
    subprocess.run(command, check=True)


if __name__ == '__main__':
    main()
