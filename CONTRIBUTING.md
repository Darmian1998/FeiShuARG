# Contributing

## Branches

- `main` is reserved for reviewed, releasable versions.
- `develop` is the current integration branch.
- New work should use a short-lived `feature/*` or `fix/*` branch and merge through a pull request.

## Local setup

1. Create a Python 3.11 or newer virtual environment. Python 3.12 is recommended.
2. Install `requirements.txt`.
3. Copy `.env.example` to `.env.local` and fill in local credentials.
4. Run `python -m unittest discover -s tests` before opening a pull request.

Never commit Feishu credentials, API keys, access tokens, participant identifiers, SQLite databases, logs or real workspace content.
