# ADR 0003: TP-Link Omada controllers; Ruijie (Reyee) deferred

| Field | Value |
| --- | --- |
| Status | Omada: accepted, phase 1 of 2 built. Ruijie: deferred (see below) |
| Date | 2026-12-09 |
| Relates to | SRS 3.4, SDD 6.4 to 6.6, 8.6, FR-141 |

## Context

Everything in SmartHotspot's network layer assumes a MikroTik router: a WireGuard
tunnel per device, a RouterOS set-up script, FreeRADIUS recognising the router by its
tunnel address, and the portal posting the voucher code back to the router's own login
page. Omada access points and gateways are run by an **Omada Controller** (software,
OC200/OC300, or cloud-based); they do not run WireGuard or RouterOS scripts.

TP-Link documents one integration for third-party portals, "External Portal Server"
(FAQ 3231 for Controller 5.0.15 to 6.2.0; document 132060 for 6.2.10 and later):

1. The access point or gateway redirects the client to the controller, which redirects
   it to the external portal with `clientMac`, `apMac`, `ssidName`, `radioId`, `site`,
   `redirectUrl`, `t` (wireless) or `clientMac`, `gatewayMac`, `vid`, `site`,
   `redirectUrl`, `t` (wired); 6.2.10 adds `clientIp`.
2. The portal decides whether the client may go online.
3. The portal logs in as a **Hotspot Operator**
   (`POST /{controller id}/api/v2/hotspot/login`, `name` and `password`), keeps the
   session cookie (`TPOMADA_SESSIONID`, `TPEAP_SESSIONID` before 5.11) and sends
   `result.token` as the `Csrf-Token` header.
4. The portal lets the client online with
   `POST /{controller id}/api/v2/hotspot/extPortal/auth` (`authType` 4, `time` = when
   the authorization ends). `t` and `time` are **microseconds** up to 6.2.0 and
   **milliseconds** from 6.2.10, which also accepts `clientIp`, `originUrl` and the
   optional `totalTrafficLimitBytes`, `downloadRateLimitKbps`, `uploadRateLimitKbps`;
   5.x needs `site`.

## Decision (phase 1, this change)

- `apps/devices/drivers/omada.py`: `OmadaClient` implements steps 3 and 4 exactly as
  documented, for both version ranges, for wireless and wired clients, with checked
  input (MAC addresses in Omada's `AA-BB-...` form, radio 0/1/2, future aware times).
  `OmadaDriver` offers **health** only: a successful operator login means the
  controller answers. Listing and disconnecting sessions are left to the controller
  (the dashboard hides capabilities a driver lacks).
- A device registered with `vendor: "omada"` represents one controller site. Its
  settings (controller URL, controller ID, site, operator name and password, version,
  whether to verify TLS) are stored encrypted in `api_password_enc`, saved with
  `PUT /businesses/{id}/devices/{id}/omada-controller`, which then runs a health
  check; a passing check puts the device online. Set-up scripts and WireGuard peers are
  MikroTik only. `verify_tls: false` exists because many OC200/software controllers use
  self-signed certificates; it is recorded in the audit log.

## Phase 2 (next): selling through the Omada portal flow

Not built here, because it changes how voucher time is counted:

1. Portal: recognise the Omada redirect parameters on `/p/<location>/` and keep them
   with the voucher login or payment.
2. Voucher login and paid activation: after the voucher (or payment) is accepted, call
   `OmadaClient.authorize` with `until` = the end of the voucher's time.
3. Accounting: Omada's external portal sends no RADIUS accounting, while voucher
   usage today comes from `radacct` (first login trigger, `voucher_seconds_left`,
   `usage_rollup`). Phase 2 must record Omada sessions in `radacct` (or a sibling
   table) so time, reports and limits stay right, and must not be closed by
   `close_stale_sessions`, which expects interim updates.
4. Lab check on a real controller of each version range: redirect parameters, the
   `time` unit, and the controller's behaviour when an authorization ends.

The alternative, Omada's "External RADIUS Server" portal, would reuse FreeRADIUS, but
FreeRADIUS identifies routers by their tunnel address and Omada devices have none;
that path needs a site gateway with a tunnel and is left for later.

## Ruijie (Reyee): deferred

Reyee gateways (EG series) take third-party portals through **WISPr + RADIUS**, and
Ruijie Cloud has its own API. Ruijie publishes the WISPr parameters and the Cloud API
to integrators on request, not openly, so neither could be checked for this change.
Building it from guesses would risk a portal that fails on real devices. To add it:

- obtain Ruijie's WISPr parameter list (redirect parameters, login URL, logout) and,
  if wanted, Ruijie Cloud API access;
- decide how the gateway reaches FreeRADIUS (WireGuard or another tunnel from the EG,
  so FreeRADIUS can recognise it by address, as with MikroTik);
- add `ruijie` to `NetworkDevice.Vendor` with a migration, a driver, portal handling of
  the WISPr redirect, and tests; then check it on a lab EG gateway.
