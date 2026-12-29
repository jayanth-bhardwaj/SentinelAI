"""Never publish the offsite marker before verified remote readback."""

import gzip
import hashlib
import subprocess
from pathlib import Path


def test_snapshot_marker(tmp_path):
    archive = tmp_path / "snapshot.sql.gz"
    archive.write_bytes(gzip.compress(b"SELECT 1;"))
    checksum = hashlib.sha256(archive.read_bytes()).hexdigest()
    (tmp_path / "snapshot.sql.gz.sha256").write_text(checksum)
    for name in ("repo", "password"):
        (tmp_path / name).touch(mode=0o600)
    marker = tmp_path / "marker"
    cli = tmp_path / "restic"
    cli.write_text("""#!/bin/bash
case "$2" in
backup) cat >/dev/null; echo '{"message_type":"summary","snapshot_id":"abc01234"}';;
dump) [[ $3 == abc01234 && $4 == /data.sql.gz ]] && cat "$REMOTE";;
*) exit 1;;
esac
""")
    cli.chmod(0o700)

    def run(remote):
        return subprocess.run(
            ["bash", "deploy/offsite.sh", str(archive)],
            env={
                "PATH": f"{tmp_path}:/usr/bin:/bin",
                "REMOTE": str(remote),
                "RESTIC_REPOSITORY_FILE": str(tmp_path / "repo"),
                "RESTIC_PASSWORD_FILE": str(tmp_path / "password"),
                "SENTINEL_OFFSITE_STATUS": str(marker),
            },
            cwd=Path(__file__).resolve().parents[2],
            check=False,
            capture_output=True,
        ).returncode

    assert run(tmp_path / "repo") != 0 and not marker.exists()
    assert run(archive) == 0
    assert int(marker.read_text()) == int(archive.stat().st_mtime)
    (tmp_path / "password").chmod(0o644)
    assert run(archive) != 0
