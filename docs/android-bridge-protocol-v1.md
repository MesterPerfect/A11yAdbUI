# A11yAdbUI Android Bridge Protocol Specification — Version 1

- **Document Version**: 1.0.0
- **Protocol Version**: 1
- **Status**: Proposed / Approved Specification
- **Target Implementation**: A11yAdbUI Companion Bridge (Desktop Python Client + Android Service)

---

## 1. Overview

**A11yAdbUI** is an open-source, accessible graphical user interface for Android Debug Bridge (ADB), built with Python and PySide6. While ADB provides low-level command-line access (`pm list packages`, `dumpsys`, `appops`, etc.), retrieving user-facing application metadata—specifically localized display labels (e.g. "واتساب" or "WhatsApp" rather than `com.whatsapp`) and high-resolution application icons—is difficult, inefficient, or incomplete when done solely via ADB shell commands.

The **A11yAdbUI Android Bridge Protocol v1** defines a lightweight, transport-agnostic, multiplexed framing and messaging protocol between the A11yAdbUI desktop application and an optional companion Android bridge service (APK).

The protocol enables:
1. Fast, structured extraction of actual user-visible application labels in the device's active locale.
2. Direct binary streaming of application icons without Base64 encoding overhead.
3. Persistent caching and change detection to minimize bandwidth and processing.
4. Seamless integration with A11yAdbUI's Clean Architecture / Modular Monolith design.

---

## 2. Goals

- **Rich Accessibility**: Provide human-friendly application names to screen readers (NVDA, JAWS, Narrator) instead of raw Java package identifiers.
- **High Performance & Efficiency**: Retrieve application lists and icons rapidly in binary/compact formats without parsing shell text or dumping entire APK files over USB/Wi-Fi.
- **Transport Independence**: Operate cleanly over ADB socket forwarding (`adb forward`) using Android local abstract sockets (`localabstract:`), requiring **no direct network access** and **no Android `INTERNET` permission**.
- **Bidirectional Multiplexing**: Support concurrent in-flight requests and asynchronous out-of-order responses correlated via unique Request IDs.
- **Strict Framing**: Provide unambiguous length-prefixed framing for both UTF-8 JSON control messages and raw binary image payloads.
- **Robust Error Handling**: Supply machine-readable error codes and stable contracts across language boundaries.
- **Extensibility**: Establish a forward-compatible architecture allowing future protocol versions and capability expansions without breaking Version 1 clients.

---

## 3. Non-Goals (v1)

To keep the bridge small, secure, and focused, the following capabilities are **explicit non-goals** for Protocol Version 1:

- ❌ **No Remote Shell Execution**: ADB already provides `adb shell`; the bridge will not duplicate shell command execution.
- ❌ **No File System Transfer**: General file pushing/pulling remains the responsibility of ADB sync/push/pull.
- ❌ **No Package Installation or Uninstallation**: App lifecycle management is performed via ADB package manager commands (`pm install`, `pm uninstall`).
- ❌ **No Device Control or Input Injection**: Keystrokes, touch events, and reboot commands belong to ADB and future specialized tools.
- ❌ **No Notification Forwarding or Telemetry**: The v1 bridge does not inspect notifications or user activity.
- ❌ **No Direct Network Sockets or Cloud Communication**: The bridge must never open TCP listening ports bound to external network interfaces (`0.0.0.0` or Wi-Fi IP).
- ❌ **No Complex Authentication Layer**: The ADB transport layer and Android USB debugging authorization serve as the security perimeter.

---

## 4. Architecture

