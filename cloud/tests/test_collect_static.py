"""cloud/scripts/collect_static.py: gathers every static file into one versioned upload folder."""
import re

from cloud.scripts import collect_static


def test_collect_lays_files_out_like_the_urls(tmp_path):
    out = tmp_path / "static"
    version, count = collect_static.collect(out)
    root = out / version
    assert (root / "css" / "base.css").is_file()
    assert (root / "features" / "funds" / "funds.js").is_file()
    assert (root / "features" / "stocks" / "stock-chart.js").is_file()
    assert count == sum(1 for p in root.rglob("*") if p.is_file())
    bundle = (root / "css" / "core.css").read_text()               # the core CSS, in one file
    assert not re.search(r"^@import", bundle, re.M) and ".btn" in bundle
    (root / "stale.txt").write_text("old")                         # a re-run replaces its folder
    collect_static.collect(out)
    assert not (root / "stale.txt").exists()


def test_a_change_makes_a_new_version(tmp_path):
    fe = tmp_path / "frontend"
    (fe / "core" / "static").mkdir(parents=True)
    (fe / "core" / "static" / "a.css").write_text("a")
    (fe / "features" / "plain" / "templates").mkdir(parents=True)  # no static folder: skipped
    first, count = collect_static.collect(tmp_path / "out", frontend=fe)
    assert count == 1 and not (tmp_path / "out" / first / "features").exists()
    (fe / "core" / "static" / "a.css").write_text("b")
    second, _ = collect_static.collect(tmp_path / "out", frontend=fe)
    assert second != first and (tmp_path / "out" / first).is_dir()   # old pages keep their files


def test_main_prints_the_version(tmp_path, capsys, monkeypatch):
    collect_static.main([str(tmp_path / "out")])
    assert "Collected" in capsys.readouterr().out
    monkeypatch.setattr(collect_static, "DEFAULT_OUT", tmp_path / "default")
    monkeypatch.setattr(collect_static.sys, "argv", ["collect_static.py"])
    monkeypatch.setattr(collect_static, "collect", lambda out: ("abc123", 0))
    collect_static.main()
    assert str(tmp_path / "default" / "abc123") in capsys.readouterr().out
