# Franka Desk REST API

Facts about the Franka Desk web API that this package uses. Franka does not
document this API. The facts come from tests on an FR3 (system version 5.x,
BRx5-8, 2026-11-21). Franka can change the API with a system update.

All requests use HTTPS to the Desk address of the robot. On the FR3, Desk
also answers on the FCI address. Desk uses a self-signed certificate.

## Session

| Request | Body | Result |
|---|---|---|
| `POST /admin/api/login` | JSON `{"login": <user>, "password": <encoded password>}` | `200`, the body is the session string. Send it as cookie `authorization` in all following requests. |
| `POST /admin/api/logout` | — | `200` |

Encoded password: SHA-256 of the UTF-8 string `<password>#<user>@franka`;
the 32 digest bytes as decimal numbers, joined with `,`; this string in
Base64.

## Control token

Only one owner has control of the robot at a time: a Desk user, an FCI
application, or `frankaSafety`.

| Request | Body / header | Result |
|---|---|---|
| `GET /admin/api/control-token` | — | `{"activeToken": null}` or `{"activeToken": {"id": <int>, "ownedBy": <name>, ...}}` |
| `POST /admin/api/control-token/request` | JSON `{"requestedBy": <user>}` | `200`, JSON `{"id": <int>, "token": <string>}` |
| `POST /admin/api/control-token/request?force` | as above | Request with physical access confirmation |
| `DELETE /admin/api/control-token` | JSON `{"token": <token>}` | `200`: token released |
| `POST /admin/api/control-token/fci` | JSON `{"token": <token>}` | `200`: FCI mode active |

- If nobody has control, the requested token is active at once.
- If another owner has control, the token is active only after a
  confirmation: the owner confirms in Desk (normal request), or a person
  presses the confirm button (blue circle) on the Pilot (forced request).
- Desk cancels a pending request after about 20 s. A client that waits
  longer must release the token and send a new request every 20 s.
- The token is active when the `id` of `activeToken` is the own `id`.
- `frankaSafety` has control when the 24 h self-test is overdue. Only a
  forced request with the Pilot button takes control from it.

## Safety self-test (TD2)

The FR3 needs a self-test every 24 h. Both requests need header
`X-Control-Token: <token>`.

| Request | Result |
|---|---|
| `POST /admin/api/safety/recoverable-safety-errors/acknowledge?error_id=TD2Timeout` | `200`/`204`: acknowledged; `424` with `NoAckRequired` or `404`: nothing to acknowledge |
| `POST /admin/api/safety/td2-tests/execute` | `200`/`204`: started; `424`: not possible now (for example not due) |

Desk has no request for the end of the test. It takes about 2 min on the
FR3.

## Brakes (FR3)

Header `X-Control-Token: <token>`, multipart part `force` (file name `force`,
content `True` or `False`). Tested: unlock with `True`, lock with `False`. The meaning of
`force` is not known.

| Request | Result |
|---|---|
| `POST /desk/api/joints/unlock` | `200`: brakes open (about 15–25 s) |
| `POST /desk/api/joints/lock` | `200`: brakes closed |
