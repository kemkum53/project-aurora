"""Steam plugin: steps for saved-task scripts (taskscripts "plugin" step, manifest "script_tools"). Signs the Steam
client in as another account, tells whether the signed-in account is in a game, and opens a page of the client
behind the user's own window. The tools are for scripts only: the assistant does not get them.

The login name and password come from the script's secret values (a site's copy button, read by the browser
extension); they go to steam.exe on its command line and are never logged or returned."""

from aurora_plugin import Plugin

import steamlib

p = Plugin("steam")


@p.tool("Sign the Steam client in as this account: Steam restarts in the background (no window, no mouse); an "
        "account that is already signed in is left as it is. A wrong password or a Steam Guard question shows "
        "Steam's sign-in window and ends as an error.",
        {"login": {"type": "string", "description": "the account's login name"},
         "password": {"type": "string", "description": "its password (a secret value of the script)"},
         "timeout": {"type": "number", "description": "seconds to wait for the sign-in, at most 180"}},
        required=["login", "password"])
def sign_in(login, password, timeout=60):
    try:
        r = steamlib.sign_in(login, password, min(float(timeout or 60), 180))
    except steamlib.SteamError as e:
        raise RuntimeError(str(e)) from None
    detail = "already signed in" if r["already"] else f"signed in (account {r['account']}, {r['seconds']} s)"
    return {"ok": True, "account": r["account"], "already": r["already"], "detail": detail}


@p.tool("Fails when the signed-in account is in a game anywhere (from its public Steam profile, no window); use it "
        "with on_fail skip to leave such an account.", {})
def not_playing():
    try:
        st = steamlib.playing()
    except steamlib.SteamError as e:
        raise RuntimeError(str(e)) from None
    if st["state"] == "in-game" or st["game"]:
        raise RuntimeError(f"the account is in a game: {st['game'] or 'in-game'}")
    return {"ok": True, "state": st["state"], "detail": f"not in a game ({st['state']})"}


@p.tool("Open a page of the Steam client (steam://<page>, e.g. nav/games/details/<appid>) behind the user's window, "
        "and wait until it shows (or shows the text in wait). Steps after it read it with window 'Steam'.",
        {"page": {"type": "string", "description": "the part after steam://"},
         "wait": {"type": "string", "description": "a text the page shows once it is open"},
         "timeout": {"type": "number", "description": "seconds, at most 60"}},
        required=["page"])
def open_page(page, wait=None, timeout=15):
    try:
        steamlib.open_page(page, wait or None, min(float(timeout or 15), 60))
    except steamlib.SteamError as e:
        raise RuntimeError(str(e)) from None
    return {"ok": True, "page": page, "detail": f"steam://{page}"}


if __name__ == "__main__":
    p.run()
