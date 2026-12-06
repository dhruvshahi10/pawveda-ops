# Keeping the Instagram token alive (5 minutes, once)

The publisher's `IG_TOKEN` lasts 60 days and was set on about 20 Oct 2026, so it stops working around **19 Dec 2026**.
The `token-guard` workflow can refresh it for another 60 days, twice a week, forever, but only if it is allowed to
save the new value. To allow that:

1. GitHub → your avatar → Settings → Developer settings → Personal access tokens → **Fine-grained tokens** → Generate new token.
2. Name `pawveda token guard`. Expiration: the longest offered. Repository access: **Only select repositories → pawveda-ops**.
3. Permissions → Repository permissions → **Secrets: Read and write**. Nothing else. Generate, copy it.
4. pawveda-ops → Settings → Secrets and variables → Actions → New repository secret. Name `SECRETS_PAT`, paste, save.
5. Actions → token-guard → Run workflow. The log should say "IG_TOKEN refreshed and saved; valid 60 days".

The Anthropic key (`ANTHROPIC_API_KEY`, for the comment desk) also expires about 19 Dec. Make a new key in the
Anthropic console and paste it over the old secret; without it every comment is held instead of answered.
