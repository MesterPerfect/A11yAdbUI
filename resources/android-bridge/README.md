# Companion app

`a11yadbui-bridge.apk` is the [A11yAdbUI Android Bridge](https://github.com/MesterPerfect/A11yAdbUIAndroidBridge) app that A11yAdbUI offers to install on connected devices. `bridge.json` says which version it is, how it was signed and which commit it was built from.

To update it, download both files from a release of the bridge project and replace the ones here. A11yAdbUI offers the update to devices that have a lower `version_code`.

A file with `"signing": "test"` is for development only: the release workflow refuses it, because Android could never update that app to a properly signed one.
