export const LABELS = {
  normal: "Normal",
  low_grade: "Low-grade abnormality",
  high_grade: "High-grade abnormality",
  inconclusive: "Inconclusive",
};

export const LABEL_COLORS = {
  // Okabe-Ito colour-blind-safe palette (matches backend overlays)
  normal: "#009E73",
  low_grade: "#E69F00",
  high_grade: "#D55E00",
  inconclusive: "#999999",
};

export const STATUS_TEXT = {
  pending: "Awaiting image",
  uploaded: "Ready to run",
  processing: "Processing",
  completed: "Awaiting review",
  failed: "Failed",
  reviewed: "Reviewed",
};

export const REVIEW_TEXT = {
  confirmed: "Clinician confirmed",
  rejected: "Clinician rejected",
  needs_follow_up: "Needs follow-up",
};

export function fmtDate(value, withTime = false) {
  if (!value) return "—";
  // Backend datetimes are UTC; SQLite drops the zone, so add it back.
  const s = typeof value === "string" && /T\d{2}:\d{2}/.test(value) && !/[zZ]|[+-]\d{2}:?\d{2}$/.test(value)
    ? `${value}Z`
    : value;
  const d = new Date(s);
  if (Number.isNaN(d.getTime())) return String(value);
  return d.toLocaleString(undefined, withTime
    ? { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }
    : { day: "2-digit", month: "short", year: "numeric" });
}

export const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

export function age(dob) {
  if (!dob) return null;
  const d = new Date(dob);
  const now = new Date();
  let a = now.getFullYear() - d.getFullYear();
  if (now < new Date(now.getFullYear(), d.getMonth(), d.getDate())) a -= 1;
  return a;
}

export const ALLOWED_TYPES = ["image/jpeg", "image/png", "image/tiff"];
export const MAX_UPLOAD_MB = 20;

/** Client-side pre-check; the server re-validates the real file content. */
export function validateImageFile(file) {
  if (!file) return "Choose an image file.";
  const ext = file.name.split(".").pop()?.toLowerCase();
  const okExt = ["jpg", "jpeg", "png", "tif", "tiff"].includes(ext);
  if (!ALLOWED_TYPES.includes(file.type) && !okExt) return "Only JPEG, PNG or TIFF images are allowed.";
  if (file.size > MAX_UPLOAD_MB * 1024 * 1024) return `File is larger than ${MAX_UPLOAD_MB} MB.`;
  if (file.size === 0) return "File is empty.";
  return null;
}

/** Bethesda lesion-stage scale, least to most severe (cell-level cytology, not FIGO cancer stage). */
export const STAGES = ["NILM", "ASCUS", "LSIL", "ASCH", "HSIL", "SCC"];
export const STAGE_SHORT = { NILM: "NILM", ASCUS: "ASC-US", LSIL: "LSIL", ASCH: "ASC-H", HSIL: "HSIL", SCC: "SCC" };
export const STAGE_NAMES = {
  NILM: "Negative for intraepithelial lesion or malignancy",
  ASCUS: "Atypical squamous cells of undetermined significance",
  LSIL: "Low-grade squamous intraepithelial lesion",
  ASCH: "Atypical squamous cells, cannot exclude HSIL",
  HSIL: "High-grade squamous intraepithelial lesion",
  SCC: "Squamous cell carcinoma (suspected)",
};
// Ordered (sequential) palette: green -> deep red as severity rises
export const STAGE_COLORS = {
  NILM: "#009E73", ASCUS: "#B8A600", LSIL: "#E69F00", ASCH: "#E07000", HSIL: "#C8102E", SCC: "#7A0F3E",
};

export const RISK_TEXT = { low: "Low", moderate: "Moderate", high: "High" };
export const RISK_COLORS = { low: "#009E73", moderate: "#E69F00", high: "#C8102E" };
