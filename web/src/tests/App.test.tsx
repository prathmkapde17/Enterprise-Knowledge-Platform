import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import App from "../App";

describe("Enterprise Knowledge Platform UI", () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    vi.restoreAllMocks();
  });

  it("authenticates, lists active memberships only, keeps tokens in memory, and hides admin tabs for viewer", async () => {
    const fetchMock = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/api/v1/auth/token")) {
        return new Response(
          JSON.stringify({
            access_token: "id-jwt-memory-only",
            expires_in: 1200,
            user: { id: "u1", email: "viewer-a@example.test" },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/memberships")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                tenant_id: "t1",
                tenant_slug: "tenant-a",
                tenant_name: "Acme Synthetic Corp",
                role: "viewer",
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/auth/select-tenant")) {
        return new Response(
          JSON.stringify({
            access_token: "tenant-jwt-memory-only",
            expires_in: 1200,
            tenant: { id: "t1", slug: "tenant-a", name: "Acme Synthetic Corp" },
            role: "viewer",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(JSON.stringify({ items: [] }), {
        status: 200,
        headers: { "Content-Type": "application/json" },
      });
    });

    vi.stubGlobal("fetch", fetchMock);

    render(<App />);

    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "viewer-a@example.test" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "DemoPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const wsBtn = await screen.findByRole("button", { name: /Acme Synthetic Corp \(viewer\)/i });
    fireEvent.click(wsBtn);

    await waitFor(() => {
      expect(screen.getByRole("heading", { name: /Ask Acme Synthetic Corp/i })).toBeInTheDocument();
    });

    // Tokens must NEVER be persisted in localStorage or sessionStorage
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);

    // Viewer cannot see Access Control or Evaluations tabs
    expect(screen.queryByRole("tab", { name: "Access Control" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Evaluations" })).not.toBeInTheDocument();
  });

  it("renders abstention banner on unanswerable streamed query", async () => {
    const encoder = new TextEncoder();
    const sseBody = new ReadableStream({
      start(controller) {
        controller.enqueue(
          encoder.encode(
            'event: meta\ndata: {"trace_id":"tr-1","retrieval":{"mode":"hybrid","candidate_count":0,"returned_context_count":0}}\n\n',
          ),
        );
        controller.enqueue(
          encoder.encode(
            'event: final\ndata: {"answer":"I could not find sufficient evidence in the documents you are authorized to access.","citations":[],"abstained":true,"abstention_reason":"NO_AUTHORIZED_EVIDENCE","retrieval":{"mode":"hybrid","candidate_count":0,"returned_context_count":0},"trace_id":"tr-1"}\n\n',
          ),
        );
        controller.close();
      },
    });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL) => {
        const url = String(input);
        if (url.endsWith("/api/v1/auth/token")) {
          return new Response(
            JSON.stringify({
              access_token: "id-tok",
              expires_in: 1200,
              user: { id: "u1", email: "admin-a@example.test" },
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/me/memberships")) {
          return new Response(
            JSON.stringify({
              items: [
                {
                  tenant_id: "t1",
                  tenant_slug: "tenant-a",
                  tenant_name: "Acme Synthetic Corp",
                  role: "tenant_admin",
                },
              ],
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/auth/select-tenant")) {
          return new Response(
            JSON.stringify({
              access_token: "t-tok",
              expires_in: 1200,
              tenant: { id: "t1", slug: "tenant-a", name: "Acme Synthetic Corp" },
              role: "tenant_admin",
            }),
            { status: 200 },
          );
        }
        if (url.endsWith("/api/v1/query/stream")) {
          return new Response(sseBody, {
            status: 200,
            headers: { "Content-Type": "text/event-stream" },
          });
        }
        return new Response(JSON.stringify({ items: [] }), { status: 200 });
      }),
    );

    render(<App />);
    fireEvent.change(screen.getByLabelText("Email"), {
      target: { value: "admin-a@example.test" },
    });
    fireEvent.change(screen.getByLabelText("Password"), {
      target: { value: "DemoPass123!" },
    });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    fireEvent.click(await screen.findByRole("button", { name: /Acme Synthetic Corp/i }));

    const qInput = await screen.findByLabelText("Question");
    fireEvent.change(qInput, { target: { value: "Unknown rocket fuel?" } });
    fireEvent.click(screen.getByRole("button", { name: "Ask Question" }));

    const status = await screen.findByRole("status");
    expect(status).toHaveTextContent(/NO_AUTHORIZED_EVIDENCE/);
    expect(screen.getByRole("tab", { name: "Access Control" })).toBeInTheDocument();
  });
});
