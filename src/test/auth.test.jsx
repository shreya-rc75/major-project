import { describe, expect, it } from "vitest";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { AuthProvider } from "../context/AuthContext.jsx";
import { AppRoutes } from "../App.jsx";
import { ErrorState } from "../components/common/States.jsx";
import { USER, err, mockFetch } from "./helpers.js";

const STATS = { total_patients: 3, total_analyses: 2, analyses_by_status: { pending: 0, uploaded: 0, processing: 0, completed: 1, failed: 0, reviewed: 1 },
  findings_by_label: { low_grade: 1 }, awaiting_review: 1, recent_analyses: [] };

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AuthProvider><AppRoutes /></AuthProvider>
    </MemoryRouter>
  );
}

describe("authentication flow", () => {
  it("redirects unauthenticated users to the login page", async () => {
    mockFetch({ "POST /api/auth/refresh": () => err(401, "unauthorized", "No refresh session") });
    renderAt("/patients");
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeInTheDocument();
  });

  it("shows server errors on wrong password", async () => {
    mockFetch({
      "POST /api/auth/refresh": () => err(401, "unauthorized", "No refresh session"),
      "POST /api/auth/login": () => err(401, "unauthorized", "Invalid email or password"),
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("Email"), "doc@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "wrong");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid email or password");
  });

  it("asks for a TOTP code when 2FA is enabled, then opens the dashboard", async () => {
    const { calls } = mockFetch({
      "POST /api/auth/refresh": () => err(401, "unauthorized", "No refresh session"),
      "POST /api/auth/login": () => [200, { requires_2fa: true, temp_token: "temp" }],
      "POST /api/auth/2fa/verify": (body) => (body.code === "246810"
        ? [200, { access_token: "tok", token_type: "bearer", expires_in: 900, user: USER }]
        : err(401, "unauthorized", "Invalid authentication code")),
      "GET /api/dashboard/stats": () => [200, STATS],
    });
    renderAt("/login");
    await userEvent.type(await screen.findByLabelText("Email"), "doc@example.com");
    await userEvent.type(screen.getByLabelText("Password"), "Passw0rd123");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));

    const code = await screen.findByLabelText("Authentication code");
    expect(screen.getByRole("button", { name: "Verify" })).toBeDisabled();
    await userEvent.type(code, "123456");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Invalid authentication code");

    await userEvent.clear(code);
    await userEvent.type(code, "246810");
    await userEvent.click(screen.getByRole("button", { name: "Verify" }));
    expect(await screen.findByRole("heading", { name: "Screening dashboard" })).toBeInTheDocument();
    expect(await screen.findByText("Awaiting clinician review")).toBeInTheDocument();
    expect(calls.find((c) => c.key === "GET /api/dashboard/stats").headers.Authorization).toBe("Bearer tok");
  });

  it("hides admin pages from non-admins", async () => {
    mockFetch({ "POST /api/auth/refresh": () => [200, { access_token: "tok", user: { ...USER, role: "viewer" } }] });
    renderAt("/admin/users");
    expect(await screen.findByRole("heading", { name: "Access denied" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: /New analysis/ })).not.toBeInTheDocument();
  });
});

describe("error state", () => {
  it("offers a retry", async () => {
    let retried = false;
    render(<ErrorState error={new Error("Cannot reach the server")} onRetry={() => { retried = true; }} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Cannot reach the server");
    await userEvent.click(screen.getByRole("button", { name: /Retry/ }));
    await waitFor(() => expect(retried).toBe(true));
  });
});
