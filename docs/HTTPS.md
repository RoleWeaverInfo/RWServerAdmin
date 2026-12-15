# HTTPS hosting

The default is private HTTP over SSH. Public access uses an existing Apache TLS endpoint and a dedicated DNS hostname. Setup configures only the dedicated virtual host after explicit `./rwsa https ... --apply`.

Apache overwrites the custom `X-RWSA-Proto` header on the TLS virtual host. Django trusts that header only when a public hostname has been configured. Its allowed hosts are the exact hostname plus loopback names, and its cookies require HTTPS. The application listener remains `127.0.0.1`; do not expose that backend port or route untrusted traffic directly to it. Local shell accounts remain trusted host administrators for this deployment model.

Before applying, obtain a certificate through the host's normal certificate process, check DNS, ensure no existing site uses the hostname, and arrange HTTPS ingress and certificate renewal. The installer does not alter firewall rules or issue certificates. Generated configuration targets Debian/Ubuntu Apache tooling; administrators on other distributions can adapt the generated virtual host through their normal service manager.

After applying, verify externally that HTTP redirects to HTTPS, the certificate is valid, login and logout work, and an authenticated read-only Controls page loads. Check existing sites too. Run `./rwsa check` locally. Mutating game actions still require explicit dashboard review and the operator's own password.

To return to SSH-only hosting, disable this package's Apache site and verify/reload Apache first. Set `hostname` to an empty string in the private `world.json`, then run `./rwsa restart`. Keep all other configuration intact. Sign in anew through the printed SSH tunnel. Do not disable secure cookies while a public proxy still serves the application.

If Apache configuration validation fails during installation, the program restores the previous application mode and removes only the new site it just created. Modules enabled on Apache are left enabled. A failure or interruption during rollback needs host-owner inspection before retrying; no automatic game-service restart is performed.
