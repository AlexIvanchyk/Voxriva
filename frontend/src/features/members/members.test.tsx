import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { expect, it, vi } from "vitest";
import { ProjectProvider } from "../projects/projectContext";
import { authenticatedRequest } from "../session/session";
import { MembersPage } from "./members";

vi.mock("../session/session", () => ({ authenticatedRequest: vi.fn() }));
vi.mock("../../shared/api/client", () => ({
  useRecords: (path: string) => {
    const project = { id: "p", name: "Example", role: "project_admin" };
    const member = { account_id: "member", display_name: "Demo Member", email: "member@example.test", projects: [
      { project_id: "p", project_name: "Example", role: "viewer" }
    ] };
    return { data: { data: path === "/projects" ? [project] : path === "/invitations" ? [] : [member] }, isPending: false, refetch: vi.fn() };
  },
}));

function directory(platformAdmin: boolean) {
  const session = { account: { id: "actor", email: "actor@example.test", platform_admin: platformAdmin }, csrf_token: "test" };
  render(<MemoryRouter><ProjectProvider accountId="actor"><MembersPage session={session} /></ProjectProvider></MemoryRouter>);
  return session;
}

it("lets an installation admin confirm a grant for the selected member", async () => {
  const session = directory(true);
  fireEvent.click(screen.getByRole("button", { name: "Grant installation admin" }));
  const dialog = await screen.findByRole("dialog");
  await waitFor(() => expect(within(dialog).getByText("member@example.test")).toBeVisible());
  expect(authenticatedRequest).not.toHaveBeenCalled();
  fireEvent.click(within(dialog).getByRole("button", { name: "Grant access" }));
  await waitFor(() => expect(authenticatedRequest).toHaveBeenCalledWith(session, "/members/member/installation-admin", "PUT"));
});

it("keeps installation grants out of project administration", () => {
  directory(false);
  expect(screen.getByText("member@example.test")).toBeVisible();
  expect(screen.queryByRole("button", { name: "Grant installation admin" })).toBeNull();
});