```text
┌─────────────────────────────────────────────────────────────┐
│                      A11yAdbUI (PC)                         │
│                                                             │
│  ┌──────────────────────┐      ┌─────────────────────────┐  │
│  │    AppsTab (GUI)     │      │   Screen Readers        │  │
│  │ (Labels & Icon Grid) │      │  (NVDA / JAWS / Voice)  │  │
│  └──────────┬───────────┘      └────────────▲────────────┘  │
│             │                               │               │
│  ┌──────────▼───────────────────────────────┴────────────┐  │
│  │     Application Layer: PackageManager / Metadata      │  │
│  └──────────────────────────┬────────────────────────────┘  │
│                             │                               │
│  ┌──────────────────────────▼────────────────────────────┐  │
│  │ Infrastructure: AndroidBridgeClient (Python Protocol) │  │
│  └──────────────────────────┬────────────────────────────┘  │
└─────────────────────────────┼───────────────────────────────┘
                              │ TCP (localhost:<pc_port>)
                              ▼
                ┌──────────────────────────┐
                │        adb.exe           │
                │ (adb forward tcp -> abs) │
                └─────────────┬────────────┘
                              │ USB / Wi-Fi (ADB Protocol)
                              ▼
┌─────────────────────────────┼───────────────────────────────┐
│                     Android Device                          │
│                             │                               │
│                   /adbd (ADB Daemon)                        │
│                             │                               │
│             Unix Domain Socket (localabstract:)             │
│                             │ "a11yadbui_bridge"            │
│                             ▼                               │
│  ┌───────────────────────────────────────────────────────┐  │
│  │             A11yAdbUI Companion Bridge                │  │
│  │                                                       │  │
│  │  ┌─────────────────────────────────────────────────┐  │  │
│  │  │       Socket Server & Framing Engine            │  │  │
│  │  └───────────────────────┬─────────────────────────┘  │  │
│  │                          │                            │  │
│  │  ┌───────────────────────▼─────────────────────────┐  │  │
│  │  │     Request Dispatcher & Capability Router      │  │  │
│  │  └──────────┬───────────────────────────┬──────────┘  │  │
│  │             │                           │             │  │
│  │  ┌──────────▼───────────┐   ┌───────────▼──────────┐  │  │
│  │  │  PackageManager Query│   │ Icon Extractor/Scaler│  │  │
│  │  │  (Labels, Versions)  │   │  (WebP/PNG Encoder)  │  │  │
│  │  └──────────────────────┘   └──────────────────────┘  │  │
│  └───────────────────────────────────────────────────────┘  │
└─────────────────────────────────────────────────────────────┘
```

---

## 5. Transport

### 5.1 ADB Socket Forwarding
The desktop client communicates with the Android bridge by forwarding a local TCP port to a Linux Abstract Unix Domain Socket on the target device:

```bash
adb -s <device_serial> forward tcp:<local_port> localabstract:a11yadbui_bridge
```

- **Host End**: A standard TCP client socket connecting to `127.0.0.1:<local_port>`.
- **Device End**: `localabstract:a11yadbui_bridge` (managed by `android.net.LocalServerSocket` in Android SDK).

### 5.2 Benefits
1. **Zero Android Permissions**: Does not require `android.permission.INTERNET` or `android.permission.ACCESS_NETWORK_STATE`.
2. **Device Isolation**: Abstract sockets are scoped to the local device kernel and cannot be accessed over external Wi-Fi/cellular networks.
3. **No Port Collisions on Device**: Abstract domain sockets avoid TCP port allocation conflicts on Android.
4. **Transparent Routing**: ADB routes traffic across USB cables or Wireless Debugging connections seamlessly.

---

## 6. Framing Specification

Because TCP and Unix domain sockets are stream-oriented (bytes may arrive fragmented or coalesced), all messages are strictly framed.

### 6.1 Binary Frame Header

Every frame consists of a **5-byte header** followed by the payload:

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                      Payload Length (32-bit)                  |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|  Frame Type   |             Payload Data (Length bytes)       |
+-+-+-+-+-+-+-+-+                                               +
|                               ...                             |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

| Field | Type | Size | Description |
|---|---|---|---|
| **Payload Length** | Big-Endian unsigned 32-bit integer (`uint32`) | 4 bytes | Total size of `Payload Data` in bytes. Does not include the 5-byte header. |
| **Frame Type** | Unsigned 8-bit integer (`uint8`) | 1 byte | Identifies frame content (`0x01` = JSON, `0x02` = Binary). |
| **Payload Data** | Byte sequence | Variable (`Length` bytes) | Raw payload bytes (UTF-8 JSON string or structured binary). |

### 6.2 Frame Types

| Value | Identifier | Description |
|---|---|---|
| `0x01` | `FRAME_JSON` | Payload is a UTF-8 encoded JSON string (requests, responses, errors). |
| `0x02` | `FRAME_BINARY` | Payload is structured binary data (e.g. icon images with binary correlation header). |
| `0x03` - `0xFF` | *Reserved* | Reserved for future protocol versions. |

### 6.3 Framing Rules & Boundary Constraints

1. **Byte Order**: Big-Endian (Network Byte Order, Python struct format `>I`).
2. **Maximum Frame Size**: Exactly `10,485,760` bytes (**10 MiB**).
   - Any frame specifying `Payload Length > 10,485,760` is treated as a critical framing error.
3. **Minimum Frame Size**:
   - For `FRAME_JSON` (`0x01`): Minimum length is `2` bytes (e.g. `{}`).
   - For `FRAME_BINARY` (`0x02`): Minimum length is `40` bytes (minimum binary header).
   - Zero-length frames (`Length == 0`) are **strictly prohibited**.
4. **Handling Framing Errors**:
   - If a framing violation occurs (length exceeds 10 MiB, unsupported frame type, unexpected EOF in mid-frame), the receiving party **must immediately close the socket connection**.
   - Resynchronization over a corrupted stream is not supported; a new connection must be established.

