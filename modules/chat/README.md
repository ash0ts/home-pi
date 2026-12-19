# Private chat on your Pi

With Tailscale connected, open your [Library bookmark](../anime/README.md#one-bookmark)
on an approved device. Tap **Chat**, type a short question in **Message** and
tap **Send**. Try “Give me a three-item packing list for a flight.” No extra
account or app is needed. The phone needs a connection to the Pi.

The conversation stays in this open chat on this device. **Clear chat** or
close it to start fresh. Switching apps can leave the chat open. Close it
before handing someone your phone. Reading progress syncs separately.

## Add it from a phone

1. Finish [phone setup](../../docs/phone-setup.md) through **Library** on
   **8455**. Save the verified HTTPS bookmark. Keep only your personal devices
   on that grant. Verify the projector can play on 8454 and cannot open 8455.
   Test a denied client and an off-Pi restore first.
2. In your phone's SSH session on the Pi, from the reviewed Home Pi
   directory, run `./pi guide --from-phone --add chat`. Append `--dry-run`
   to preview. Review the **491 MB** model download, image pull and
   activation separately. Keep the session open. Rerun the same command
   after an interruption. If it reports a different build, see
   [maintenance and recovery](#maintenance-and-recovery).
3. Reload Library. Ask a short test question, close Chat, reopen and confirm
   the conversation is empty. Check DNS and projector playback during a reply.
   If resources get tight, run `./pi disable chat` on the Pi. Test that
   Library still works and Chat disappears on refresh.

The model is [Qwen2.5 0.5B Instruct Q4_K_M](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF/blob/9217f5db79a29953eb74d5343926648285ec7e67/qwen2.5-0.5b-instruct-q4_k_m.gguf)
(Apache 2.0). It is small enough to try on a Pi 5. It can make mistakes.
Check important answers. It has no current web data and cannot manage the Pi.
Replies are limited to 256 tokens. The message box accepts up to 1,000
characters. The question and up to two recent exchanges must fit in 1,300
UTF-8 bytes. A short message can reach that limit with emoji or non-Latin
text. Check **Used … previous exchanges** below a reply to see how much
context was included. There is no automated retry or cloud fallback.

## What stays private

- **Access** uses the existing Tailscale Serve route and Media owner login.
  There is no model port, new grant or public share. Anyone with that route
  and login has the whole owner Library, including Watch, Read, Home and Chat.
  Only use devices you control. A local Pi administrator can access the host.
  Closing Chat clears its window. Your browser can retain the Library login.
- **Setup** contacts Hugging Face and its reviewed CDN directly for the
  491,400,032-byte model, plus GHCR for the pinned server image. The hosts
  can observe those requests. Model setup requires at least 1.5 GiB of
  available RAM and leaves at least 20% and 2 GiB of storage free for the
  model step. Allow additional room for the image, library and backups.
  The [downloader](../../scripts/lib/chat_model.py) checks size and SHA-256
  before publishing a private file. If the source, hash, existing file or
  permissions differ, setup stops. Preserve existing files for inspection.
- **Inference** runs in a separate non-root [llama.cpp server](https://github.com/ggml-org/llama.cpp/blob/0e66caddc718cfabf35b7c04c4097a8cfa26eb4e/tools/server/README.md)
  with [networking disabled](https://docs.docker.com/engine/network/drivers/none/),
  a read-only model, a local socket and no Library data, credentials or
  Docker socket mounted. The owner API verifies the Linux socket peer,
  accepts text only and fixes the model and request options. No tools,
  attachments or automatic note sharing. The model gets two CPUs, 1,280 MiB
  of memory and one request at a time. Check actual limits on the Pi.
- **Retention** uses the tab's memory. The application writes no chat
  transcript to disk, backups or logs. Text can remain in RAM, operating
  system swap or browser and keyboard services. Keep passwords and secrets
  out. Treat responses as untrusted text.

## Maintenance and recovery

- **Chat is missing.** The button appears when the model answers its health
  check. Run `./pi doctor --services private-chat anime anime-gateway --summary`
  on the Pi. Reload Library after the services are healthy. Leave the raw
  model API unpublished.
- **The Pi is busy.** Only one reply can run at a time. Closing Chat clears
  the window while an existing reply can still be running on the Pi. Wait
  for it to finish, then retry with a shorter message.
- **Check remote access.** Reload Library over mobile data with Tailscale,
  then turn Tailscale off and try a fresh request. The second request
  should fail. Reconnect and recheck the projector and all other denied
  clients after policy changes.

For a restored selection or an existing reviewed install with mixed service
revisions, use `./pi prepare-chat --download` to prepare or verify the file
without starting anything. Use the exact matching checkout on the trusted Pi
before moving it to an isolated recovery network. The model lives at
`local/chat-model/model.gguf`, mode 0600. Keep an independent verified copy
if recovery needs to work offline. The transient socket and redownloadable
model are excluded from backup. Restore the [matching Library data and
configuration](../../docs/recovery.md) separately. Never replace a mismatched
model to get past a check.

With Library already validated and the model prepared, the manual sequence
is `./pi plan --enable chat`, `./pi pull chat`, then `./pi enable chat`.
Check the plan lists only the new service. Use a verified off-device backup
before a [reviewed update](../../docs/updates.md). Keep the prior code, image,
model and matching snapshot for rollback. Recheck the image and restored
Library before using the recovered system. Disable Chat before retiring
Library. Disabling preserves the model and opens no ports.
