# Spoolman

**Optional · Administrator/staff setup**

Use this when you already run [Spoolman](https://github.com/Donkie/Spoolman) or [Spoolman-NG](https://github.com/sherrmann/Spoolman-NG) and want to synchronise spool information. MakerVault works without either service.

## Connect

1. Open **Settings → 3D Printing** and find Spoolman.
2. Enable the integration and enter the server URL, for example `http://192.168.1.60:7912` or `https://spoolman.example.com/spoolman`.
3. Select the authentication method configured on your server. Leave it set to **None** for an unauthenticated instance.
4. Start with **External → MakerVault** if you want to import existing Spoolman inventory.
5. Choose **Save**, then **Test connection**. The test reads the active spool inventory and server information; a public health check alone is not sufficient.
6. Run **Sync now** and inspect the status, resulting spools and any review requests.
7. After the first result is correct, enable **Scheduled sync**, choose an interval and save.

The URL must be reachable from the MakerVault container. `localhost` there refers to MakerVault's own container, not your host or another container. Use a reachable server address or a deliberately configured shared Docker network.

Do not include credentials, query parameters or fragments in the URL. For authenticated connections use HTTPS, particularly for hostnames and all public internet connections. Plain HTTP is only accepted in authenticated mode with an explicit private-network IP address. Even on your LAN, prefer HTTPS so credentials cannot be intercepted.

## Authentication

Existing integrations continue with **None** without reconfiguration. Only fields for your chosen method are needed.

| Server configuration | MakerVault authentication method | Notes |
| --- | --- | --- |
| Standard Spoolman, unauthenticated | None | No credentials required. |
| Spoolman-NG, unauthenticated | None | No credentials required. |
| Spoolman-NG with a shared machine token | API key / Bearer token | Sends the saved token as an HTTP bearer credential. |
| Spoolman-NG with native user accounts | Username and password | Obtains and renews an authenticated API session automatically. |
| A compatible OAuth-protected API gateway | OIDC / OAuth 2.0 | Uses machine-to-machine client credentials, not an interactive sign-in. |
| Browser-only proxy sign-in or unsupported authentication challenge | Not supported directly | Provide a properly secured machine-accessible API route instead. |

Native authentication behaviour is based on [Spoolman-NG's v2026.12.1 source](https://github.com/sherrmann/Spoolman-NG/tree/8eccaa452e9ee8b061d92e3a52f60d8a3a0875c0). Provider and proxy compatibility depends on their actual configuration; the OAuth option is not a claim of qualification for every Authentik, Keycloak, Authelia or other installation.

### API key / Bearer token

For a native Spoolman-NG installation, configure `SPOOLMAN_API_TOKEN` using the service's supported configuration mechanism. Refer to the [Spoolman-NG installation and security documentation](https://github.com/sherrmann/Spoolman-NG/blob/8eccaa452e9ee8b061d92e3a52f60d8a3a0875c0/docs/installation.md) for details.

In MakerVault choose **API key / Bearer token**, paste the token in the secret field, then save and test the connection. Enter the token itself, without the `Bearer` prefix; MakerVault adds the appropriate Authorization header.

Spoolman-NG's shared token grants administrator access. It is independent of individual user accounts and remains valid until it is changed or removed on the server. Keep it private and rotate it if exposed. For import-only integrations with a native account server, consider a dedicated read-only user instead.

### Username and password

Choose **Username and password** when your Spoolman-NG server uses its own local user accounts. Enter a dedicated account's username and password, then save and test. Do not enter credentials for the reverse proxy's interactive login page.

MakerVault uses the native `POST /api/v1/auth/login` API and sends the resulting bearer session with inventory requests. Spoolman-NG v2026.12.1 issues seven-day sessions; MakerVault renews the session and can recover from an expired or invalidated session without requiring a browser sign-in. Repeated login failures are backed off rather than continuously retrying an incorrect password.

For a read-only account, select **External → MakerVault**. Export and bidirectional sync require write access. A successful read-only test is not evidence of permission to write.

### OIDC / OAuth 2.0 client credentials

Use this option if your reverse proxy or API gateway accepts OAuth 2.0 machine access tokens from a compatible identity provider.

Create a dedicated confidential client with the client-credentials grant permitted and access limited to the intended API. Configure:

- **Issuer URL:** the provider's HTTPS issuer, not its browser login page. MakerVault uses the issuer's OpenID Connect discovery document. The advertised issuer must match the configured issuer, and the token endpoint must use the same HTTPS origin.
- **Client ID** and **Client secret:** the credentials for that machine client.
- **Scopes:** optional, space-separated values required by the provider.
- **Audience:** optional, where the provider accepts this parameter and requires a particular API audience.

Save and test. MakerVault obtains an access token and renews it automatically. The provider and gateway must support bearer-token access to the inventory API; providers that require interactive authentication, a browser session, passkeys, or a different machine authentication mechanism are not supported by this configuration.

Spoolman-NG does not itself turn an arbitrary identity-provider access token into a local account session. If both your reverse proxy and Spoolman-NG enforce authentication, the proxy must safely validate the incoming machine token and supply the appropriate upstream credential to Spoolman-NG. MakerVault sends one Authorization header. It does not try to send two bearer tokens, bypass authentication or automate interactive login challenges. Only the trusted gateway should be able to reach a backend protected at the gateway; do not leave an unauthenticated backend publicly accessible.

### Reverse proxy and subpath setup

Use the actual externally reachable Spoolman base URL, including the configured subpath if applicable. For example, enter `https://spoolman.example.com/spoolman` when Spoolman is served under `/spoolman`. MakerVault appends API paths to this base.

The proxy must route the API to the service without stripping a prefix that Spoolman expects, and preserve the Authorization header when native authentication is used. Configure trusted TLS certificates; MakerVault will not disable certificate verification. Requests are not followed through redirects, including login-page redirects, to avoid sending credentials to an unintended destination.

Spoolman-NG may also be used by other clients such as Moonraker. Configuring MakerVault does not configure those clients; verify their authentication support separately before changing the server's security policy.

### Rotate or remove credentials

Stored secrets are encrypted server-side using key material separate from the database. A saved secret is never returned to the browser. To rotate it:

1. Configure the replacement credential on the Spoolman server or identity provider.
2. Enter the replacement in MakerVault, save and test.
3. Confirm an appropriate manual sync, then resume scheduled sync if paused.

Use the clear-credential control to remove a saved secret, or choose **None** deliberately when your server no longer requires authentication. After changing the destination URL, login identity or client identity, enter the appropriate credential for the new configuration. Keep your MakerVault application secret safe when backing up and restoring the installation; a different key cannot decrypt saved credentials.

## Choose the direction deliberately

| Direction | Intention |
| --- | --- |
| External → MakerVault | Import from Spoolman |
| MakerVault → external | Export supported changes to linked, active Spoolman spools |
| Bidirectional | Synchronise supported data in both directions |

Export and bidirectional modes can change the external service. Back up existing records before using them. They are not a blanket promise that every field is mirrored in both directions.

MakerVault keeps its existing filament identity, placement, notes and status authoritative rather than silently replacing them with remote values. New imports may inherit remote location information. Review the results of the first sync before enabling a recurring schedule.

Only active Spoolman spools are imported or updated. Synchronisation does not unarchive remote spools or remove existing MakerVault records when their remote partner is archived or deleted. If you delete a linked spool in MakerVault, it stays excluded from future imports unless you explicitly reset ignored imports in the integration settings. Authentication errors stop the affected sync instead of treating failed reads as an empty inventory.

Spoolman synchronisation and **filament catalogue matching are separate features**. Spoolman sync deals with physical spool records in your Spoolman service. The MakerVault filament catalogue uses SpoolmanDB as a primary reference source alongside verified supplemental manufacturer-backed entries and technical-source enrichment. A spool can therefore be linked to Spoolman while its filament product is still **Unmatched**, or vice versa. The authenticated client secures MakerVault's existing Spoolman inventory operations; it does not add new remote vendor, RFID scanner, tag-writing or WebSocket workflows.

## Resolve possible duplicates

Choose **Review … possible duplicates** when offered. Compare physical spool identity, weight, product and any RFID/UID. Then choose one action:

- Link the matching existing MakerVault spool.
- Import as a genuinely new spool, using an existing or detected filament product.
- Ignore the remote spool.

Material and colour alone are insufficient evidence that two entries represent the same reel. Ignored imports can be reconsidered using the offered control.

## Connection problems

Check Spoolman's availability, its URL/port and network access from the MakerVault host/container. A working browser connection from your laptop does not prove that the container can reach it, or that it can access an authenticated API.

| Error | What to check |
| --- | --- |
| Cannot connect or resolve the host | The address, port, container networking and DNS. |
| Invalid or expired credentials | The authentication method, saved credential and server configuration. Rotate or replace the credential if needed. |
| Recent authentication failures | Fix incorrect credentials; allow the retry backoff to expire before another test. |
| Permission denied | The account's permissions and sync direction. A read-only account can import, not export. |
| Authentication unsupported or rejected | The selected method and the server's supported API login or machine credential grant. |
| Unexpected API response | The server URL, required reverse-proxy subpath, and whether the API is returning JSON rather than a login page. |
| Redirect | Enter the final service URL directly and ensure the machine-accessible API does not require an interactive proxy sign-in. |
| TLS validation failure | Certificate name, validity and trust chain as seen from the MakerVault container. |

Check the connection status, detected server version (when available) and last integration error before changing mappings or repeating imports. Do not share credentials or unredacted configuration exports when reporting a problem.

<figure markdown>
  ![Example 3D Printing integration settings showing Spoolman, SimplyPrint, Creality CFS and planned multi-material adapters.](../assets/screenshots/printing-integrations.png)
  <figcaption>Example integration settings from an earlier release; authentication fields appear in the updated Spoolman card.</figcaption>
</figure>
