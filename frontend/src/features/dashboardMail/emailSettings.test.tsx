import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, it, vi } from "vitest";
import { authenticatedRequest } from "../session/session";
import type { Template } from "../templates/types";
import { DefaultsForm } from "./emailSettings";
import type { EmailSettings } from "./options";
import { TestEmailDialog } from "./testEmail";

vi.mock("../session/session", () => ({ authenticatedRequest: vi.fn() }));

const session = { account: { id: "editor", email: "editor@example.test", platform_admin: false }, csrf_token: "synthetic-csrf" };
const defaults = { generation: 4, invitation_provider_id: "rev", test_provider_id: null, template_version_id: null, locale: null };
const settings: EmailSettings = {
  defaults, effective: { ...defaults, test_provider_id: "rev" }, can_manage: false,
  providers: [{ id: "rev", sender: "team@example.test", number: 2, name: "Team", project_id: null }],
  templates: [{ id: "version", name: "Join", locale: "uk", number: 3, project_ids: ["p"] }],
};
const item: Template = {
  id: "hello", channel: "email", name: "Hello", key: "hello", project_count: 1, projects: [{ id: "p", name: "One" }],
  branch_name: "main", branch_id: "branch", locale: "en", fallback_locale: "en", languages: ["en"], primary_locale: "en",
  updated_at: "", has_published_versions: false, draft_revision: 3, editable: true, manage_bindings: false,
  draft: { subject: "Hello", html: "", text: "Welcome", title: "", body: "", data: {}, contract_version: 1,
    variable_schema: {}, runtime_defaults: {}, preview_context: { user: "Test" }, scenarios: { Example: { user: "Other" } } },
};

function select(label: string, value: string) {
  fireEvent.mouseDown(screen.getByRole("combobox", { name: label }));
  fireEvent.click(screen.getByText(value, { selector: ".ant-select-item-option-content" }));
}

it("saves exact versions, matching language and the loaded generation without copying inherited choices", async () => {
  const request = vi.mocked(authenticatedRequest).mockReset().mockResolvedValue(settings);
  const refresh = vi.fn(async () => {});
  render(<DefaultsForm settings={{ ...settings, can_manage: true }} session={session} project="p" changed={vi.fn()} refresh={refresh} />);
  select("Invitation template", "Join · uk · v3");
  expect(screen.getByRole("combobox", { name: "Invitation language" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "Save settings" }));
  await waitFor(() => expect(refresh).toHaveBeenCalledOnce());
  expect(request).toHaveBeenCalledWith(session, "/email-settings?project_id=p", "PUT",
    { ...defaults, template_version_id: "version", locale: "uk" });
});

it("sends a single unsaved snapshot with selected test data, editor address and inherited revision", async () => {
  const request = vi.mocked(authenticatedRequest).mockReset().mockResolvedValueOnce(settings)
    .mockResolvedValueOnce({ status: "accepted", message: "Accepted by Team" });
  const draft = { ...item.draft, subject: "New subject" };
  render(<TestEmailDialog session={session} item={item} draft={draft} target={{ project_id: "p", environment_id: "env" }} close={vi.fn()} />);
  await screen.findByText("Team · team@example.test · revision 2");
  expect(screen.getByLabelText("Recipient")).toBeDisabled();
  expect(screen.getByRole("combobox", { name: "Test email provider" })).toBeDisabled();
  select("Scenario", "Example");
  const button = screen.getByRole("button", { name: "Send email" });
  fireEvent.click(button); fireEvent.click(button);
  await waitFor(() => expect(screen.getByText("Accepted by Team")).toBeVisible(), { timeout: 3000 });
  expect(request).toHaveBeenCalledTimes(2);
  expect(request).toHaveBeenLastCalledWith(session, "/templates/hello/send-test", "POST", {
    project_id: "p", branch_id: "branch", environment_id: "env", recipient: session.account.email, provider_revision_id: "rev",
    draft: { ...draft, preview_context: { user: "Other" } },
  });
  expect(draft.preview_context).toEqual({ user: "Test" });
});

it("discards one-off choices when changing projects and blocks a missing revision", async () => {
  const request = vi.mocked(authenticatedRequest).mockReset().mockResolvedValueOnce({ ...settings, can_manage: true })
    .mockResolvedValueOnce({ ...settings, effective: { ...defaults, test_provider_id: "gone" } });
  render(<TestEmailDialog session={session} item={{ ...item, project_count: 2, projects: [...item.projects, { id: "q", name: "Two" }] }}
    draft={item.draft} target={null} close={vi.fn()} />);
  expect(request).not.toHaveBeenCalled();
  select("Project", "One");
  await waitFor(() => expect(screen.getByLabelText("Recipient")).toBeEnabled());
  fireEvent.change(screen.getByLabelText("Recipient"), { target: { value: "other@example.test" } });
  select("Project", "Two");
  await screen.findByText("The configured provider revision is unavailable.");
  expect(screen.getByLabelText("Recipient")).toHaveValue(session.account.email);
  expect(screen.getByRole("button", { name: "Send email" })).toBeDisabled();
  expect(request).toHaveBeenLastCalledWith(session, "/email-settings?project_id=q", "GET");
});
