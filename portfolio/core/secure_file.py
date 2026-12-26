#!/usr/bin/env python3
"""secure_file.py — "only the owner may read this", on both platforms.

Three files in this project hold live credentials: `steam_auth.json` (a real
Steam refresh token, good for ~210 days), `steam_session.json` (the web
cookies minted from it) and the `.steam_auth_capture/` dumps. All three were
protected with the POSIX idiom — `os.open(..., 0o600)` followed by
`os.chmod(..., 0o600)` — which is correct on the Pi and **does nothing useful
on Windows**.

`os.chmod` on Windows can only toggle the read-only attribute; it cannot
express a POSIX mode at all. `os.stat().st_mode` then reports a fabricated
0o666, which is why `test_steam_auth.py` failed with `assert 438 == 384` the
first time the suite ran on the Windows dev box. The file's real access is
whatever it inherited from its parent directory — and on the dev box that was
measured as four inherited ACEs, one of them an unrelated SID holding Modify.
The token was readable by more than its owner.

Windows' equivalent of chmod 0600 is an explicit DACL: drop inherited entries
and grant the current user alone. `icacls` ships with Windows, so this needs no
new dependency and the project stays stdlib-only.

Both functions are no-ops that return False rather than raising if the platform
mechanism is unavailable — hardening a file must never be the reason a sign-in
fails — so a caller that needs to *know* should ask `is_private()`.
"""
import os
import subprocess
import stat as _stat

__all__ = ['harden', 'is_private', 'current_user']

# CREATE_NO_WINDOW: without it every icacls call flashes a console window in
# front of whatever the user is doing. Only defined on Windows.
_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def _run(args):
    """Run a Windows tool, quietly. Returns (ok, stdout)."""
    try:
        p = subprocess.run(args, capture_output=True, text=True,
                           timeout=15, creationflags=_NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return False, ''
    return p.returncode == 0, p.stdout or ''


def _whoami():
    """(account_name, sid) for the current Windows user; '' for either if unknown."""
    ok, out = _run(['whoami', '/user', '/fo', 'csv', '/nh'])
    if ok:
        # "LAPTOP-MHS6JNGL\\valas","S-1-5-21-...-1001"
        parts = [f.strip().strip('"') for f in out.strip().split('","')]
        if len(parts) == 2 and parts[1].startswith('S-1-'):
            return parts[0], parts[1]
    return '', ''


def current_user():
    """The identity to grant. A SID where we can get one, else the login name.

    A SID is preferred because it is what the ACL actually stores: it survives
    a rename, and it sidesteps both localisation (BUILTIN\\Administrators is
    translated on a non-English Windows) and the domain-vs-local ambiguity of a
    bare name.
    """
    if os.name == 'nt':
        _, sid = _whoami()
        if sid:
            return '*' + sid               # icacls spells a SID with a *
    try:
        import getpass
        return getpass.getuser()
    except Exception:
        return os.environ.get('USERNAME') or os.environ.get('USER') or ''


# The Windows equivalents of root, plus the placeholder that means "whoever
# owns this". chmod 0600 does not keep root out on the Pi either, so an ACE for
# one of these is not an exposure and must not fail is_private() -- otherwise
# the check would report every correctly-locked file as leaky. What it DOES
# have to catch is the real case this was written for: an ordinary third-party
# SID inheriting Modify from the parent directory.
#
# Matched by name because icacls prints names, never SIDs. The English
# spellings cover this project's machines; the raw SIDs are accepted too, so a
# localised Windows degrades to "stricter than necessary" rather than silently
# passing something it should not.
_PRIVILEGED = {
    'nt authority\\system', 'system', 's-1-5-18',
    'builtin\\administrators', 'administrators', 's-1-5-32-544',
    'owner rights', 's-1-3-4',
    'creator owner', 's-1-3-0',
}


def _identities():
    """Every spelling of "us" that an ACE might legitimately use.

    We grant by SID, but icacls *prints* the resolved account name, so a
    readback has to accept both -- and the bare name too, since a local account
    shows as MACHINE\\name while an environment variable gives just `name`.
    """
    out = set()
    if os.name == 'nt':
        name, sid = _whoami()
        if sid:
            out.add(sid.lower())
        if name:
            out.add(name.lower())
            out.add(name.split('\\')[-1].lower())
    for env in ('USERNAME', 'USER'):
        v = os.environ.get(env)
        if v:
            out.add(v.lower())
    return {v for v in out if v}


def harden(path, directory=False):
    """Restrict `path` to its owner alone. Returns True if that was applied.

    On POSIX this is chmod 0600 (0700 for a directory), unchanged from what the
    call sites did before. On Windows it strips inheritance and writes a single
    grant for the current user.
    """
    try:
        if os.name != 'nt':
            os.chmod(path, 0o700 if directory else 0o600)
            return True

        who = current_user()
        if not who:
            return False

        # Two passes, and both are needed. `/grant:r` replaces the entry for
        # the user it names and leaves every other explicit ACE alone, while
        # `/inheritance:r` removes only INHERITED ones -- so on their own they
        # cannot evict a third party who was granted access directly. That is
        # the whole case this function exists for: a file that has already been
        # exposed. `/reset` discards every explicit ACE first, back to plain
        # inheritance, and the second pass then strips that too.
        if not _run(['icacls', str(path), '/reset'])[0]:
            return False
        # (OI)(CI) on a directory so files created inside it inherit the same
        # single-user grant -- the capture directory's own reason for existing
        # is that things get written into it later.
        rights = '(OI)(CI)(F)' if directory else '(F)'
        ok, _ = _run(['icacls', str(path), '/inheritance:r',
                      '/grant:r', f'{who}:{rights}'])
        return ok
    except Exception:
        return False


def is_private(path, directory=False):
    """True if `path` grants access to nobody but its owner.

    This is what a test should assert, rather than a raw st_mode: on Windows
    st_mode is fabricated and says 0o666 no matter how locked down the file is.
    """
    try:
        if os.name != 'nt':
            mode = _stat.S_IMODE(os.stat(path).st_mode)
            return mode == (0o700 if directory else 0o600)

        ok, out = _run(['icacls', str(path)])
        if not ok:
            return False
        me = _identities()
        if not me:
            return False
        # icacls prints "<path> DOMAIN\user:(F)" then one indented line per
        # extra ACE, then a blank line and a summary.
        #
        # The test is on the PRINCIPAL, not on how the ACE got there. An
        # earlier version also rejected any inherited "(I)" entry, which was a
        # proxy for "inherited from an unlocked parent" -- but it wrongly
        # failed a file sitting inside an already-hardened directory, which is
        # exactly how the capture dumps are meant to be protected. Inheriting a
        # single-user grant is as safe as being granted it directly; what
        # matters is that no third party appears either way.
        aces = []
        for line in out.splitlines():
            stripped = line.strip()
            if not stripped or stripped.startswith('Successfully processed'):
                break
            if stripped.startswith(str(path)):
                stripped = stripped[len(str(path)):].strip()
            if stripped:
                aces.append(stripped)
        if not aces:
            return False
        for ace in aces:
            holder = ace.rsplit(':', 1)[0].strip().lower()
            if holder in _PRIVILEGED or holder.split('\\')[-1] in _PRIVILEGED:
                continue                      # root-equivalent, see _PRIVILEGED
            if holder not in me and holder.split('\\')[-1] not in me:
                return False
        return True
    except Exception:
        return False
