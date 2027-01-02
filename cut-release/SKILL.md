---
name: cut-release
description: Use when the user asks to release one of their own tools or apps - "cut a new release", "release a new version", "push and release", "do a patch release", "release it and upgrade it here", "upload the new tarball too". Takes the work from committed to published in every place it is offered, installed on this machine and checked.
---

# Cut a release

One request covers every step below. Do not stop after publishing to ask whether to do the rest. Ask only for what is marked **ASK**.

1. **Find the procedure:** `docs/RELEASING.md`, a release script, or a release section in the README. Then look at how the last release was really made: its assets, tags, CI workflows, and the history of the package tap. List every place that carried the last version: release page, source tarball, package tap, docs or website, bundled apps, the copy installed here.
2. **Settle what goes in:** the open work of this session, issues the user named, branches that were meant to land. Say in one line what is left out.
3. **Check the exact commit** that will be released. A failing check stops the release, also when the user says that it passes: show the failure and **ASK**. If CI cannot run, run the same checks here and say so.
4. **Write the procedure down** if no file names every place from step 1: a short `docs/RELEASING.md` with the places and the commands, committed with this release. Otherwise the next release forgets the same ones.
5. **Push and version.** Patch for fixes, minor for features. **ASK** only for a major version.
6. **Publish** with the project's script, signed and notarized where the project does that. Then update every other place from step 1. A package tap needs the new version and the checksum of the file that people download, not of a local build.
7. **Download** what was published and compare it with its checksums.
8. **Install the published version here**, the way this machine has it now, and restart what runs from it. Running sessions must survive: **ASK** if they would not, or if the update wants a new permission. Print the installed version.
9. **ASK** before anything that changes who can see it: making a repository public, the first deploy of a website.

If the user wants only a part, such as a version bump, do that part and stop.

**Report:** version and link, what is in it, the version now installed here, each place from step 1 as done or not done, and what was not tested.
