import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ImageStep } from "../pages/NewAnalysis.jsx";
import { mockFetch } from "./helpers.js";

let uploads = [];
class FakeXHR {
  constructor() { this.upload = {}; this.headers = {}; }
  open(method, url) { this.url = url; }
  setRequestHeader(k, v) { this.headers[k] = v; }
  send(form) {
    const file = form.get("file");
    uploads.push(file.name);
    const n = uploads.length;
    this.status = 201;
    this.responseText = JSON.stringify({
      image: { id: 100 + n, width: 800, height: 600, quality: { score: n === 2 ? 40 : 95 } },
      warnings: n === 2 ? ["Image appears blurry or out of focus; results may be unreliable."] : [],
      status: "uploaded",
    });
    setTimeout(() => { this.upload.onprogress?.({ lengthComputable: true, loaded: 1, total: 1 }); this.onload(); }, 0);
  }
}

function Harness({ onNext = () => {} }) {
  const [items, setItems] = useState([]);
  const [analysis, setAnalysis] = useState(null);
  return (
    <MemoryRouter>
      <ImageStep patient={{ id: 3, full_name: "Asha", patient_code: "P-3" }} specimen={{ specimen_type: "pap_smear" }}
        analysis={analysis} items={items} setItems={setItems} onCreated={setAnalysis} onBack={() => {}} onNext={onNext} />
    </MemoryRouter>
  );
}

const png = (name) => new File(["x".repeat(10)], name, { type: "image/png" });

describe("multi-image upload", () => {
  beforeEach(() => {
    uploads = [];
    globalThis.XMLHttpRequest = FakeXHR;
    globalThis.URL.createObjectURL = vi.fn(() => "blob:preview");
    globalThis.URL.revokeObjectURL = vi.fn();
  });

  it("uploads several images to one analysis and lists each with its quality", async () => {
    const { calls } = mockFetch({ "POST /api/analyses": () => [201, { id: 5, status: "pending" }] });
    const onNext = vi.fn();
    render(<Harness onNext={onNext} />);
    await act(async () => {
      fireEvent.change(screen.getByTestId("file-input"), { target: { files: [png("a.png"), png("b.png"), png("c.png")] } });
    });
    await screen.findByRole("button", { name: "Continue with 3 images" });
    expect(calls.filter((c) => c.key === "POST /api/analyses")).toHaveLength(1);  // one analysis for all
    expect(uploads).toEqual(["a.png", "b.png", "c.png"]);
    expect(screen.getAllByText(/Quality \d+\/100/)).toHaveLength(3);
    expect(screen.getByText(/blurry/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue with 3 images" }));
    expect(onNext).toHaveBeenCalled();
  });

  it("removes an uploaded image and rejects unsupported files", async () => {
    const { calls } = mockFetch({
      "POST /api/analyses": () => [201, { id: 5, status: "pending" }],
      "DELETE /api/analyses/5/images/101": () => [204, null],
    });
    render(<Harness />);
    await act(async () => {
      fireEvent.change(screen.getByTestId("file-input"), {
        target: { files: [png("a.png"), new File(["x"], "notes.pdf", { type: "application/pdf" })] },
      });
    });
    await screen.findByRole("button", { name: "Continue with 1 image" });
    expect(screen.getByText(/Only JPEG, PNG or TIFF/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Remove a.png" }));
    await waitFor(() => expect(calls.map((c) => c.key)).toContain("DELETE /api/analyses/5/images/101"));
    expect(screen.queryByText("a.png")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Continue with 0 images/ })).toBeDisabled();
  });
});
