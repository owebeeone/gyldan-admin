import json
import signal
import subprocess
import sys

import pytest


@pytest.mark.parametrize(
    "interrupt",
    [signal.SIGINT, signal.SIGBREAK if sys.platform == "win32" else signal.SIGQUIT],
)
def test_cli_interrupt_saves_layout_and_exits(tmp_path, interrupt):
    state = tmp_path / "desktop.json"
    script = """
import signal
import sys

from PySide6.QtCore import QTimer
from gyldan_admin import main as cli

build = cli.build

def build_and_interrupt(*args):
    desktop = build(*args)
    QTimer.singleShot(0, lambda: signal.raise_signal(int(sys.argv[1])))
    return desktop

cli.build = build_and_interrupt
sys.exit(cli.main(["--state", sys.argv[2]]))
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(int(interrupt)), str(state)],
        capture_output=True,
        text=True,
        timeout=15,
    )

    assert result.returncode == 128 + interrupt, result.stderr
    document = json.loads(state.read_text(encoding="utf-8"))
    assert [tab["tool"] for tab in document["tabs"]] == ["catalog"]
