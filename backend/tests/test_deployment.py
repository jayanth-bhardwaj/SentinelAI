"""Exercise release ordering and failure recovery without a Docker host."""

import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FIRST = "registry.local/sentinel@sha256:" + "a" * 64
SECOND = "registry.local/sentinel@sha256:" + "b" * 64
SERVER = "aa012345-1111-2222-3333-123456789012"
HEAD = "d4a8b236f015"
PREVIOUS = "cc71da6e3a09"


@pytest.fixture
def host(tmp_path):
    # Stub only host programs. The release, disk and archive scripts are real.
    commands = {
        "docker": """
case " $* " in
  *" config --images "*) echo caddy:test ;;
  *" backend.release plan "*)
    if [[ $* == *" api "* && $MISMATCH ]]; then exit 1; fi
    echo "$SERVER sentinel $CURRENT $HEAD" ;;
  *" backend.release apply "*) [[ -z $FAIL_APPLY ]] ;;
  *" up "*) [[ $SENTINEL_IMAGE != "$UNHEALTHY" ]] ;;
esac
""",
        "curl": """echo '{"status":"ready"}'""",
        "df": """echo "test 1 1 ${SPACE:-9999999} 1% /" """,
        "mysql": """echo "$SERVER ${BACKUP_DB:-sentinel} $CURRENT" """,
        "mysqldump": """[[ -z $FAIL_DUMP ]] && echo "SELECT 1;" """,
    }
    for program, body in commands.items():
        path = tmp_path / program
        path.write_text(
            '#!/bin/bash\necho "${0##*/} $SENTINEL_IMAGE $*" >> "$LOG"\n' + body
        )
        path.chmod(0o700)
    config = tmp_path / "client.cnf"
    config.touch(mode=0o600)
    log = tmp_path / "log"

    def run(*args, **options):
        log.write_text("")
        result = subprocess.run(
            ["bash", "deploy/release.sh", *args],
            env=dict(
                PATH=f"{tmp_path}:/usr/bin:/bin",
                LOG=str(log),
                SERVER=SERVER,
                CURRENT=options.pop("CURRENT", HEAD),
                HEAD=options.pop("TARGET", HEAD),
                SENTINEL_CONFIG=str(tmp_path),
                SENTINEL_STATE=str(tmp_path / "state"),
                SENTINEL_DOMAIN="monitor.example.org",
                SENTINEL_DOCKER_STORAGE=str(tmp_path),
                SENTINEL_MYSQL_CONFIG=str(config),
                **options,
            ),
            cwd=ROOT,
            capture_output=True,
            check=False,
            text=True,
        )
        return result.returncode, log.read_text(), result.stderr

    return run


@pytest.mark.parametrize(
    "opts", [{"SPACE": "1"}, {"MISMATCH": "yes"}, {"BACKUP_DB": "other"}]
)
def test_preflight_preserves_services(host, opts):
    code, log, _ = host("deploy", FIRST, CURRENT=PREVIOUS, **opts)
    assert code and " stop " not in log and " apply " not in log


def test_backup_before_upgrade(host):
    code, log, _ = host("deploy", FIRST, CURRENT=PREVIOUS, FAIL_DUMP="yes")
    assert code and "mysqldump " in log and " apply " not in log
    code, log, errors = host("deploy", FIRST, CURRENT=PREVIOUS)
    assert code == 0, errors
    assert (
        log.index(" stop ")
        < log.index("mysqldump ")
        < log.index(" apply ")
        < log.index(" up ")
    )


def test_release_state_and_rollback(host, tmp_path):
    assert host("deploy", "registry.local/sentinel:latest")[0]
    assert host("deploy", FIRST, CURRENT="empty")[0] == 0
    state = tmp_path / "state/releases"
    code, log, errors = host("deploy", SECOND, UNHEALTHY=SECOND)
    assert code and "Previous application restored" in errors
    assert log.count(" up ") == 2 and SECOND not in state.read_text()
    assert host("deploy", SECOND)[0] == 0
    assert host("rollback")[0] == 0
    assert state.read_text().splitlines()[0].endswith(FIRST)


def test_failed_migration_and_cross_schema_rollback(host):
    code, log, errors = host("deploy", SECOND, CURRENT=PREVIOUS, FAIL_APPLY="yes")
    assert code and "manual recovery" in errors and " up " not in log
    assert host("deploy", FIRST, CURRENT=PREVIOUS, TARGET=PREVIOUS)[0] == 0
    assert host("deploy", SECOND, CURRENT=PREVIOUS)[0] == 0
    code, log, _ = host("rollback")
    assert code and " stop " not in log
