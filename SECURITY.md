# Security policy

## Reporting a vulnerability

Please do not open a public issue for a security problem. Use GitHub's private
vulnerability reporting for this repository (Security tab -> Report a
vulnerability), or contact the maintainer privately through GitHub.

Include the affected version, the deployment mode (Docker image, source,
platform), a reproduction, and the impact. Do not include real credentials,
personal library files, or private host addresses in the report.

## Supported versions

Security fixes target the latest `main` branch and the latest published image
`ghcr.io/silentjma/kindle-novel-bridge:latest`.

## Deployment security

Novel Bridge has **no authentication**. It is designed for a trusted LAN.

- Do not port-forward `8765` to the internet.
- Put it behind a VPN or an authenticated reverse proxy if it must be reached
  remotely.
- Do not expose the `/data` volume or the OPDS library publicly.
- The public image needs no registry token. Do not store a broad-scope GitHub
  PAT in the container or the host's Docker configuration.
- Treat downloaded EPUBs and crawled source content as untrusted data.
- Keep the host, Docker, and the image updated.

## Scope

Reports about the wrapper server, the web UI, the OPDS feed, the build, and
the documented deployment are in scope. Vulnerabilities in
`lightnovel-crawler` or third-party providers should also be reported upstream;
we will coordinate where practical.
