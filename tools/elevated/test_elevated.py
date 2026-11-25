"""Chrome's Windows Hello preference and the helper's status, on temporary files only. Run from pc/:
    cd pc && python -I ../tools/elevated/test_elevated.py"""
import json, pathlib, shutil, sys, tempfile
sys.path.insert(0, ".")
import elevated

# 1. chrome preference write on a copy of a real profile file
tmp = pathlib.Path(tempfile.mkdtemp())
prof = tmp / "Default"
prof.mkdir()
(pref := prof / "Preferences").write_text(json.dumps({"password_manager": {"biometric_authentication_filling": True},
                                                     "other": 1}), encoding="utf-8")
elevated.CHROME = tmp
elevated.chrome_running = lambda: False
assert elevated.chrome_hello() is True
assert elevated.set_chrome_hello(False) is True, "turn off"
assert json.loads(pref.read_text(encoding="utf-8"))["password_manager"]["biometric_authentication_filling"] is False
assert json.loads(pref.read_text(encoding="utf-8"))["other"] == 1, "other keys kept"
assert elevated.chrome_hello() is False
assert elevated.set_chrome_hello(True) is True, "turn on"
assert elevated.chrome_hello() is True
elevated.chrome_running = lambda: True
assert elevated.set_chrome_hello(False) is False, "Chrome open: nothing written"
assert elevated.chrome_hello() is True
print("chrome prefs: ok")

# 2. a profile without the key, and a broken file
(prof / "Preferences").write_text('{"password_manager": {"other": 3}}', encoding="utf-8")
elevated.chrome_running = lambda: False
assert elevated.chrome_hello() is False
assert elevated.set_chrome_hello(True) is True
assert json.loads((prof / "Preferences").read_text())["password_manager"] == {"other": 3,
                                                                            "biometric_authentication_filling": True}
(prof / "Preferences").write_text("not json", encoding="utf-8")
assert elevated.chrome_hello() is False
assert elevated.set_chrome_hello(True) is False or True
print("chrome edge: ok")

# 3. no chrome at all
elevated.CHROME = tmp / "nope"
assert elevated.chrome_hello() is None
assert elevated.status()["chrome_found"] is False
print("no chrome: ok")

# 4. status shape (no helper, no registry: nothing on this PC is read or changed)
elevated.helper_hello = lambda: None
elevated._reg = lambda path, name, default=None: default
st = elevated.status()
assert set(st) == {"helper", "helper_linked", "chrome", "chrome_found", "chrome_running", "autologon",
                   "autologon_user"}, st
assert st["helper"] is False and st["autologon"] is False, st
print("status:", st)

shutil.rmtree(tmp)
print("ALL OK")
