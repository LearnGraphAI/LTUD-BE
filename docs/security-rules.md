# Security Rules

## Configuration and secrets

- Load secrets from environment variables; never hard-code production credentials or commit `.env`.
- Keep `.env.example` limited to variable names and non-secret placeholders.
- Require strong independent application and JWT secrets when authentication is enabled.
- Do not print tokens, passwords, connection strings or sensitive request bodies in logs or error responses.
- Restrict debug mode and Flask's development server to development; never expose the debugger on untrusted networks.
- Use HTTPS and a production WSGI deployment configuration for production.

## Authentication and authorization

- Use the existing JWTManager callbacks for protected endpoints. Check `docs/project/API_CONTRACT.md` and `docs/database/users.md` for current authentication and identity contracts.
- Implement authentication only when requested and supported by approved domain requirements.
- Use vetted password hashing (e.g. Werkzeug password hashing or an approved Argon2 implementation); never store plaintext or reversible passwords.
- Verify JWT signature, expiration and required claims through the configured library.
- Define access/refresh token lifetimes and revocation policy when implementing token flows.
- Enforce authorization for each protected operation, including resource ownership; authentication alone is insufficient.
- Never trust roles, user IDs or ownership claims supplied in untrusted request bodies.
- Default to least privilege; return safe authentication errors and avoid leaking account existence where relevant.

## Input and exposure

- Validate input and allowlist writable/serializable fields to prevent mass assignment and data leaks.
- Use parameterized database queries and bounded input sizes where relevant.
- Add appropriate rate limits for abuse-sensitive endpoints when implementing them.
- Restrict file uploads by actual requirements, size and content validation if introduced.
- Do not enable broad CORS without a browser-client requirement and explicit origin policy.
- Keep Swagger exposure environment-appropriate; restrict or disable public production documentation when required.
- Never weaken authentication, certificate checks or database constraints just to pass tests.

## Operational safety

- Do not access, modify or export production data without explicit authorization.
- Use synthetic test fixtures and separate test configuration.
- Report security-relevant assumptions and unresolved risks in the completion summary.
