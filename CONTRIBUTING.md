# Contributing to Norvi Office

Thanks for your interest. Norvi Office is a small project with one maintainer,
so the process is deliberately light — but a few things are fixed.

## How changes land

Development happens in this repository. Pull requests target `main`; once
CI passes, an accepted pull request is squash-merged, so it lands as one
commit credited to you. A release is a `vX.Y.Z` tag on `main`: the Release
workflow builds the package and publishes it with the tagged source, and
[CHANGELOG.md](CHANGELOG.md) says what changed.

- Keep a pull request to one change, and rebase it onto `main` only.

## Before you start

- **Bugs** — open a [bug report](https://github.com/spencernorton/norvi-office/issues/new/choose).
  A report with reproduction steps, versions and a scrubbed log excerpt is
  usually fixed faster than a pull request that arrives without one.
- **Features** — open a feature request first. Norvi Office has strong
  opinions about leaving the LibreOffice engine unmodified, keeping the user's
  own profile untouched and asking before an agent edits a document (see the
  README); an idea that cuts across them needs a conversation before code.
- **Security** — never in a public issue. Use
  [private vulnerability reporting](https://github.com/spencernorton/norvi-office/security/advisories/new);
  see [SECURITY.md](SECURITY.md).

## Working on the code

```bash
scripts/check.sh                                  # what CI runs first
python3 scripts/build.py --output out/candidate   # the package
```

- Native qualification needs LibreOffice GTK3, Python UNO, AT-SPI, Pillow,
  GNOME Shell and an isolated display; [docs/release.md](docs/release.md)
  describes the complete CI path.
- Keep a change to one concern. A pull request that fixes a bug and
  reformats a file is two pull requests.
- Tests: a bug fix carries a regression test; a feature carries the smallest
  test that fails without it.
- Commits carry a `Signed-off-by:` line (`git commit -s`, the Developer
  Certificate of Origin). There is no CLA.
- No secrets, hostnames, personal data or screenshots of a real desktop in
  the diff — the privacy check rejects them and the pull request will be
  sent back.

## Out of scope

So nobody wastes an evening on it, Norvi Office will not accept:

- patches to the LibreOffice engine itself — report those upstream
- changes that copy, overwrite or migrate the user's own LibreOffice profile
- telemetry or analytics of any kind
- agent access that skips the per-document consent bar

## Pull request checklist

The template asks for what changed, why, and how it was tested, plus a
confirmation that the diff carries no secrets, machine names or personal
paths. Fill it in — it is what the reviewer reads first.

## Licence

By contributing you agree that your contribution is licensed under the
[MIT licence](LICENSE) that covers the project.
