---
name: commit-note
description: Use when writing a commit message in this team's repos.
---

# Commit notes

1. The first line says what changes for a user of the software, in at most 60 characters. Never name files or functions in it.
2. If nothing changes for a user, start with `internal:`.
3. If the diff removes or renames a setting, add a line `BREAKING: <old name> -> <new name or "gone">`. People upgrade by searching for that word.
4. Write the message to `COMMIT_NOTE.md`. Do not commit.
5. End the note right after the BREAKING line.
