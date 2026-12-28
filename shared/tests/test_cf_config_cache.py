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
