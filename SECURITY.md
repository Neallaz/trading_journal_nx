# Security

The app is a **single-user, local tool**. By default it only listens on `127.0.0.1` and rejects requests with a foreign `Host` header
(protection against DNS-rebinding). With `--lan` it listens on your network and requires an access token (cookie after first login,
or `Authorization: Bearer`). The token travels in clear text over plain HTTP, so use `--lan` only on networks you trust, or put it behind
HTTPS (VPN such as Tailscale, a reverse proxy, a tunnel). Do not expose it directly to the internet.

Custom indicator scripts run in a Web Worker in *your own* browser; only import scripts you understand.

**Reporting a vulnerability:** please open a private security advisory on the repository (Security tab -> "Report a vulnerability"), or contact the maintainers privately. Do not post exploit details in public issues.