---

## 7. Message Formats (JSON)

JSON is used for all control, query, and metadata interactions. All JSON strings must be valid UTF-8.

### 7.1 Request Structure

```json
{
  "version": 1,
  "request_id": "b3e34e56-8a9d-4e4b-bb12-9c3f0b2f518e",
  "type": "request",
  "action": "get_apps",
  "payload": {}
}
```

| Key | Type | Requirement | Description |
|---|---|---|---|
| `version` | `integer` | Required | Must be `1` for Protocol v1. |
| `request_id` | `string` | Required | Unique correlation string (UUIDv4 recommended): 1 to 255 printable ASCII characters. |
| `type` | `string` | Required | Fixed value `"request"`. |
| `action` | `string` | Required | Action identifier (e.g. `"ping"`, `"get_apps"`, `"get_icon"`). |
| `payload` | `object` | Optional | Action-specific parameters. Omitting it is the same as `{}`; any other type is rejected. |

### 7.2 Response Structure (Success)

```json
{
  "version": 1,
  "request_id": "b3e34e56-8a9d-4e4b-bb12-9c3f0b2f518e",
  "type": "response",
  "action": "get_apps",
  "success": true,
  "payload": {
    "count": 1
  }
}
```

### 7.3 Response Structure (Error)

```json
{
  "version": 1,
  "request_id": "b3e34e56-8a9d-4e4b-bb12-9c3f0b2f518e",
  "type": "response",
  "action": "get_apps",
  "success": false,
  "error": {
    "code": "APP_NOT_FOUND",
    "message": "Application 'com.unknown.app' is not installed on device.",
    "details": {
      "package_name": "com.unknown.app"
    }
  }
}
```

---

## 8. Protocol Versioning & Negotiation

