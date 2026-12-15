# Security policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub:
**[Report a vulnerability](https://github.com/spencernorton/norvi-office/security/advisories/new)**.
Do not open a public issue, and do not include real documents, credentials
or personal paths in the report — a description and a minimal reproduction
are enough.

There is no e-mail address for security reports; the advisory form is the
only channel, and it is the one that is monitored. You will get an
acknowledgement within a week. Fixes ship as a tagged release; the advisory
is published once the release is out, and credits you unless you ask
otherwise.

## Supported versions

Only the latest tagged release is supported. Norvi Office has no LTS line.

## Scope

In scope: this repository's code and the package it ships — the launchers and
desktop integration, the Norvi profile and design pack, Office Settings and
the agent bridge (`norvi-office-mcp`).
Out of scope: the LibreOffice engine itself, which Ubuntu ships unmodified
and updates (report engine issues to The Document Foundation), the AI agents
you connect, and deployments the maintainer does not operate.

## What Norvi Office does with documents and agents

Understanding the trust model helps you judge what is and is not a finding:

- **Agents reach Office only through a private socket.** The bridge listens on
  `$XDG_RUNTIME_DIR/norvi-office/agent.sock` (mode 0600, in a 0700 directory
  the user owns) and accepts connections from the user's own UID only.
- **Access is asked for per document.** In the default Ask mode the first
  request for a document shows a bar naming the agent; only that bar's
  buttons, which carry a key made fresh each session, raise access in one
  click. Every agent step is one undo step.
- **Permission is not a sandbox.** An agent you allow can change the
  documents you let it edit. Commands that follow links, run macros or
  scripts, send documents or run SQL are refused, and agent scripts run only
  after "Allow Agent Scripts" is turned on and confirmed.
- **The engine is not modified.** Norvi Office changes presentation, the
  profile and the integration; LibreOffice security updates come from Ubuntu.
- **Local state** lives in the separate Norvi profile and under
  `~/.local/share/norvi-office/`, owned by the user. Norvi Office's own code
  sends nothing anywhere.
