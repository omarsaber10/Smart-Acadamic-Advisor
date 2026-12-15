# Security

- Never commit `.env`. Copy `.env.example` and keep real keys local.
- If a key was ever pushed, revoke it at the provider immediately; deleting the commit is not enough.
- The demo accounts (`advisor_admin` / `advisor123`, student number = password) are for the synthetic dataset only.
- The LLM only has read-only tools; registration and approvals always go through validated API endpoints.

To report a problem, open a private security advisory on this repository.