### 8.1 Versioning Principles
1. **Explicit Version Tag**: Every request and response contains `"version": 1`.
2. **Backward-Compatible Changes**:
   - Adding new optional fields to a request or response `payload` is backward compatible.
   - Adding new actions is backward compatible (unsupported clients simply don't call them).
   - Clients must ignore unknown fields in JSON payloads.
3. **Breaking Changes (Requiring Protocol v2)**:
   - Modifying the 5-byte binary framing header.
   - Removing or renaming existing required fields.
   - Changing existing field data types.

### 8.2 Version Negotiation Flow
1. Upon connecting, the client issues a `get_capabilities` request with `"version": 1`.
2. The bridge returns its supported `protocol_version` and array of supported versions.
3. If the bridge does not support protocol version 1, it responds with an error:
   ```json
   {
     "version": 1,
     "request_id": "<uuid>",
     "type": "response",
     "action": "get_capabilities",
     "success": false,
     "error": {
       "code": "UNSUPPORTED_VERSION",
       "message": "Bridge requires protocol version 2 (client requested version 1).",
       "details": {
         "supported_versions": [2]
       }
     }
   }
   ```
4. The client then gracefully terminates or downgrades if it supports an alternative protocol.

---

## 9. Request/Response Model & Multiplexing

1. **Multiplexing over Single Socket**: A single persistent TCP connection handles all requests for a device.
2. **Asynchronous In-Flight Requests**: The client may dispatch multiple requests before waiting for previous responses.
3. **Out-of-Order Delivery**: The bridge may process requests concurrently (e.g. streaming small metadata queries while an icon is being rasterized) and send responses out of order.
4. **Correlation**: The client matches incoming responses to pending request callbacks using `request_id`.
5. **Uncorrelated Errors**: If the bridge cannot read the request's ID (malformed JSON, or a missing or non-string `request_id`), the error response carries `"request_id": "unknown"`.
6. **Limits**: The bridge processes up to 32 requests per connection at once and stops reading until one finishes. It accepts up to 16 connections. A request that takes longer than 30 seconds fails with `TIMEOUT`.

---

## 10. Protocol Actions (v1)

### 10.1 `ping`
Verifies bridge liveness, socket responsiveness, and round-trip latency.

- **Request Payload**:
  ```json
  {
    "timestamp_ms": 1775000000000
  }
  ```
- **Response Payload**:
  ```json
  {
    "pong": true,
    "timestamp_ms": 1775000000000,
    "bridge_uptime_ms": 342010
  }
  ```

---

### 10.2 `get_capabilities`
Discovers bridge metadata, supported actions, image formats, and limits.

- **Request Payload**: `{}`
- **Response Payload**:
  ```json
  {
    "protocol_version": 1,
    "supported_protocol_versions": [1],
    "bridge_version": "1.0.0",
    "bridge_package": "net.tecwindow.a11yadbui.bridge",
    "android_api_level": 34,
    "device_locale": "ar-EG",
    "capabilities": [
      "apps",
      "app_details",
      "permissions",
      "icons",
      "icon_caching"
    ],
    "icon_formats": [
      "webp",
      "png"
    ],
    "max_frame_size": 10485760
  }
  ```

---

### 10.3 `get_apps`
Retrieves installed applications with localized labels, package names, version metadata, and icon hashes.

#### Scope & Determinism:
- **Default Scope**: All installed applications, user and system. Use the parameters below to narrow the list.
- **Ordering**: Sorted by `label` using the collation rules of the device's active locale (equal labels are ordered by `package_name`).
- **Duplicates**: Deduplicated by unique `package_name`.
- **Pagination**: **Not required in v1**. A full device package inventory of ~500 applications generates ~70 KB of JSON, which is less than 1% of the 10 MiB frame limit.

#### Request Parameters:
| Field | Type | Default | Description |
|---|---|---|---|
| `include_system` | `boolean` | `true` | If `false`, excludes system applications. |
| `system_only` | `boolean` | `false` | If `true`, returns system applications only. Contradicting `include_system=false` is rejected with `INVALID_ARGUMENT`. |
| `include_disabled` | `boolean` | `true` | If `true`, includes disabled packages. |
| `launchable_only` | `boolean` | `false` | If `true`, restricts to applications with launcher activities. |
| `sort_by` | `string` | `"label"` | `"label"` or `"package_name"`. |
| `sort_order` | `string` | `"asc"` | `"asc"` or `"desc"`. |

#### Request Payload Example:
```json
{
  "include_system": false,
  "include_disabled": true,
  "launchable_only": true
}
```

#### Response Payload Example:
```json
{
  "total_count": 2,
  "apps": [
    {
      "package_name": "com.whatsapp",
      "label": "واتساب",
      "version_name": "2.24.5.10",
      "version_code": 2405100,
      "is_system_app": false,
      "is_enabled": true,
      "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
    },
    {
      "package_name": "org.mozilla.firefox",
      "label": "Firefox",
      "version_name": "123.0",
      "version_code": 2016001230,
      "is_system_app": false,
      "is_enabled": true,
      "icon_id": "sha256:cb2765342a3e1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d012"
    }
  ]
}
```

---

### 10.4 `get_app`
Retrieves detailed metadata for a single specific package.

#### Request Payload:
```json
{
  "package_name": "com.whatsapp"
}
```

#### Response Payload:
```json
{
  "package_name": "com.whatsapp",
  "label": "واتساب",
  "version_name": "2.24.5.10",
  "version_code": 2405100,
  "is_system_app": false,
  "is_enabled": true,
  "installer": "com.android.vending",
  "code_path": "/data/app/~~aBc123==/com.whatsapp-xyz/base.apk",
  "min_sdk_version": 21,
  "target_sdk_version": 34,
  "first_install_time_ms": 1704067200000,
  "last_update_time_ms": 1709251200000,
  "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
}
```

---

### 10.5 `get_permissions`
Retrieves requested and declared permissions, grant status, and protection level classification for an application.

#### Request Payload:
| Field | Type | Requirement | Description |
|---|---|---|---|
| `package_name` | `string` | *Required* | Package identifier to inspect. |

#### Request Payload Example:
```json
{
  "package_name": "com.whatsapp"
}
```

#### Response Payload Example:
```json
{
  "package_name": "com.whatsapp",
  "total_requested": 4,
  "total_granted": 3,
  "total_denied": 1,
  "requested_permissions": [
    {
      "permission": "android.permission.CAMERA",
      "granted": true,
      "protection_level": "dangerous",
      "flags": 2
    },
    {
      "permission": "android.permission.RECORD_AUDIO",
      "granted": true,
      "protection_level": "dangerous",
      "flags": 2
    },
    {
      "permission": "android.permission.ACCESS_FINE_LOCATION",
      "granted": false,
      "protection_level": "dangerous",
      "flags": 0
    },
    {
      "permission": "android.permission.INTERNET",
      "granted": true,
      "protection_level": "normal",
      "flags": 2
    }
  ],
  "declared_permissions": [
    {
      "permission": "com.whatsapp.permission.BROADCAST",
      "protection_level": "signature"
    }
  ]
}
```

#### Error Handling:
- `INVALID_ARGUMENT`: `package_name` is missing, empty or not a string.
- `APP_NOT_FOUND`: Specified package is not installed on the device.

---

### 10.6 `get_icon`
Requests the visual application icon.

#### Request Payload:
| Field | Type | Default | Description |
|---|---|---|---|
| `package_name` | `string` | *Required* | Package identifier. |
| `requested_size` | `integer` | `96` | Desired width/height in pixels: a whole number from 16 to 512. |
| `preferred_format` | `string` | `"webp"` | Preferred format: `"webp"` (default, efficient) or `"png"`. |
| `if_none_match` | `string` | `null` | Optional cached `icon_id`. If matched on device, returns `NOT_MODIFIED`. `icon_id` does not depend on size or format, so send it only if the cached file has the same `requested_size` and `preferred_format` as this request. |

#### Request Payload Example:
```json
{
  "package_name": "com.whatsapp",
  "requested_size": 96,
  "preferred_format": "webp",
  "if_none_match": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
}
```

#### Response Flow for `get_icon`:
1. **Cache Hit (`NOT_MODIFIED`)**:
   If `if_none_match` matches the device's current icon hash, the bridge returns a JSON response:
   ```json
   {
     "version": 1,
     "request_id": "<uuid>",
     "type": "response",
     "action": "get_icon",
     "success": true,
     "payload": {
       "not_modified": true,
       "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
     }
   }
   ```
2. **Cache Miss / New Icon (`FRAME_BINARY`)**:
   If the icon must be transmitted, the bridge directly responds with a **`FRAME_BINARY` (`0x02`)** frame containing the binary icon header and raw image bytes.

---

## 11. Binary Frame Design for Icons

To avoid Base64 inflation (~33% size increase and CPU overhead), binary icon transfers use `FRAME_BINARY` (`0x02`).

### 11.1 Binary Frame Structure

```text
 0                   1                   2                   3
 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1 2 3 4 5 6 7 8 9 0 1
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                      Payload Length (32-bit)                  |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
| FrameType=0x02| ReqIdLen (u8) | Request ID (ASCII string)     |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+                               +
|                              ...                              |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
| MimeLen (u8)  | MIME Type (ASCII string, e.g. "image/webp")   |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|         Width (uint16)        |        Height (uint16)        |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
| IconIdLen(u8) | Icon ID Hash (ASCII string, e.g. "sha256:..") |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
|                       Raw Image Bytes ...                     |
+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+-+
```

### 11.2 Field Breakdown

| Field | Type | Size | Description |
|---|---|---|---|
| `Payload Length` | `uint32` | 4 bytes | Length of entire binary frame payload. |
| `Frame Type` | `uint8` | 1 byte | Fixed value `0x02` (`FRAME_BINARY`). |
| `ReqIdLen` | `uint8` | 1 byte | Length of Request ID string (typically 36 for UUIDv4). |
| `Request ID` | `string` | `ReqIdLen` bytes | ASCII correlation UUID matching the originating request. |
| `MimeLen` | `uint8` | 1 byte | Length of MIME type string. |
| `MIME Type` | `string` | `MimeLen` bytes | E.g. `"image/webp"` or `"image/png"`. |
| `Width` | `uint16` | 2 bytes | Actual width in pixels (Big-Endian). |
| `Height` | `uint16` | 2 bytes | Actual height in pixels (Big-Endian). |
| `IconIdLen` | `uint8` | 1 byte | Length of Icon ID hash string. |
| `Icon ID` | `string` | `IconIdLen` bytes | Hash string (e.g. `"sha256:d41d..."`). |
| `Raw Image Bytes`| `bytes` | Remaining bytes | Compressed image file bytes (WebP or PNG). |

- **Normalization**: The Android bridge rasterizes `AdaptiveIconDrawable`, `BitmapDrawable`, or vector drawables to a clean square bitmap with transparent background at the requested size before compressing.
- **Fallback Icon**: If an application has no distinct icon, Android's default package icon is returned. If extraction fails completely, error `ICON_NOT_FOUND` is returned via `FRAME_JSON`.

---

## 12. Error Model

### 12.1 Machine-Readable Error Codes

All error responses use standardized, uppercase string error codes:

| Error Code | Description | Suggested Action |
|---|---|---|
| `INVALID_REQUEST` | Malformed JSON or missing required fields. | Validate request envelope against specification. |
| `UNSUPPORTED_VERSION` | Requested protocol version is not supported by bridge. | Client must adapt or prompt for bridge update. |
| `UNSUPPORTED_ACTION` | Action name is unknown to this bridge version. | Check bridge capabilities before calling. |
| `INVALID_ARGUMENT` | Payload parameters failed validation (e.g. invalid size).| Check parameter types and ranges. |
| `APP_NOT_FOUND` | Specified `package_name` is not installed on device. | Refresh application list. |
| `ICON_NOT_FOUND` | Application exists but icon extraction failed. | Display fallback placeholder icon. |
| `FRAME_TOO_LARGE` | Requested payload would exceed 10 MiB limit. | Reduce query scope or batch request. |
| `TIMEOUT` | Operation on Android timed out. | Retry with longer timeout. |
| `INTERNAL_ERROR` | Unhandled exception in Android bridge service. | Inspect Android Logcat for stack trace. |

### 12.2 Language Independence
The `error.code` is strictly language-independent. The `error.message` may contain technical English details or localized descriptions, but **client logic must branch solely on `error.code`**.

---

## 13. Connection Lifecycle & Resilience

```text
┌──────────────┐          ┌──────────────┐          ┌────────────────┐
│ Disconnected │──(Open)─▶│ Connected /  │──(Close)▶│ Closed/Disposed│
│              │          │ Idle / Ready │          │                │
└──────────────┘          └──────┬───────┘          └────────────────┘
                                 │ ▲
                         (Req)   │ │ (Resp)
                                 ▼ │
                          ┌──────────────┐
                          │ Active Query │
                          │ Processing   │
                          └──────────────┘
```

1. **Connection Initiation**:
   - Client executes `adb forward tcp:<port> localabstract:a11yadbui_bridge`.
   - Client connects TCP socket to `127.0.0.1:<port>`.
   - Client immediately sends `get_capabilities` to confirm handshake.
2. **Idle State & Keepalive**:
   - The connection remains open as long as the device is connected.
   - If idle for > 30 seconds, client may send a lightweight `ping` request.
3. **Service Lifetime on Android**:
   - The bridge runs as a foreground service with a visible notification, and stays up until the user stops it, the process is killed or the device restarts. It does not shut down when idle.
   - A new forward connection does **not** start the service. If the connection fails, run `adb shell am start -n net.tecwindow.a11yadbui.bridge/.MainActivity` and retry.
4. **Reconnection & Device Disconnect**:
   - When the device disconnects (`DeviceDisconnectedEvent` in A11yAdbUI), the TCP socket is closed immediately and forwarded ports are removed via `adb forward --remove`.
   - On reconnection, the connection is re-established transparently in the background.

---

## 14. Security & Trust Model

1. **Trust Perimeter**:
   - Communication occurs strictly between the host PC and the Android device over an authenticated ADB session (USB debugging authorization prompt accepted by the user on the device).
2. **Local Abstract Socket Security**:
   - Android does not restrict who may connect to an abstract socket, so the bridge checks the peer's UID itself. It closes any connection that is not from `shell` or `root` (the ADB daemon) or from the companion app.
   - No external device on the local network can open the abstract socket.
3. **Localhost PC Port Binding**:
   - The desktop client binds port forwarding explicitly to `127.0.0.1` (never `0.0.0.0`).
4. **Data Sensitivity in v1**:
   - Protocol v1 exposes only public application metadata (package names, version codes, public localized labels, and public application launcher icons).
   - No private user data, databases, preferences, or keystrokes are accessible.

---

## 15. Icon Caching Strategy

To avoid redundant icon generation and USB transmission:

1. **Cache Key Generation**:
   - The bridge computes an `icon_id` based on:
     $$\text{icon\_id} = \text{"sha256:"} + \text{SHA256}(\text{package\_name} + \text{version\_code} + \text{last\_update\_time})$$
2. **Client-Side Cache Directory**:
   - Desktop caches icons under:
     `%APPDATA%\tecwindow\a11yAdbUI\cache\icons\<sanitized_device_serial>\<package_name>_<size>.<format>`
3. **Validation Flow**:
   - When `get_apps` returns application items, each item includes `icon_id`.
   - A11yAdbUI checks if a local cache file exists for that size and format, and matches `icon_id`.
   - If the file exists, the icon is loaded from disk immediately without issuing a `get_icon` network request.
   - If missing or outdated, A11yAdbUI issues `get_icon` with `if_none_match: "<old_icon_id>"`.

---

## 16. Accessibility (a11y) Considerations

1. **Screen Reader Pronunciation**:
   - Android labels are returned as clean Unicode strings matching the user's active device language (Arabic, English, etc.).
   - In A11yAdbUI's `AppsTab`, table items set `accessibleName` to `"{label}, {package_name}, {state_label}"`. Screen readers announce the meaningful name first.
2. **High-DPI Icon Rendering**:
   - Low-vision users benefit from high-resolution icons (requesting `128px` or `192px` icons) scaled smoothly on 4K / high-DPI displays.
3. **Zero Android Screen Interaction Required**:
   - The companion Android bridge operates entirely as a background headless service. Screen-reader users on the desktop do not need to navigate the Android screen: the desktop client starts the bridge with `adb shell am start`.

---

## 17. Clean Architecture Integration in A11yAdbUI

The future implementation will map cleanly into A11yAdbUI's Modular Monolith:

```text
src/a11yadbui/
│
├── core/
│   ├── interfaces/
│   │   └── android_bridge.py        # AndroidBridgeClient protocol / interface
│   ├── models/
│   │   └── bridge_models.py         # BridgeCapabilities, BridgeAppItem, IconPayload
│   └── errors/
│       └── bridge_error.py          # BridgeError domain exceptions
│
├── infrastructure/
│   └── android_bridge/
│       ├── protocol.py              # Frame serializer / deserializer (uint32 + uint8)
│       ├── socket_transport.py      # TCP connection over adb forward
│       ├── bridge_client.py         # Concrete AndroidBridgeClient implementation
│       └── icon_cache.py            # Local disk icon caching repository
│
├── application/
│   └── managers/
│       └── package_manager.py       # Enhances package listing with bridge metadata,
│                                    # falling back to ADB pm commands when absent.
│
└── presentation/
    └── tabs/
        └── apps_tab.py              # Renders user-friendly labels and icons in table
```

---

## 18. Testing Strategy

Implementation agents must supply automated tests covering:

### 18.1 Framing & Serialization Tests (`test_bridge_protocol.py`)
- **JSON Framing**: Single frame encode/decode, round-trip equality.
- **Binary Framing**: Binary header packing, byte alignment, multi-byte payload preservation.
- **Stream Fragmentation**: Simulated partial socket reads (e.g. 1 byte per `recv()`).
- **Coalesced Reads**: Multiple frames received in a single socket chunk.
- **Malformed & Oversized Frames**: Length > 10 MiB, negative length, zero-length frame handling.
- **Unicode Resilience**: Multi-byte Arabic and CJK characters encoded/decoded without truncation.

### 18.2 Request/Response Multiplexing Tests (`test_bridge_client.py`)
- **Correlation**: Dispatch 10 concurrent requests and verify each response maps to the exact `request_id`.
- **Out-of-Order Handling**: Mock server returning responses in reverse order.
- **Error Mapping**: Verify bridge error responses deserialize into typed domain exceptions.

### 18.3 Integration & Fallback Tests (`test_package_manager_bridge.py`)
- Verify `PackageManager` queries bridge when available.
- Verify `PackageManager` gracefully falls back to `pm list packages` when bridge is not installed or unreachable.

---

## 19. Complete Protocol Examples

### 19.1 `ping` Interaction

#### Request (`FRAME_JSON` `0x01`):
```json
{
  "version": 1,
  "request_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "type": "request",
  "action": "ping",
  "payload": {
    "timestamp_ms": 1775000000000
  }
}
```

#### Response (`FRAME_JSON` `0x01`):
```json
{
  "version": 1,
  "request_id": "f47ac10b-58cc-4372-a567-0e02b2c3d479",
  "type": "response",
  "action": "ping",
  "success": true,
  "payload": {
    "pong": true,
    "timestamp_ms": 1775000000000,
    "bridge_uptime_ms": 128450
  }
}
```

---

### 19.2 `get_capabilities` Interaction

#### Request:
```json
{
  "version": 1,
  "request_id": "8c59b20b-0441-4cfd-ba69-0268ecb47f7d",
  "type": "request",
  "action": "get_capabilities",
  "payload": {}
}
```

#### Response:
```json
{
  "version": 1,
  "request_id": "8c59b20b-0441-4cfd-ba69-0268ecb47f7d",
  "type": "response",
  "action": "get_capabilities",
  "success": true,
  "payload": {
    "protocol_version": 1,
    "supported_protocol_versions": [1],
    "bridge_version": "1.0.0",
    "bridge_package": "net.tecwindow.a11yadbui.bridge",
    "android_api_level": 34,
    "device_locale": "ar-EG",
    "capabilities": [
      "apps",
      "app_details",
      "icons",
      "icon_caching",
      "permissions"
    ],
    "icon_formats": [
      "webp",
      "png"
    ],
    "max_frame_size": 10485760
  }
}
```

---

### 19.3 `get_apps` Interaction

#### Request:
```json
{
  "version": 1,
  "request_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "type": "request",
  "action": "get_apps",
  "payload": {
    "include_system": false,
    "include_disabled": true,
    "launchable_only": true
  }
}
```

#### Response:
```json
{
  "version": 1,
  "request_id": "6ba7b810-9dad-11d1-80b4-00c04fd430c8",
  "type": "response",
  "action": "get_apps",
  "success": true,
  "payload": {
    "total_count": 2,
    "apps": [
      {
        "package_name": "com.whatsapp",
        "label": "واتساب",
        "version_name": "2.24.5.10",
        "version_code": 2405100,
        "is_system_app": false,
        "is_enabled": true,
        "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
      },
      {
        "package_name": "org.mozilla.firefox",
        "label": "Firefox",
        "version_name": "123.0",
        "version_code": 2016001230,
        "is_system_app": false,
        "is_enabled": true,
        "icon_id": "sha256:cb2765342a3e1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d012"
      }
    ]
  }
}
```

---

### 19.4 `get_app` Interaction

#### Request:
```json
{
  "version": 1,
  "request_id": "2e85a67f-5d07-4229-9e8a-534bc7e49221",
  "type": "request",
  "action": "get_app",
  "payload": {
    "package_name": "com.whatsapp"
  }
}
```

#### Response:
```json
{
  "version": 1,
  "request_id": "2e85a67f-5d07-4229-9e8a-534bc7e49221",
  "type": "response",
  "action": "get_app",
  "success": true,
  "payload": {
    "package_name": "com.whatsapp",
    "label": "واتساب",
    "version_name": "2.24.5.10",
    "version_code": 2405100,
    "is_system_app": false,
    "is_enabled": true,
    "installer": "com.android.vending",
    "code_path": "/data/app/~~aBc123==/com.whatsapp-xyz/base.apk",
    "min_sdk_version": 21,
    "target_sdk_version": 34,
    "first_install_time_ms": 1704067200000,
    "last_update_time_ms": 1709251200000,
    "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
  }
}
```

---

### 19.5 `get_icon` Interaction (Cache Hit)

#### Request:
```json
{
  "version": 1,
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "type": "request",
  "action": "get_icon",
  "payload": {
    "package_name": "com.whatsapp",
    "requested_size": 96,
    "preferred_format": "webp",
    "if_none_match": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
  }
}
```

#### Response (`FRAME_JSON` `0x01`):
```json
{
  "version": 1,
  "request_id": "550e8400-e29b-41d4-a716-446655440000",
  "type": "response",
  "action": "get_icon",
  "success": true,
  "payload": {
    "not_modified": true,
    "icon_id": "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
  }
}
```

---

### 19.6 `get_icon` Interaction (Binary Payload `FRAME_BINARY` `0x02`)

When the icon is transferred, the bridge sends a frame with `FrameType = 0x02`:

```text
[4 bytes length] = 0x0000184F (6,223 bytes payload)
[1 byte type]    = 0x02 (FRAME_BINARY)
[1 byte req_len] = 0x24 (36 bytes)
[36 bytes req_id]= "550e8400-e29b-41d4-a716-446655440000"
[1 byte mime_len]= 0x0A (10 bytes)
[10 bytes mime]  = "image/webp"
[2 bytes width]  = 0x0060 (96)
[2 bytes height] = 0x0060 (96)
[1 byte hash_len]= 0x47 (71 bytes)
[71 bytes hash]  = "sha256:7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069"
[Raw WebP bytes] = <RIFF....WEBPVP8 ...> (6,099 bytes)
```

---

### 19.7 Error Response Examples

#### App Not Found Error (`APP_NOT_FOUND`):
```json
{
  "version": 1,
  "request_id": "a1b2c3d4-e5f6-7890-abcd-ef1234567890",
  "type": "response",
  "action": "get_app",
  "success": false,
  "error": {
    "code": "APP_NOT_FOUND",
    "message": "Package 'com.nonexistent.app' is not installed.",
    "details": {
      "package_name": "com.nonexistent.app"
    }
  }
}
```

#### Unsupported Protocol Version Error (`UNSUPPORTED_VERSION`):
```json
{
  "version": 1,
  "request_id": "00000000-0000-0000-0000-000000000001",
  "type": "response",
  "action": "get_capabilities",
  "success": false,
  "error": {
    "code": "UNSUPPORTED_VERSION",
    "message": "Client requested version 99, but this bridge supports version 1.",
    "details": {
      "supported_versions": [1]
    }
  }
}
```

---

## 20. Future Extension Guidelines

To ensure smooth evolution into future capabilities without breaking v1 clients:

1. **Adding New Actions**:
   - New actions (e.g. `get_permissions`, `get_app_sizes`, `get_running_services`) may be added to Protocol v1 by listing them in `capabilities` under `get_capabilities`.
   - Older clients that do not query those actions will continue working unchanged.
2. **Adding Optional Fields**:
   - New fields may be added to existing JSON response `payload` objects.
   - Clients must ignore unknown fields rather than failing parsing.
3. **Protocol v2 Triggers**:
   - If framing binary headers change or incompatible transport requirements arise, a `version: 2` handshake must be declared.
   - The bridge may support both v1 and v2 simultaneously on the same abstract socket by inspecting the version number in the first frame.
