# Try Voxriva with Docker

Run a fictional shop called **Northstar Market** on your computer. The demo sends
a personalized welcome email to Mailpit, a local test inbox. Once you see the
first email, you can change its subject and send a second one from the new version.

## Download and start { #start-locally }

Start Docker with **Compose v2** and have **Python 3.10+** and `curl` available.
Choose your platform and paste its block into a terminal from a directory where
you want to keep the demo. Docker downloads the prebuilt images on the first
run. The launcher creates the workspace, login and local mail provider for you.

=== "Linux x86-64 · 0.3.0"

    The 0.3.0 release bundle contains the Compose files and launcher for the
    Linux AMD64 image. The block verifies the downloaded bundle before starting it.

    ```sh
    mkdir voxriva-demo && cd voxriva-demo &&
      release=https://github.com/AlexIvanchyk/Voxriva/releases/download/v0.3.0 &&
      curl -fsSLO "$release/Voxriva-0.3.0-operator.tar.gz" &&
      curl -fsSLO "$release/OPERATOR-SHA256SUMS" &&
      sha256sum --check OPERATOR-SHA256SUMS &&
      tar -xzf Voxriva-0.3.0-operator.tar.gz &&
      cd Voxriva-0.3.0 &&
      python3 scripts/example.py
    ```

=== "Mac with Apple Silicon · 0.1.1"

    Use the native ARM image for this demo on an M-series Mac. The 0.1.1 source
    archive supplies its matching launcher and Compose files. The `--image`
    option runs the prebuilt application. Features introduced in later releases,
    such as reusable email layouts, require a newer version.

    ```sh
    mkdir voxriva-demo && cd voxriva-demo &&
      curl -fsSL -o Voxriva-0.1.1.tar.gz https://github.com/AlexIvanchyk/Voxriva/archive/refs/tags/v0.1.1.tar.gz &&
      tar -xzf Voxriva-0.1.1.tar.gz &&
      cd Voxriva-0.1.1 &&
      python3 scripts/example.py --image ghcr.io/alexivanchyk/voxriva:0.1.1-multiarch
    ```

Keep this terminal in the extracted directory for the rest of the guide.
See [release status](release-status.md) for image platforms and the
[local example reference](evaluate.md) for source builds and named demos.

## Open your first email { #open-the-dashboard-and-inbox }

When the terminal prints **First email received in Mailpit**, open the **Email**
URL. It takes you straight to **A warm welcome to Northstar, Sofia**. The two
images in the message came through local SMTP.

Open the printed **App** URL and sign in with the credentials in the file
listed under **Login**. In **Notifications**, open the Northstar delivery.
Under **Template used** you'll see `main · v1 · en`. This is the version that
produced Sofia's email. The launcher picks available ports, so use the URLs
it prints. You can [stop here](#stop-or-remove-the-example) or try the edit below.

## Change the subject and send a second email { #change-the-subject }

1. Open **Templates → Welcome to Northstar → Draft editor**. In **Email subject**,
   enter `Your Northstar account is ready, {{ first_name }}`. In **Live preview**
   the subject now ends in **Sofia**.
2. Select **Save draft**, then **Publish version**. In the review dialog, enter
   the publication note `Update welcome subject` and confirm **Publish version**.
   You have created v2. The **Deployments** tab still shows v1 for **Northstar Market / local**.
3. In that row, select **Deploy**, choose **English · en · main · v2** under
   **Published version** and confirm **Deploy**. The next send to `local` now uses v2.

### Load local credentials

In the same terminal, load the demo's URL and Delivery key from its private
state file. Run this with shell tracing turned off. For a named demo, replace
`local` in the path with its name.

```sh
demo_state=output/example/local/state.json
export VOXRIVA_URL="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["base_url"])' "$demo_state")"
export VOXRIVA_API_KEY="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["delivery_key"])' "$demo_state")"
```

### Send the new version { #send-the-first-message }

The included [welcome request](examples/welcome.json) uses the same template
key, this time for **Taylor**. Submit it once:

```sh
curl --silent --show-error --fail-with-body --noproxy '*' \
  "$VOXRIVA_URL/api/v1/notifications" \
  -H "Authorization: Bearer $VOXRIVA_API_KEY" \
  -H 'Idempotency-Key: demo:welcome:subject-v2' \
  -H 'Content-Type: application/json' \
  --data-binary @docs/examples/welcome.json \
  --write-out '\nHTTP %{http_code}\n'
```

Expect HTTP 202 and a notification `id`. If your connection drops, repeat
the same command. Its idempotency key identifies this send, so a retry
returns the same notification.

### Compare the two emails { #inspect-the-outcome }

In the Mailpit tab, choose **Return to inbox**. Look for **Your Northstar
account is ready, Taylor** alongside Sofia's original welcome message. In the
Voxriva dashboard, open **Notifications** and inspect **Template used** on each
record. Taylor's uses `main · v2 · en` and Sofia's still shows `main · v1 · en`.

[Send from Python or validate a request](journeys/integrate.md) ·
[Troubleshoot an email](demo-troubleshooting.md)

## Stop or remove the example

From the same directory, pause the demo and keep both emails:

```sh
python3 scripts/example.py stop
```

To resume, run `python3 scripts/example.py` in that directory. The launcher
uses the saved image and verifies the original email. To permanently delete
the demo workspace, inbox and generated credentials, run `python3 scripts/example.py remove`.

For an installation that will handle real messages, follow [self-hosting](self-hosting.md).
