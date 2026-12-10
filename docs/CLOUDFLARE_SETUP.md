# Cloudflare Workers AI setup

This guide configures the FLUX.1 [schnell] image API for Horror Studio.

## Create the free account and API token

1. Sign in to the Cloudflare dashboard.
2. Open **Workers & Pages → Workers AI**.
3. Choose **Use REST API**.
4. Create the Workers AI API token from the supplied template. If creating a custom token, grant **Workers AI - Read** and **Workers AI - Edit**.
5. Copy the Account ID shown on the Workers AI page.
6. Store both values in the private environment of the eventual hosting service as:
   - `CLOUDFLARE_ACCOUNT_ID`
   - `CLOUDFLARE_API_TOKEN`

Never send the token in Telegram or this chat, and never commit it to GitHub. Rotate it immediately if it is exposed.

## Model and free allowance

Default model: `@cf/black-forest-labs/flux-1-schnell`.

Cloudflare currently documents a Workers AI Free allocation of 10,000 Neurons per day, resetting at 00:00 UTC. FLUX.1 schnell usage is priced by 512×512 tiles and inference steps. Therefore there is no single guaranteed number of images per day: dimensions/tiles and steps affect consumption. Check the Workers AI usage dashboard after the first real image test.

The app defaults to 4 steps. `CLOUDFLARE_IMAGE_STEPS` may be set from 1 through 8. Do not enable a paid plan or billing upgrade unless the owner explicitly chooses it.

## First API smoke test

After the token is stored privately, run the provider test from the deployed environment. Do not paste the token into source code, GitHub issues, or chat. A successful test should create a JPEG/PNG file in the scene asset directory.

The repository adapter is not yet a deployed or end-to-end tested service. A successful image API call alone does not mean the story, narration, rendering, Telegram, or YouTube publishing pipeline is complete.
