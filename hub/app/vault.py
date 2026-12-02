"""Secrets and private zones: what never goes to the cloud LLM.

Everything Aurora sends to Claude (the user's words, tool results, what a PC agent reads on the
screen) passes redact() first. A secret is replaced by a label «secret:NAME» and its value goes into
an encrypted vault on the Pi; the value is put back only by local code at the moment it is used
(typed on the PC by Aurora PC's secret.py, or in a quick PC action), so the model can say "send
the Wi-Fi password to X" without ever seeing the password.

Detected: values after words like password / passcode / pin / token / api key, verification
codes after "code", IBANs, card numbers (Luhn), Turkish ID numbers (checksum), long random-looking
keys, and every value already in the vault. Private zones are names (people, chats, senders,
window titles) whose content is not read at all: redact() reports them so callers can withhold
the whole text or screenshot.

Vault: state/vault.enc, Fernet (AES-128-CBC + HMAC) with the key in /tls/vault.key (read-only
mount from the hub's tls folder on the Pi, mode 600).
"""

import json
import logging
import math
import os
import pathlib
import re
import threading
import time

import lang
import paths

log = logging.getLogger("privacy")

KEY_FILE = pathlib.Path(os.environ.get("VAULT_KEY_FILE") or paths.TLS / "vault.key")
VAULT_FILE = pathlib.Path(os.environ.get("VAULT_FILE") or paths.STATE / "vault.enc")
LABEL = "«secret:{}»"
LABEL_RE = re.compile(r"«secret:([\w.-]+)»")

IBAN = re.compile(r"(?i)\bTR\s?\d{2}(?:\s?\d{4}){5}\s?\d{2}\b")
CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
TR_ID = re.compile(r"\b[1-9]\d{10}\b")
# "=" only as base64 padding at the end: inside, it took "trackingId=<uuid>" whole as one key (2026-12-02)
LONG_KEY = re.compile(r"\b(?=[A-Za-z0-9_\-+]*\d)(?=[A-Za-z0-9_\-+]*[A-Za-z])[A-Za-z0-9_\-+]{24,}(?:={1,2}|\b)")
# Web addresses: their long parts are ids (a tracking id, a YouTube "pp=" value, a site id), kept in the vault ten
# at a time from shopping and YouTube pages (2026-12-02). Only a parameter named like a secret is masked there.
URL = re.compile(r"(?i)\b(?:https?://|www\.)[^\s<>\"'«»]+")
URL_SECRET_PARAM = re.compile(r"(?i)(?:^|[?&#;])(?:[\w.-]*(?:token|secret|passw(?:or)?d|api[_-]?key|apikey|"
                              r"access[_-]?key|sig|signature|auth|session|sid|credential)[\w.-]*)=$")
