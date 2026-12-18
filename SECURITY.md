# Security policy

## Reporting a vulnerability

Please report security issues privately through [GitHub security advisories](https://github.com/1n1t6Sh3ll/Aparece/security/advisories/new). Do not open a public issue. Include steps to reproduce and the impact you expect.

## How the app is hardened

- **Outbound fetching** (`api/safe_fetch.py`): only http(s) URLs are fetched. Private, loopback, link-local and cloud-metadata addresses are blocked, and so are redirects to them. Responses have size and time limits.
- **Secrets**: API keys are read from the environment or the host's secret store only. `.env` and `.env.*` are excluded from git and from the Docker image.
- **Spend caps**: every paid AI call has a per-request cap and a per-day cap, plus rate limits.
- **Container**: the app runs as a non-root user (uid 10001). docker-compose binds to `127.0.0.1` only.
- **Web app sign-in**: profile keys live in an HttpOnly, SameSite=Strict cookie, so page scripts cannot read them. Keys that older versions saved in `localStorage` are moved into the cookie once, then erased.
- **Browser extension**: it inserts page and API text with `textContent`, never `innerHTML`. It only sends the profile token over https, or over http to localhost.
- **CI**: workflows run with least-privilege `permissions`. Tests run offline and make no paid calls.

## Known limits

- The paid routes have no login. If the app is public, put it behind your host's access control.
- Monitoring manage tokens (`pl.manage`) are still kept in the browser's `localStorage`.
