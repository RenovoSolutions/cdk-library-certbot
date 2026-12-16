"""Check the same lock enforcement used by the Lambda bundle."""

from pathlib import Path
import shutil
import subprocess
import sys

UV = shutil.which("uv")


def test_stale_lock_fails(tmp_path):
    root = Path(__file__).parents[1]
    shutil.copy(root / "uv.lock", tmp_path)
    project = (root / "pyproject.toml").read_text().split("dependencies =")[0]
    (tmp_path / "pyproject.toml").write_text(project)
    result = subprocess.run(
        [UV, "--no-cache", "export", "--locked", "--offline", "--python", sys.executable],
        cwd=tmp_path, text=True, capture_output=True,
    )
    assert result.returncode != 0
    assert "--locked" in result.stderr