# Public ids with a known shape: YouTube channels (UC + 22) and playlists (PL/UU/OL/RD...).
PUBLIC_ID = re.compile(r"(?:UC|UU|PL|OL|RD|FL|LL)[\w-]{16,40}")
UUID = re.compile(r"(?i)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
KNOWN_PREFIX = re.compile(r"\b(?:sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}|"
                          r"AKIA[0-9A-Z]{16}|xox[abpr]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{30,}|"
                          r"eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{5,})\b")
# A file name after a keyword is a note or a file, not a value: "Token Sync.md", a memory note's path, was masked
# and even kept as a secret, so the note could not be opened by its name (2026-11-19).
FILE_NAME = re.compile(r"(?i)[\w\-]+\.(?:md|txt|py|js|ts|json|ya?ml|toml|ini|cfg|log|csv|pdf|docx?|xlsx?|png|jpe?g|gif|"
                       r"svg|html?|zip|exe|ps1|bat|sh)")


def _keyword_value():
    """The word that announces a secret (pack patterns "secret_keyword"), then (optionally) a joiner (pack words
    "secret_joiner"), then the value. A keyword takes a short suffix (codes, passwords, pins): whether the next
    word is a secret is decided by its shape in redact(), so plain words after these never get masked. "Your
    verification code 482913" from a bank SMS slipped through a fixed suffix list (2026-11-13)."""
    def make(lg):
        joiners = "|".join(re.escape(w) for w in sorted(lg.words("secret_joiner"), key=len, reverse=True))
        join = rf"(?:\s*(?:[:=]|(?:{joiners or '(?!x)x'})\b)\s*|\s+)"
        return re.compile(rf"(?i)\b(?:{lg.pattern('secret_keyword')}){join}([^\s,;\"'«»]+)")
    return lang.built("secret_keyword", make)


def _code_word():
    """A keyword that announces a verification code rather than a password (pack patterns "secret_code")."""
    return lang.built("secret_code", lambda lg: re.compile("(?i)" + lg.pattern("secret_code")))


def _stop():
    """Not secrets even after a keyword ("password what", "code written"): pack words "secret_stop"."""
    return lang.built("secret_stop", lambda lg: {lg.lower(w) for w in lg.words("secret_stop")})


def _luhn(digits):
    s, alt = 0, False
    for d in reversed(digits):
        d = int(d)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        s, alt = s + d, not alt
    return s % 10 == 0


def _tr_id(n):
    d = [int(c) for c in n]
    return d[0] != 0 and (sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10 == d[9] and sum(d[:10]) % 10 == d[10]


def _entropy(s):
    counts = {c: s.count(c) for c in set(s)}
    return -sum(n / len(s) * math.log2(n / len(s)) for n in counts.values())


class Vault:
    """name -> {"value", "kind", "at"} encrypted at rest; private zones in the same file."""

    def __init__(self, key_file=KEY_FILE, path=VAULT_FILE):
        self.path = pathlib.Path(path)
        self.lock = threading.Lock()
        self.fernet = None
        try:
            from cryptography.fernet import Fernet
            self.fernet = Fernet(pathlib.Path(key_file).read_bytes().strip())
        except Exception as e:     # no key: secrets are still masked, just not kept for later use
            log.warning("vault disabled (%s): secrets are masked and forgotten", e)
        self.data = {"secrets": {}, "zones": []}
        if self.fernet and self.path.exists():
            try:
                self.data = json.loads(self.fernet.decrypt(self.path.read_bytes()))
            except Exception as e:
                log.error("vault unreadable: %s", e)
        self.data.setdefault("secrets", {})
        self.data.setdefault("zones", [])

    def _save(self):
        if not self.fernet:
            return
        tmp = self.path.with_suffix(".tmp")
        tmp.write_bytes(self.fernet.encrypt(json.dumps(self.data, ensure_ascii=False).encode()))
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    # secrets ------------------------------------------------------------------------------

    def put(self, value, kind, name=None):
        """The label for a value: the same value always gets the same name."""
        with self.lock:
            for n, s in self.data["secrets"].items():
                if s["value"] == value:
                    return n
            base = name or kind
            n, i = base, 2
            while n in self.data["secrets"]:
                n, i = f"{base}{i}", i + 1
            self.data["secrets"][n] = {"value": value, "kind": kind, "at": time.time(), "new": True}
            self._save()
            return n

    def set(self, name, value, kind, pc="allow", by=None):
        """A named secret given on purpose (an Aurora PC plugin's API key): kept under exactly this name, replacing
        the old value. pc: what a PC asking for it gets (the user typed it there, so allow). by: the device that
        gave it (only that device may remove it, delete_by)."""
        if not re.match(r"^[\w.-]{1,40}$", name or ""):
            raise ValueError(f"bad secret name {name!r}")
        with self.lock:
            old = self.data["secrets"].get(name) or {}
            self.data["secrets"][name] = {"value": value, "kind": kind, "at": time.time(),
                                          "pc": old.get("pc") if old.get("pc") in self.POLICIES else pc,
                                          **({"by": by} if by else {})}
            self._save()
        return name

    def delete_by(self, names, kind, by):
        """Remove the named secrets that this device put itself (set(..., by=)) of this kind; the others stay."""
        with self.lock:
            gone = [n for n in names if (self.data["secrets"].get(n) or {}).get("kind") == kind
                    and self.data["secrets"][n].get("by") == by]
            for n in gone:
                del self.data["secrets"][n]
            if gone:
                self._save()
        return gone

    def get(self, name):
        s = self.data["secrets"].get(name)
        return s["value"] if s else None

    def rename(self, old, new):
        new = re.sub(r"[^\w.-]+", "_", new.strip().lower())[:40]
        with self.lock:
            if old not in self.data["secrets"] or not new or new in self.data["secrets"]:
                return None
            self.data["secrets"][new] = self.data["secrets"].pop(old)
            self._save()
            return new

    def delete(self, name):
        with self.lock:
            gone = self.data["secrets"].pop(name, None) is not None
            self._save()
            return gone

    def names_map(self):
        """name -> {"kind", "at", "pc"} (no values)."""
        return {s["name"]: s for s in self.names()}

    def names(self):
        return [{"name": n, "kind": s["kind"], "at": s["at"], "pc": self.policy(n)}
                for n, s in self.data["secrets"].items()]

    # Whether a PC desktop task may type a secret it asks for (adp-v1-level2.md §4): allow, ask, never.
    # Secrets kept before this existed were typed freely: they stay "allow"; new ones ask first.
    POLICIES = ("allow", "ask", "never")

    def policy(self, name):
        s = self.data["secrets"].get(name) or {}
        return s.get("pc") if s.get("pc") in self.POLICIES else ("ask" if s.get("new") else "allow")

    def set_policy(self, name, policy):
        if policy not in self.POLICIES:
            raise ValueError(policy)
        with self.lock:
            if name not in self.data["secrets"]:
                return False
            self.data["secrets"][name]["pc"] = policy
            self._save()
            return True

    # private zones --------------------------------------------------------------------------

    def zones(self):
        return list(self.data["zones"])

    def zone_add(self, name):
        name = name.strip()
        with self.lock:
            if name and name.lower() not in (z.lower() for z in self.data["zones"]):
                self.data["zones"].append(name)
                self._save()
        return self.zones()

    def zone_remove(self, name):
        with self.lock:
            self.data["zones"] = [z for z in self.data["zones"] if z.lower() != name.strip().lower()]
            self._save()
        return self.zones()


VAULT = None


def vault():
    global VAULT
    if VAULT is None:
        VAULT = Vault()
    return VAULT


def _fold(s):
    return lang.L().lower(s)


def private_hits(text):
    """Private zone names that appear in the text."""
    t = _fold(text or "")
    return [z for z in vault().zones() if _fold(z) in t]


def zone_screen(text, window=""):
    """Screen text from the PC: (text with private-zone lines replaced, zones that block it all, any hit).
    A name once is a list entry (a WhatsApp chat list line): only that line goes. Twice, or in the
    window title, means that chat or mail is open: the whole read is withheld."""
    zones = vault().zones()
    if not zones:
        return text, [], False
    lines = (text or "").split("\n")
    count = {z: sum(_fold(z) in _fold(line) for line in lines) for z in zones}
    title = _fold(window or "")
    block = [z for z in zones if count[z] >= 2 or _fold(z) in title]
    kept = [("[private zone]" if any(_fold(z) in _fold(line) for z in zones) else line) for line in lines]
    return "\n".join(kept), block, any(count.values()) or bool(block)


def zone_filter(text):
    """A hub plugin's result without what touches a private zone. JSON: items of a list that mention a zone
    are left out, an object that still mentions one is withheld. Text: lines as on the PC screen."""
    zones = vault().zones()
    if not zones or not private_hits(text):
        return text
    try:
        obj = json.loads(text)
    except ValueError:
        return zone_screen(text)[0]

    def hit(o):
        return bool(private_hits(json.dumps(o, ensure_ascii=False)))
    left_out = 0
    if isinstance(obj, dict):
        for k, v in list(obj.items()):
            if isinstance(v, list):
                kept = [x for x in v if not hit(x)]
                left_out += len(v) - len(kept)
                obj[k] = kept
    elif isinstance(obj, list):
        kept = [x for x in obj if not hit(x)]
        left_out, obj = len(obj) - len(kept), {"items": kept}
    if hit(obj):
        return json.dumps({"private": "Not shown: it touches a private zone. Say it is private; do not look again."})
    if left_out:
        obj["private_left_out"] = f"{left_out} item(s) of private zones, not shown"
    return json.dumps(obj, ensure_ascii=False)


def _ordinary(value):
    """A value that could be a plain word or number in normal text (a name, a short PIN)."""
    return len(value) <= 10 and (value.isalpha() or value.isdigit())


LABEL_OPEN = "«secret:"


def _pieces(text):
    """text -> [(piece, is_label)]: the «secret:...» labels (nested ones whole, as old vault entries made them:
    «secret:«secret:password»»1) and the text between them."""
    out, i, n = [], 0, len(text)
    while i < n:
        j = text.find(LABEL_OPEN, i)
        if j < 0:
            out.append((text[i:], False))
            break
        if j > i:
            out.append((text[i:j], False))
        depth, k = 1, j + len(LABEL_OPEN)
        while k < n and depth:
            if text.startswith(LABEL_OPEN, k):
                depth, k = depth + 1, k + len(LABEL_OPEN)
            elif text[k] == "»":
                depth, k = depth - 1, k + 1
            elif depth and text[k].isspace() and not LABEL_RE.match(text, j):
                break                     # an unclosed «secret: (cut text): up to the end of the word
            else:
                k += 1
        out.append((text[j:k], True))
        i = k
    return out


def _outside(text, fn):
    """fn applied to the text outside the labels only: a label is never masked again."""
    if LABEL_OPEN not in text:
        return fn(text)
    return "".join(p if is_label else fn(p) for p, is_label in _pieces(text))


def redact(text, keep=False):
    """text -> (masked text, [labels]). keep=False: values are still stored, so a label in a later
    reply can be typed; 'keep' is for callers that must not add anything to the vault. Nothing inside an
    existing «secret:...» label is matched, and a value that holds a label is never stored or matched: labels
    were masked inside labels 16-25 times in one plugin's tool result (2026-11-23)."""
    if not text:
        return text, []
    v = vault()
    found = []

    def label(value, kind):
        if LABEL_OPEN in value:
            return value
        name = v.put(value, kind) if not keep else kind
        found.append(name)
        return LABEL.format(name)

    out = text
    # values already in the vault, longest first. A short one that is only letters or only digits can be an
    # ordinary word or number: a test password "TamerX" masked the project TamerX everywhere and the assistant
    # called it "a secret" (2026-11-19). Those are masked only next to a password word (keyword() below).
    # Entries whose value or name holds a label (made before labels were left alone) are skipped; vault.enc keeps
    # them as they are.
    for name, s in sorted(v.data["secrets"].items(), key=lambda kv: -len(kv[1]["value"])):
        value = s["value"]
        if _ordinary(value) or LABEL_OPEN in value or LABEL_OPEN in name or len(value) < 4:
            continue
        if value in out:
            masked = _outside(out, lambda p, value=value, name=name: p.replace(value, LABEL.format(name)))
            if masked != out:
                out = masked
                found.append(name)
    out = _outside(out, lambda p: KNOWN_PREFIX.sub(lambda m: label(m.group(0), "key"), p))
    out = _outside(out, lambda p: IBAN.sub(lambda m: label(re.sub(r"\s", "", m.group(0)), "iban"), p))

    def card(m):
        # A task id is a timestamp (20261116-051206): 14 digits that pass Luhn about one time in ten,
        # and the assistant then saw «secret:card4» instead of the task it had just started (2026-11-16).
        if re.fullmatch(r"20\d{6}-\d{6}", m.group(0).strip()):
            return m.group(0)
        digits = re.sub(r"\D", "", m.group(0))
        # cards start with 2-6 (Visa, Mastercard, Amex...) or 9792 (Troy): an order number starting with 7 that
        # passed Luhn was kept as a card (2026-12-02)
        issuer = digits[:1] in "23456" or digits.startswith("9792")
        if not (13 <= len(digits) <= 19 and issuer and _luhn(digits)):
            return m.group(0)
        tail = m.group(0)[len(m.group(0).rstrip(" -")):]       # the separator CARD took after the number
        return label(digits, "card") + tail
    out = _outside(out, lambda p: CARD.sub(card, p))
    out = _outside(out, lambda p: TR_ID.sub(lambda m: label(m.group(0), "id_number") if _tr_id(m.group(0))
                                            else m.group(0), p))

    def keyword(m):
        value = m.group(1).rstrip(".!?,:;)")
        # Only what looks like a secret: plain words ("secret python script", "token list"), paths
        # and variable names (CF_DNS_API_TOKEN) followed these words in memory notes (2026-11-13).
        looks_secret = (any(c.isdigit() for c in value) or any(not c.isalnum() for c in value)
                        or (any(c.isupper() for c in value[1:]) and any(c.islower() for c in value)))
        # code and templates after the word ("password `export ...`", "password {name}") are not values (2026-12-02)
        if (lang.L().lower(value) in _stop() or value.startswith(("«secret:", "(", "http", "D:", "C:", "`", "{", "[", "<", "$", "%"))
                or "{" in value or "}" in value or len(value) < 4
                or not looks_secret or "\\" in value or "/" in value or re.fullmatch(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+", value)
                or FILE_NAME.fullmatch(value)):
            return m.group(0)
        kind = "code" if _code_word().search(m.group(0)) and value.isdigit() else "password"
        return m.group(0)[:m.start(1) - m.start(0)] + label(value, kind) + m.group(1)[len(value):]
    out = _outside(out, lambda p: _keyword_value().sub(keyword, p))

    def long_key(m, p):
        # Keys mix digits with upper and lower case; slugs and file names ("08-print-tracker-production")
        # are lower-case words with a few digits.
        s = m.group(0)
        if UUID.fullmatch(s.rstrip("=")) or PUBLIC_ID.fullmatch(s.rstrip("=")):
            return s
        url = next((u for u in URL.finditer(p) if u.start() <= m.start() < u.end()), None)
        if url is not None and not URL_SECRET_PARAM.search(p[url.start():m.start()]):
            return s
        digits = sum(c.isdigit() for c in s)
        mixed = any(c.isupper() for c in s) and any(c.islower() for c in s)
        return label(s, "key") if digits >= 3 and (mixed or _entropy(s) > 4.2) else s
    out = _outside(out, lambda p: LONG_KEY.sub(lambda m: long_key(m, p), p))
    if found:
        log.info("masked %d secret(s): %s", len(found), ", ".join(found))
    return out, found


def spoken(text):
    """For speech and the HUD: a label is read as "a secret"."""
    said = lang.t("a secret")
    return LABEL_RE.sub(lambda m: said, text or "")


def unmask(text):
    """Labels back to values: only for code that runs locally (typing, a quick PC action)."""
    v = vault()
    return LABEL_RE.sub(lambda m: v.get(m.group(1)) or m.group(0), text or "")
