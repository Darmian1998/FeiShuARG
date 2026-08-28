# Security policy

FeishuARG creates temporary Feishu chats, documents and collaborator permissions. Treat application credentials, tenant tokens, player identifiers and local game databases as sensitive data.

## Reporting a vulnerability

Please use GitHub private vulnerability reporting when it is available for this repository. Do not include credentials, access tokens, real participant IDs, private workspace content or exploitable details in a public issue.

If a credential may have been exposed, revoke or rotate it in the corresponding Feishu, Volcengine or MiMo console before sharing diagnostic information.

## Deployment expectations

- Keep `.env.local`, SQLite databases, logs and generated media out of Git.
- Request only the Feishu permissions documented in `docs/FEISHU_CAPABILITIES.md`.
- Use consenting test participants and do not derive game secrets from real workspace data.
- Verify cleanup of temporary chats, documents and permissions before production use.
