import { expect, test } from "@playwright/test";
import { chooseOption, setup } from "./support/compose";

setup();
test.use({ trace: "off", video: "off" });

test("tests a custom invitation with a one-off provider and grants access to new and existing accounts", async ({ page, browser, baseURL }) => {
  const api = "/api/v1";
  const headers = { "X-CSRF-Token": (await (await page.request.get(api + "/auth/session")).json()).csrf_token };
  const post = async (path: string, data: object) => {
    const response = await page.request.post(api + path, { headers, data });
    expect(response.ok(), path).toBeTruthy();
    return response.json();
  };
  const inbox = "http://127.0.0.1:" + process.env.VOXRIVA_MAILPIT_PORT + api;
  const stamp = Date.now();
  const address = "member-" + stamp + "@example.test";
  const password = "Local fixture " + stamp;
  const smtp = async (name: string) => post("/providers", { name: name + stamp, provider_type: "smtp", config: {
    host: process.env.VOXRIVA_TEST_SMTP_HOST ?? "mailpit", port: 1025, tls: "none", sender: name + "@example.test",
  } });
  const primary = await smtp("primary");
  const alternate = await smtp("alternate");
  async function message(to: string, sender: string, previous?: string) {
    type Summary = { ID: string; To: { Address: string }[]; From: { Address: string } };
    let id: string | undefined;
    await expect.poll(async () => {
      const list = (await (await page.request.get(inbox + "/messages")).json()).messages as Summary[];
      id = list.find(m => m.To[0].Address === to && m.From.Address === sender && m.ID !== previous)?.ID;
      return !!id;
    }, { timeout: 25000 }).toBeTruthy();
    return (await page.request.get(inbox + "/message/" + id)).json();
  }
  let previous: string | undefined;
  for (const existing of [false, true]) {
    const project = await post("/projects", { name: "Team " + existing + stamp });
    const copy = await post("/email-settings/customize", { project_id: project.id, locale: "en", name: "Invitation " + stamp });
    const version = await post("/templates/" + copy.id + "/publish", { branch_id: copy.branch_id, expected_revision: 1 });
    const saved = await page.request.put(api + "/email-settings?project_id=" + project.id, { headers, data: {
      test_provider_id: primary.latest.id, invitation_provider_id: primary.latest.id, template_version_id: version.id, locale: "en", generation: 0,
    } });
    expect(saved.ok()).toBeTruthy();
    if (!existing) {
      await page.goto("/templates/" + copy.id);
      await page.getByRole("button", { name: "Send test email" }).click();
      await chooseOption(page, page.getByRole("combobox", { name: "Test email provider" }),
        alternate.name + " · alternate@example.test · revision 1");
      await page.getByRole("button", { name: "Send email", exact: true }).click();
      await expect(page.getByText("Provider accepted the test email.")).toBeVisible();
      const sample = await message(process.env.VOXRIVA_TEST_EMAIL!, "alternate@example.test");
      expect(sample.Text.includes("example.invalid") && !sample.Text.includes("#token=")).toBeTruthy();
    }
    await page.goto("/members?project=" + project.id);
    await page.getByRole("button", { name: "Invite by email" }).click();
    await page.getByLabel("Email address", { exact: true }).fill(address);
    const dialog = page.getByRole("dialog");
    await expect(dialog.getByText(primary.name, { exact: false })).toBeVisible();
    await dialog.getByRole("button", { name: "Send invitation" }).click();
    await expect(dialog).toHaveCount(0);
    const mail = await message(address, "primary@example.test", previous);
    previous = mail.ID;
    expect(mail.Text.includes(project.name)).toBeTruthy();
    const link = new URL(mail.Text.match(/https?:\/\/[^\s]+\/accept-invitation#token=[\w-]+/)[0]);
    const guest = await browser.newPage({ baseURL });
    await guest.goto(link.pathname + link.hash);
    await expect(guest.getByText(address)).toBeVisible();
    expect(guest.url().includes("#")).toBeFalsy();
    const click = (name: string) => guest.getByRole("button", { name, exact: true }).click();
    if (existing) await click("Sign in to continue");
    else {
      await guest.getByLabel("Full name").fill("Demo member");
      await guest.getByLabel("New password", { exact: true }).fill(password);
      await guest.getByLabel("Confirm new password", { exact: true }).fill(password);
      await click("Create account and accept");
    }
    await guest.getByLabel("Password", { exact: true }).fill(password);
    await click("Sign in");
    if (existing) {
      await click("Accept invitation");
      await click("Open dashboard");
    }
    await expect(guest.getByRole("navigation", { name: "Main navigation" })).toBeVisible();
    expect(await (await guest.request.get(api + "/projects")).json()).toHaveLength(existing ? 2 : 1);
    await guest.close();
  }
});
