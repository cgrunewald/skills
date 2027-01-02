---
name: install-on-iphone
description: Use when an app should run on the user's real iPhone or iPad, or the user wants to try or hold it there - "install on my phone", "push to my duo", "get it on my device", "deploy to the phone", "install again" - or when a device install fails on signing, a locked phone or a device that cannot be reached. Covers finding the device, signing, installing over the old version without losing its data, and checking the launch. Not for the simulator.
---

# Install on a real iPhone

Use the project's own build and install script if it has one, with the rules below.

1. **Look at the phone before the long build:** `xcrun devicectl list devices`. Take the identifier of a `physical` device from there, never from memory or a committed file. If it is unavailable, say so now, in one line: connect the cable, unlock, tap Trust, turn on Developer Mode. Go on building meanwhile.
2. **Find the signing setup.** Take the team from the project or Xcode's account. Several certificates can be valid (`security find-identity -v -p codesigning`) while the profile holds only some of them, so choose one that is in a profile which also lists this device:
   ```bash
   for f in ~/Library/Developer/Xcode/UserData/Provisioning\ Profiles/*.mobileprovision; do
     security cms -D -i "$f" | python3 -c 'import plistlib,sys,hashlib; d=plistlib.load(sys.stdin.buffer); print(d["Name"], d["ExpirationDate"], [hashlib.sha1(c).hexdigest().upper() for c in d["DeveloperCertificates"]], d.get("ProvisionedDevices"))'
   done
   ```
   If none fits, use automatic signing with `-allowProvisioningUpdates`. Pass the team on the command line. Do not commit team ids, device ids or profiles.
3. **Build for the device**, Release unless a debug build is wanted. Keep the bundle id, raise the build number, and check that there is a real app icon.
4. **Install over the existing app:** `xcrun devicectl device install app --device <id> <App.app>`. Never uninstall first, also not to get past an install error: that deletes the user's data. If the old copy was signed by another team, look for that team's certificate. If only an uninstall would help, stop and ask, and say which data would go.
5. **Launch:** `xcrun devicectl device process launch --device <id> <bundle id>`. A locked phone refuses the launch although the install worked (`devicectl device info lockState` tells). Say so and ask for the unlock right away. Retry only in the background and for a few minutes; if you cannot, finish with the report and the launch command instead of waiting.
6. **If the phone stays away,** keep the signed build, give the one install command with the real path, and stop. Do not wait for an hour.
7. **Foldable phone:** check folded, unfolded and the change between them in the simulator before installing.

**Report each separately:** built, installed (read the version back with `xcrun devicectl device info apps --device <id>`), launched, seen working. The simulator does not prove the phone: sound, speed, memory and network permission need the device or the user's eyes.

If the user asked once in this project for installs on the phone, install after each finished round without being asked again.
