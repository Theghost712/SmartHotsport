# ADR 0001: Router RADIUS secrets encrypted with pgcrypto

| Field | Value |
| --- | --- |
| Status | Accepted (phase 2) |
| Date | 2026-12-05 |
| Relates to | SDD 5.2 (`network_devices.radius_secret_enc`), SDD 10.4, FR-025, FR-139, NFR-039 |

## Decision

Each router's RADIUS shared secret is stored in `network_devices.radius_secret_enc`,
encrypted with PostgreSQL's `pgp_sym_encrypt` using the key in `RADIUS_SECRET_KEY`.
FreeRADIUS reads it through `radius_client_secret(address, key)` when a router first
contacts it; Django reads it the same way to send Disconnect requests.

## Alternative rejected

Encrypting the secret with the application's AES-256-GCM helper (`apps.core.crypto`),
like the other secrets. FreeRADIUS cannot decrypt that format, and it needs the secret
to check every packet from the router.

## Reason

NFR-039 requires secrets encrypted at rest with a key stored outside the database.
`RADIUS_SECRET_KEY` lives only in the environment of Django and FreeRADIUS, never in
the database or the repository, so a stolen database copy does not reveal secrets.

## Consequences

- Two encryption formats: AES-GCM (API passwords, payment credentials, setup scripts)
  and pgcrypto (RADIUS secrets only).
- The key appears in the text of FreeRADIUS's lookup query. PostgreSQL statement
  logging (`log_statement`) must stay off for the FreeRADIUS role, and FreeRADIUS debug
  mode (`-X`) must not run in production with logs kept.
- The key must use only letters and digits, because it is placed inside a SQL string.
- Rotating the key: decrypt every secret with the old key and encrypt it with the new
  one in one transaction (`UPDATE network_devices SET radius_secret_enc =
  pgp_sym_encrypt(pgp_sym_decrypt(radius_secret_enc, :old), :new)`), then restart
  FreeRADIUS and Django with the new key.

# ADR 0002: Accounting updates match on the unique session ID only

| Field | Value |
| --- | --- |
| Status | Accepted (phase 2) |
| Relates to | SDD 5.2 (radacct), NFR-050 |

SDD 5.2 says SmartHotspot's accounting queries match on both `acctuniqueid` and
`acctstarttime`, the partitioned table's unique key. Interim and Stop packets do not
carry the start time, so FreeRADIUS's update queries match on `acctuniqueid` with
`acctstoptime IS NULL`, served by a partial index in every monthly partition. The
unique key still prevents duplicate Starts (`ON CONFLICT DO NOTHING`).
