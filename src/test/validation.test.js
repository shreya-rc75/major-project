import { describe, expect, it } from "vitest";
import { validateImageFile, fmtDate, pct } from "../utils/format.js";
import { validatePatient } from "../utils/validation.js";

const file = (name, type, size) => ({ name, type, size });

describe("upload validation", () => {
  it("accepts JPEG/PNG/TIFF", () => {
    expect(validateImageFile(file("a.png", "image/png", 1000))).toBeNull();
    expect(validateImageFile(file("a.tif", "", 1000))).toBeNull();
  });
  it("rejects other types, empty and oversized files", () => {
    expect(validateImageFile(file("a.exe", "application/x-msdownload", 10))).toMatch(/JPEG, PNG or TIFF/);
    expect(validateImageFile(file("a.png", "image/png", 0))).toMatch(/empty/);
    expect(validateImageFile(file("a.png", "image/png", 25 * 1024 * 1024))).toMatch(/20 MB/);
  });
});

describe("patient validation", () => {
  it("requires a name and rejects future birth dates and bad emails", () => {
    const e = validatePatient({ full_name: " ", date_of_birth: "2999-01-01", email: "nope", phone: "" });
    expect(Object.keys(e).sort()).toEqual(["date_of_birth", "email", "full_name"]);
    expect(validatePatient({ full_name: "Asha", date_of_birth: "1985-01-01", email: "", phone: "+91 98450 12345" })).toEqual({});
  });
});

describe("formatting", () => {
  it("treats zone-less backend timestamps as UTC", () => {
    expect(fmtDate("2026-11-29T10:00:00", true)).toBe(fmtDate("2026-11-29T10:00:00Z", true));
    expect(pct(0.814)).toBe("81%");
    expect(pct(null)).toBe("—");
  });
});
