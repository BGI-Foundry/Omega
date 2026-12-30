# Reference - Memory Migration

Starting with v0.3.0, the launcher no longer copies the `omegaclaw-memory` volume to `omega-memory`.

If you already run v0.1.20 or later and your memory is in `omega-memory`, you do not need to move your memory. However, if an earlier launcher started copying `omegaclaw-memory` to `omega-memory` and the copy was interrupted before it finished, follow the [v0.2.1 recovery guide](https://github.com/BGI-Foundry/Omega/blob/v0.2.1/docs/reference-memory-migration.md#recovering-an-interrupted-memory-migration) before you upgrade. Use the v0.2.1 launcher and the v0.2.1 image, even if an older version started the copy. The launcher in v0.3.0 and later does not detect an incomplete copy.

If you upgrade from v0.1.19 straight to v0.3.0 or later, the agent starts with empty memory, and the old volume is left untouched. To keep your memory, use one of the two paths below.

Both paths expect that there is no `omega-memory` volume yet. If you have already started v0.3.0 or later, that volume exists and holds the memory of the new agent. If you need anything from it, [export it](./reference-memory-portability.md#export) first. Then remove the new container and this volume with `docker rm -f omega` and `docker volume rm omega-memory`.

Neither path copies `tg_prompt.txt` or any file whose name starts with `prompt` and ends with `.txt`. If you changed a prompt or added your own prompt file, copy it out of the old volume before you remove that volume.

Channel bindings from v0.1.19 are not carried over. After the upgrade, [bind the channel owner and groups again](./reference-channels.md#upgrading-docker-installations-from-0124-or-earlier).

## Upgrade through v0.2.1

The v0.2.1 launcher copies the memory for you. Get this launcher from the `v0.2.1` tag and start the `v0.2.1` image. Use the same provider, embedding provider and channel as before, and export the same API key and channel token.

```sh
git clone --depth 1 --branch v0.2.1 https://github.com/BGI-Foundry/Omega.git omega-v0.2.1
cd omega-v0.2.1
export ASI_API_KEY="<your key>"
export TG_BOT_TOKEN="<your token>"
scripts/omega start -d singularitynet/omega:v0.2.1 -p ASICloud -t telegram
```

If you prefer the interactive launcher, run this instead:

```sh
curl -fsSL https://github.com/BGI-Foundry/Omega/raw/refs/tags/v0.2.1/scripts/omega | bash -s -- singularitynet/omega:v0.2.1
```

Wait for `Memory copied` and do not interrupt the launcher or Docker before it appears. Check that the agent remembers its previous data. Then upgrade to v0.3.0 or later as usual.

## Copy the volume manually

Do this before the first start of v0.3.0 or later.

1. Stop the old container.

   ```sh
   docker stop omegaclaw
   ```

2. Check which volumes exist. The first command must succeed. The second one must fail with `no such volume`. If `omega-memory` exists, do not copy over it, because it may hold the memory of a new agent.

   ```sh
   docker volume inspect omegaclaw-memory
   docker volume inspect omega-memory
   ```

3. To copy the memory, use the image of the version you are upgrading to. Docker fills the new `omega-memory` volume with the files and permissions from the image, and the command then copies your files over them. The old volume is mounted read-only. Old prompt files are skipped. Keep the terminal open until the command prints `Copy finished`.

   ```sh
   image="singularitynet/omega:<tag>"
   docker run --rm --user 0:0 --network none --entrypoint sh \
     --volume omegaclaw-memory:/from:ro \
     --volume omega-memory:/PeTTa/repos/Omega/memory \
     "$image" -c 'list=$(mktemp) && cd /from && find . -mindepth 1 -maxdepth 1 ! -name "prompt*.txt" ! -name tg_prompt.txt > "$list" && while IFS= read -r entry; do rm -rf "/PeTTa/repos/Omega/memory/$entry" && cp -a "$entry" /PeTTa/repos/Omega/memory/ || exit 1; done < "$list" && echo "Copy finished"'
   ```

   If the command does not print `Copy finished`, remove the incomplete volume with `docker volume rm omega-memory` and run the command again.

4. Start the agent with the launcher of the new version, keeping the same embedding provider. Check that it remembers its previous data.

5. Only after that, remove the old container and volume.

   ```sh
   docker rm omegaclaw
   docker volume rm omegaclaw-memory
   ```
