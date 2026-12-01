# Troubleshoot your first email

## I changed the template. Why did the old subject go out?

Open the delivery under **Notifications** and read **Template used**. It shows
the version and language selected when Voxriva accepted that request. In
**Templates → Welcome to Northstar → Deployments**, check the English row for
**Northstar Market / local**. Saving a draft updates the preview. Publishing
creates a version. **Deploy** activates that version for future sends to the
selected target.

If the row shows v2 and the delivery shows v1, check whether you retried an
earlier API request with its original idempotency key. A retry returns the
original notification. Use a fresh key for a deliberately new message.
[Try the two-email walkthrough](quickstart.md#change-the-subject).

## The API returned 202. Where is my email?

HTTP 202 means Voxriva accepted the request. Sign in, open **Notifications**
and choose **View delivery** for the relevant record. If you have the response
`id`, you can open `/notifications/<id>` on the **App** URL directly. Read
**Delivery attempts** to see how far it got.

| What you see | What to check next |
| --- | --- |
| Queued or Processing | Choose **Refresh delivery**. If it stays queued, check the relay and email worker under **Operations**. |
| Sent | The provider accepted the message. For the demo, open the printed **Email** URL and choose **Return to inbox** to see newer messages. |
| Failed | Open the last attempt and read its error before trying another send. |
| Unknown | Check the inbox and provider records first. The provider may already have accepted the email. |

[All delivery states and recovery options](journeys/operate.md#states)

## I lost the inbox URL or the login. How do I get back?

From the directory where you launched the demo, run `python3 scripts/example.py`
again. Use the same `--name` if you chose a named demo. The launcher prints the
dashboard, email and login-file locations and checks its original sample. For
the default demo, the private login file is `output/example/local/access.txt`.
[Demo ports and saved state](evaluate.md#requirements-and-command).

## The first launch stopped before the welcome email appeared. What should I check?

Run `docker info` and `docker compose version` to check that Docker is running
and Compose v2 is available. If Compose reported a failure, open the
`compose.log` file in the demo's `output/example/local/` directory.
On an M-series Mac, use the Apple Silicon instructions from the start. The
0.3.0 AMD64 image can start under emulation and then fail when publishing the
sample template. [Choose the Docker demo for your platform](quickstart.md#start-locally).

If you already tried another download and the launcher reports an existing
demo, keep its directory and data. For a separate Apple Silicon demo, extract
the 0.1.1 archive in a fresh directory, then run this from its `Voxriva-0.1.1`
folder:

```sh
python3 scripts/example.py --name northstar-arm --image ghcr.io/alexivanchyk/voxriva:0.1.1-multiarch
```

In the lesson, use `output/example/northstar-arm/state.json`. To stop this
instance, run `python3 scripts/example.py stop --name northstar-arm`.
