"""``vibe-trading update`` is disabled on this source fork."""

from cli.commands import update as update_mod


def test_pypi_update_is_disabled(capsys) -> None:
    assert update_mod.cmd_update() == update_mod.EXIT_FAILED
    out = capsys.readouterr().out
    assert "disabled" in out.lower()
    assert "lockfile" in out.lower()
