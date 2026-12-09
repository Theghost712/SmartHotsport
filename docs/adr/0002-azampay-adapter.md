# ADR 0002: AzamPay as the first real mobile money aggregator

| Field | Value |
| --- | --- |
| Status | Accepted (phase 4); needs a sandbox run before go-live (see "To check") |
| Date | 2026-12-09 |
| Relates to | SDD 7.1 to 7.5, 8.4, 8.5, FR-076, FR-155, FR-156, NFR-017 |

## Decision

`apps/payments/providers/azampay.py` implements the provider interface for AzamPay,
the gateway of AzamPay Tanzania Limited. Each business uses its own AzamPay app
(payment model A): app name, client ID, client secret, API key (`X-API-Key`) and,
optionally, the callback password set in the AzamPay portal.

| Interface | AzamPay |
| --- | --- |
| `verify_merchant` | Token from `POST {auth}/AppRegistration/GenerateToken`, then `GET {checkout}/api/v1/Partner/GetPaymentPartners` to prove the API key. |
| `start_payment` | `POST {checkout}/azampay/mno/checkout` with `accountNumber` (`255...`), `amount` (whole TZS as text), `currency` `TZS`, `externalId` (our reference), `provider` (network) and `additionalProperties`. |
| `verify_callback` | AzamPay posts to the callback URL registered in its portal. See "Callbacks". |
| `query_status` | The last verified callback for this business and reference. See "No status API". |
| `refund` | Refused with instructions: refund from the AzamPay portal, then record a manual refund. |
| `fetch_report` | `ProviderError`: AzamPay has no daily report API; the run is recorded as an error and the day is reconciled against the AzamPay portal statement. |

The network is read from the number with libphonenumber's carrier data, not a
hand-kept prefix list: Vodacom to `Mpesa`, Airtel to `Airtel`, Yas (formerly Tigo,
including former Zantel ranges) to `Tigo`, Halotel (Viettel) to `Halopesa`. TTCL and
any network AzamPay does not take fail the start with a clear error.
`AZAMPAY_OPERATORS` lists the providers a deployment allows.

Tokens are cached per business until 60 seconds before they expire (at most 50
minutes). A 401 from the checkout API drops the token and retries once.

## Callbacks

An AzamPay callback carries `utilityref`, `externalreference`, `transactionstatus`,
`amount`, `operator`, `msisdn`, `reference`, `transid`, `mnoreference`, `clientId`,
`password` (when one is set in the portal), and, where AzamPay signs callbacks, a
`signature`. It carries no timestamp. Three checks decide whether to trust it:

1. **Business token in the URL** (always). Each business registers
   `/webhooks/payments/azampay/<merchant id>.<token>/`, where the token is
   `HMAC-SHA256(AZAMPAY_CALLBACK_SECRET, "azampay-callback:<merchant id>")`. A missing
   or wrong token is rejected with 401 before the body is read. The dashboard shows the
   URL on the merchant account page; `manage.py azampay_callback_url <business id>`
   prints it too.
2. **RSA signature** (when `AZAMPAY_CALLBACK_PUBLIC_KEY` is set). PKCS#1 v1.5 over
   `utilityref + externalreference`, SHA-256 by default
   (`AZAMPAY_CALLBACK_SIGNATURE_HASH`). With the key set, an unsigned callback is
   rejected.
3. **Callback password and client ID** (when present). If the business saved a
   callback password, the callback must carry the same one; if the callback names a
   client ID, it must be the business's. These are checked in `query_status`, where
   the business's details are at hand, so a failing callback never makes a sale.

Callback state is cached under the business taken from the URL token, and
`query_status` reads only its own business's state, so a token for one business can
never confirm another business's payment. A success is never overwritten by a later
callback. Duplicate callbacks are caught by the existing `(provider, event_id)`
constraint. Passwords and signatures are never stored in `payment_events`.

## No status API

AzamPay's transaction status endpoint covers disbursements, not checkout
collections, so it cannot confirm a purchase. `query_status` therefore answers from the
verified callback (Pending until one arrives). `handle_callback` already confirms
every callback through `query_status`, and the portal poll does the same, so the
purchase flow is unchanged. A callback that arrives after the five-minute expiry still
completes the sale, as with any provider.

## Alternatives rejected

- **Calling the disbursement status endpoint for checkouts.** Its answers for
  collections are undocumented; reading "not found" as a failure would tell a customer
  who paid that they were not charged.
- **A single platform-wide callback secret.** Every business owner would see it when
  registering the URL, and could post callbacks under any business.
- **Refunds through disbursement.** That moves the business's money with an API whose
  checkout semantics are not documented. Refunds stay manual until AzamPay offers a
  refund API.

## NFR-017 deviation

NFR-017 asks for signed callbacks no older than five minutes. AzamPay callbacks have no
timestamp, so the age check cannot apply; replays are harmless because callbacks are
deduplicated and a payment is final once successful. The signature check applies as
soon as `AZAMPAY_CALLBACK_PUBLIC_KEY` is set.

## To check in the AzamPay sandbox before go-live

1. The auth and checkout base URLs shown for the app (defaults:
   `authenticator-sandbox.azampay.co.tz` / `sandbox.azampay.co.tz`, production
   `authenticator.azampay.co.tz` / `checkout.azampay.co.tz`). Override with
   `AZAMPAY_AUTH_URL` and `AZAMPAY_CHECKOUT_URL` if AzamPay shows others.
2. That the callback keeps the full registered path, including the token.
3. Which field echoes `externalId` (`utilityref` or `externalreference`); the adapter
   accepts either and prefers the one shaped like a SmartHotspot reference.
4. The exact `transactionstatus` words. `success` sells; failure words (`failure`,
   `failed`, `cancelled`, ...) fail the payment; anything else is recorded and changes
   nothing.
5. Whether AzamPay signs callbacks for the app, and its public key and hash. If so,
   set `AZAMPAY_CALLBACK_PUBLIC_KEY`.
6. Whether the app's contract covers M-Pesa (`Mpesa`); if not, remove it from
   `AZAMPAY_OPERATORS`.

## Configuration

```
PAYMENT_PROVIDERS=azampay=apps.payments.providers.azampay.AzamPayProvider
AZAMPAY_ENVIRONMENT=sandbox            # or production
AZAMPAY_CALLBACK_SECRET=<long random>  # required in production
AZAMPAY_CALLBACK_BASE_URL=https://<public host>   # defaults to PORTAL_BASE_URL
AZAMPAY_OPERATORS=Airtel,Tigo,Halopesa,Mpesa
AZAMPAY_CALLBACK_PUBLIC_KEY=           # PEM, \n allowed for newlines
AZAMPAY_CALLBACK_SIGNATURE_HASH=sha256
AZAMPAY_TIMEOUT_SECONDS=20
```
