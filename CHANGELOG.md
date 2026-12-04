# Changelog

## Unreleased

- Added GitHub Actions checks for the web, Backend, Agent, and Gatekeeper.
- Added environment templates for local Backend and frontend setup.
- Documented the project's existing copyright terms and removed generated
  Windows setup projects from version control.

## Agent 1.1.34 and Gatekeeper 1.0.3 — 2026-12-04

### Agent 1.1.34

- Improved session completion and booking status synchronization when a
  workstation loses its connection or the Agent restarts.
- Improved heartbeat handling, pending cleanup, and Windows recovery tasks.
- Limited the Agent blacklist policy to programs and clarified the matching
  rules in the admin interface.

### Gatekeeper 1.0.3

- Improved recovery after connection failures and difficult scans.
- Reject ambiguous face matches before granting access.
- Fixed a startup crash in the Windows build when console streams are absent.

### Website and Backend

- Return a registration error when a student ID is already in use.
- Count pending support tickets on the admin dashboard.

Windows MSI downloads are available in the
[Agent 1.1.34 and Gatekeeper 1.0.3 release](https://github.com/Chonlasit-junn/smart-lab-system/releases/tag/installers-agent-1.1.34-gatekeeper-1.0.3).
