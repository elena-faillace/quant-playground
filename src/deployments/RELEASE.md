# How to release

A release builds the two images (`quant-collector`, `quant-gateway`) on the laptop, pushes them to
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

   This builds both `linux/amd64` images, pushes `ghcr.io/elena-faillace/quant-{collector,gateway}:0.1.0`
   and tags the commit `v0.1.0`.

4. **Make both packages pullable.** The NAS pulls anonymously, so on GitHub (profile, Packages, each
   package, Package settings) set them to **Public** for the pull, then back to Private afterwards.
   The Gateway image contains IBKR's installer, so keep the public window short.

## On the NAS (UGREEN Docker app)

1. **First time only:** copy `docker-compose.example.yaml` to `docker-compose.yml` in the project
   folder and replace every `CHANGE_ME` (IBKR paper login, data folder). Check `user:` is the
   NAS user and group that own the data folder (`id`). This file stays on the NAS and is never
   committed.

2. **Every release:** set the new version in **both** image lines (`quant-gateway:<version>`,
   `quant-collector:<version>`). The two must always match.

3. **Close TWS on the laptop.** Only one session per paper login can be active.

4. **Recreate the project** from the folder holding the compose file. It pulls both images and
   starts the Gateway. The collector waits until the Gateway is healthy ("healthy" means logged
   in), runs one pass and exits. To collect again, start the collector container.

## Check it worked

- The Gateway container reports healthy.
- The collector log shows the summary tables, ending in `N successful, 0 unsuccessful`.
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
