"""cf_config.read_yaml: settings files parsed once and again only when they change; callers get their own copy."""
import os

import cf_config


def test_read_yaml_caches_and_sees_changes(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("a: 1\nb: {c: [1, 2]}\n")
    first = cf_config.read_yaml(p)
    assert first == {"a": 1, "b": {"c": [1, 2]}}
    first["b"]["c"].append(3)  # a caller changing its result does not change the cache
    assert cf_config.read_yaml(p) == {"a": 1, "b": {"c": [1, 2]}}
    st = p.stat()
    p.write_text("a: 2\nb: {c: [1, 2]}\n")
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert cf_config.read_yaml(p)["a"] == 2


def test_read_yaml_sees_a_replaced_file(tmp_path):
    p = tmp_path / "s.yaml"
    p.write_text("x: old\n")
    assert cf_config.read_yaml(p) == {"x": "old"}
    tmp = tmp_path / "new.yaml"
    tmp.write_text("x: new\n")
    os.replace(tmp, p)  # as save_local does
    assert cf_config.read_yaml(p) == {"x": "new"}


def test_machine_profile_light_sits_between_defaults_and_local(tmp_path, monkeypatch):
    local = tmp_path / "local.yaml"
    monkeypatch.setenv("FAROCAST_CONFIG", str(local))
    local.write_text("machine_profile: light\n")
    c = cf_config.load_raw()
    assert c["llm"]["this_machine"] is False and c["jobs"]["one_at_a_time"] is True
    assert c["browser"]["idle_stop_minutes"] == 3 and c["files"]["thumb_px"] == 320
    local.write_text("machine_profile: light\nbrowser: {idle_stop_minutes: 20}\n")  # a value of your own still wins
    assert cf_config.load_raw()["browser"]["idle_stop_minutes"] == 20
    local.write_text("{}\n")
    c = cf_config.load_raw()
    assert c["machine_profile"] == "standard" and c["browser"]["idle_stop_minutes"] == 10 and c["llm"]["this_machine"] is True
