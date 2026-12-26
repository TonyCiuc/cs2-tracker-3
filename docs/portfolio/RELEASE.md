# Release checklist

1. **Tree clean on `main`:** `git status` shows nothing; no `data/`, `.env`, `*.db` or secrets staged.
2. **Tests:** `.venv\Scripts\python -m pytest` and `node tools/check_model.js` pass.
3. **Vendored files:** `python -m tools.diff_vendored --track2 <Track2 checkout> --since HEAD`
   says `ok`; port any fix it reports as "Track2 changed since" (or note why not in `VENDORED.md`).
4. **Version:** bump `VERSION` (MAJOR.MINOR.PATCH); `PROGRESS.md` says what changed. Commit.
5. **Offline smoke test:** `TRACK2P_FAKE_STEAM=1` and a throwaway `TRACK2P_DATA`, start on port 5070,
   open the Portfolio, Changes, Tokens and Settings tabs. (Never use 5000/5001/5055-5058.)
6. **Build:** `python -m tools.make_release` writes `track2-portfolio-<version>.zip` and its `.sha256`
   to `..\Track2-Portfolio-release\` (outside the repo). It refuses to build if the zip would hold
   data, secrets, `.env`, a database, a venv or caches, or lacks a required file.
7. **Check the zip:** unzip into a new folder, read `README.txt`, run `start.bat --no-browser` with
   `TRACK2P_FAKE_STEAM=1` once (`--no-browser`: no browser tab and no "press a key" pauses, so it can
   run in the background; check `http://127.0.0.1:5070/api/health`, then stop it).
8. **Tag:** `git tag -a v<version> -m "Track2-Portfolio <version>"` on the release commit.
   Local only unless owner says otherwise; never push from a friend's machine.
9. **Hand over:** the zip plus the SHA-256 line (the friend can check it with
   `certutil -hashfile track2-portfolio-<version>.zip SHA256` on Windows or `sha256sum` on the Pi).
