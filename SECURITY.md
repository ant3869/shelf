# Security policy

## Supported versions

Shelf is pre-1.0. Only the latest release receives fixes.

## Reporting a vulnerability

Please report privately through GitHub: **Security → Report a vulnerability** on this repository (private vulnerability reporting).
Do not open a public issue or post sample files that contain real personal data. Include the Shelf version (`shelf --version`),
what you did, and what you expected. You should get an acknowledgement within a week.

## What Shelf is built to protect

- **Your files.** Scanning is read-only; nothing it finds is executed, modified, moved or deleted.
- **Your data.** The catalog is a local SQLite file under your user profile. Shelf sends nothing over the network.
- **Untrusted files.** Every file is read in a separate worker process with a time limit, a memory cap and kill-on-close. Its replies
  are treated as hostile and validated before anything is stored. Pillow only opens PNG, JPEG, WEBP, GIF, TIFF and BMP, so a file
  named `.png` that is really PostScript is refused.
- **Privacy choices.** Metadata-only folders, excluded paths and forgotten folders are enforced again on every catalog write, so a
  reader that was already running cannot store its answer afterwards.

## Known limits (not hidden)

- The worker process is a process boundary, **not a sandbox**: it can still read files and use the network as the user can. Treat a
  parser vulnerability in Pillow, psd-tools or tree-sitter as in scope for the whole app.
- The catalog is not encrypted. Backups and copies can hold older data than the app currently shows.
- Memory limits and kill-on-close use a Windows Job Object and exist only on Windows.

See [docs/handoff.md](docs/handoff.md) for the full list.
