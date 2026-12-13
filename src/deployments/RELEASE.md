# How to release

A release builds the four images (`quant-collector`, `quant-gateway`, `quant-api`, `quant-dashboard`) on the laptop, pushes them to
GitHub's registry under one version number, and updates the project on the NAS. Nothing is built
on the NAS.

## On the laptop

1. **Commit everything.** `release.sh` refuses to run on a dirty git tree, so an image always comes
   from a commit you can get back to. The real `docker-compose.yml` is git-ignored: only
   `docker-compose.example.yaml` is committed, and it must keep `CHANGE_ME` for the IBKR login.

2. **Log in to the registry** (once per machine; needs a classic GitHub token with `write:packages`):

   ```bash
   echo "<token>" | docker login ghcr.io -u elena-faillace --password-stdin
   ```

3. **Release** (OrbStack must be running; the Gateway image is slow to build under emulation).
   Run it from the repository root, with the new version number:

   ```bash
   export GITHUB_OWNER=elena-faillace
   ./src/deployments/release.sh 0.1.0
   git push origin main v0.1.0
   ```

   This builds the four `linux/amd64` images, pushes `ghcr.io/elena-faillace/quant-{collector,gateway,api,dashboard}:0.1.0`
   and tags the commit `v0.1.0`.

   For each of the three images `release.sh` runs this (shown for the collector), from the
   repository root, because the Dockerfiles copy files such as `uv.lock` from there:

   ```bash
   docker buildx build --platform linux/amd64 \
     -f src/deployments/collector/Dockerfile \
     -t ghcr.io/elena-faillace/quant-collector:0.1.0 --push .
   ```

   The others are the same with `gateway`, `api` or `dashboard` in place of `collector`. `--platform linux/amd64`
   builds for the NAS's Intel CPU (your Mac is ARM, so OrbStack emulates it), and `--push`
   uploads the image instead of keeping it on the laptop.

4. **Make all four packages pullable.** The NAS pulls anonymously, so on GitHub (profile, Packages, each
   package, Package settings) set them to **Public** for the pull, then back to Private afterwards.
   The Gateway image contains IBKR's installer, so keep the public window short.

## Build locally without pushing (to test before a release)

Same commands, from the repository root, with `--load` (keep the image on the laptop) instead of
`--push`:

```bash
# Collector: a native ARM build for testing. The amd64 build would run under emulation, where
# Polars warns about missing AVX/AVX2 CPU features (the NAS CPU has them).
docker buildx build -f src/deployments/collector/Dockerfile -t quant-collector:dev-arm --load .

# Gateway: must be amd64, because IBKR's installer is x86-only.
docker buildx build --platform linux/amd64 -f src/deployments/gateway/Dockerfile \
  -t quant-gateway:dev --load .
```

## On the NAS (UGREEN Docker app)

1. **First time only:** copy `docker-compose.example.yaml` to `docker-compose.yml` in the project
   folder and replace every `CHANGE_ME` (IBKR paper login, data folder). Check `user:` is the
   NAS user and group that own the data folder (`id`). This file stays on the NAS and is never
   committed.

2. **Every release:** set the new version in **all four** image lines (`quant-gateway:<version>`,
   `quant-collector:<version>`, `quant-api:<version>`, `quant-dashboard:<version>`). They must always match.

3. **Close TWS on the laptop.** Only one session per paper login can be active.

4. **Recreate the project** from the folder holding the compose file. It pulls the images and
   starts the Gateway, the API and the dashboard. The collector waits until the Gateway is healthy ("healthy" means logged
   in), then stays running: it collects at the scheduled time and checks every hour whether the
   latest scheduled run is done, so a missed or failed run is tried again within the hour. For a
   one-off pass, run `collect-bars` in the collector's terminal.

## Check it worked

- The Gateway container reports healthy.
- The collector log shows the summary tables, ending in `N successful, 0 unsuccessful`, and then
  `Next run: ...` (UTC, with the London time in brackets).
- A new file appears in `<data folder>/meta/collector_runs/` after every run.
- `bars/` and `meta/` in the data folder have fresh files.

## Things that went wrong before

- **`Permission denied: '/data/meta'` in the collector:** the data folder isn't writable by the
  collector's user (`user: "1000:10"` in the compose file). Fix the folder's permissions in the
  Files app. UGOS access rules can block a user even when the owner matches.
- **Empty collector log while it runs:** Python buffers its output. `PYTHONUNBUFFERED=1` is set in
  the image and the compose file; before that, the log only appeared when the run ended.
- **`docker login` failing on the NAS:** the NAS home folder isn't writable for the SSH user, so
  the images are pulled anonymously instead (laptop step 4) and no registry login is needed on
  the NAS.
