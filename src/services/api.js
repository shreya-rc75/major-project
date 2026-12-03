/**
 * API client for the CerviNexa backend.
 * - Access token lives in memory only (not localStorage) to limit XSS exposure.
 * - The refresh token is an httpOnly cookie; on a 401 we try one silent refresh.
 * - Backend errors {"error": {code, message, details}} become ApiError instances.
 */

const BASE = (import.meta.env.VITE_API_URL || "").replace(/\/$/, "") + "/api";

let accessToken = null;
let onAuthLost = () => {};
let refreshPromise = null;

export class ApiError extends Error {
  constructor(status, code, message, details) {
    super(message);
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export function setAccessToken(token) {
  accessToken = token;
}

export function setOnAuthLost(handler) {
  onAuthLost = handler;
}

export async function parseError(res) {
  let body = null;
  try {
    body = await res.json();
  } catch {
    /* not JSON */
  }
  const err = body?.error;
  let message = err?.message || res.statusText || "Request failed";
  if (err?.code === "validation_error" && Array.isArray(err.details) && err.details.length) {
    message = err.details.map((d) => (d.field ? `${d.field}: ${d.message}` : d.message)).join("; ");
  }
  return new ApiError(res.status, err?.code || "error", message, err?.details);
}

async function refreshAccessToken() {
  if (!refreshPromise) {
    refreshPromise = fetch(`${BASE}/auth/refresh`, { method: "POST", credentials: "include" })
      .then(async (res) => {
        if (!res.ok) throw await parseError(res);
        const data = await res.json();
        setAccessToken(data.access_token);
        return data;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

async function request(path, { method = "GET", body, form, raw = false, retry = true, auth = true } = {}) {
  const headers = {};
  if (auth && accessToken) headers.Authorization = `Bearer ${accessToken}`;
  let payload;
  if (form) payload = form;
  else if (body !== undefined) {
    headers["Content-Type"] = "application/json";
    payload = JSON.stringify(body);
  }

  let res;
  try {
    res = await fetch(`${BASE}${path}`, { method, headers, body: payload, credentials: "include" });
  } catch {
    throw new ApiError(0, "network_error", "Cannot reach the server. Is the backend running?");
  }

  if (res.status === 401 && auth && retry && !path.startsWith("/auth/")) {
    try {
      await refreshAccessToken();
      return request(path, { method, body, form, raw, retry: false, auth });
    } catch {
      setAccessToken(null);
      onAuthLost();
      throw new ApiError(401, "unauthorized", "Your session has expired. Please log in again.");
    }
  }
  if (!res.ok) throw await parseError(res);
  if (raw) return res;
  if (res.status === 204) return null;
  return res.json();
}

const qs = (params = {}) => {
  const s = new URLSearchParams(
    Object.entries(params).filter(([, v]) => v !== undefined && v !== null && v !== "")
  ).toString();
  return s ? `?${s}` : "";
};

/** Upload with progress (fetch has no upload progress events). */
function uploadWithProgress(path, file, onProgress) {
  return new Promise((resolve, reject) => {
    const send = (isRetry) => {
      const xhr = new XMLHttpRequest();
      xhr.open("POST", `${BASE}${path}`);
      xhr.withCredentials = true;
      if (accessToken) xhr.setRequestHeader("Authorization", `Bearer ${accessToken}`);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress?.(Math.round((e.loaded / e.total) * 100));
      xhr.onerror = () => reject(new ApiError(0, "network_error", "Upload failed: cannot reach the server."));
      xhr.onload = async () => {
        if (xhr.status === 401 && !isRetry) {
          try {
            await refreshAccessToken();
            return send(true);
          } catch {
            onAuthLost();
          }
        }
        const res = new Response(xhr.responseText, { status: xhr.status });
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else reject(await parseError(res));
      };
      const form = new FormData();
      form.append("file", file);
      xhr.send(form);
    };
    send(false);
  });
}

const api = {
  // auth
  login: (email, password) => request("/auth/login", { method: "POST", body: { email, password }, auth: false }),
  verify2fa: (temp_token, code) =>
    request("/auth/2fa/verify", { method: "POST", body: { temp_token, code }, auth: false }),
  refresh: refreshAccessToken,
  logout: () => request("/auth/logout", { method: "POST", auth: false }),
  me: () => request("/auth/me"),
  changePassword: (current_password, new_password) =>
    request("/auth/change-password", { method: "POST", body: { current_password, new_password } }),
  setup2fa: () => request("/auth/2fa/setup", { method: "POST" }),
  enable2fa: (code) => request("/auth/2fa/enable", { method: "POST", body: { code } }),
  disable2fa: (code) => request("/auth/2fa/disable", { method: "POST", body: { code } }),
  requestPasswordReset: (email) =>
    request("/auth/password-reset/request", { method: "POST", body: { email }, auth: false }),
  confirmPasswordReset: (token, new_password) =>
    request("/auth/password-reset/confirm", { method: "POST", body: { token, new_password }, auth: false }),

  // users (admin)
  listUsers: (params) => request(`/users${qs(params)}`),
  createUser: (data) => request("/auth/register", { method: "POST", body: data }),
  updateUser: (id, data) => request(`/users/${id}`, { method: "PATCH", body: data }),

  // dashboard
  stats: () => request("/dashboard/stats"),

  // patients
  listPatients: (params) => request(`/patients${qs(params)}`),
  getPatient: (id) => request(`/patients/${id}`),
  createPatient: (data) => request("/patients", { method: "POST", body: data }),
  updatePatient: (id, data) => request(`/patients/${id}`, { method: "PATCH", body: data }),

  // analyses
  listAnalyses: (params) => request(`/analyses${qs(params)}`),
  getAnalysis: (id) => request(`/analyses/${id}`),
  createAnalysis: (data) => request("/analyses", { method: "POST", body: data }),
  deleteAnalysis: (id) => request(`/analyses/${id}`, { method: "DELETE" }),
  uploadImage: (id, file, onProgress) => uploadWithProgress(`/analyses/${id}/upload`, file, onProgress),
  runAnalysis: (id) => request(`/analyses/${id}/run`, { method: "POST" }),
  getResult: (id) => request(`/analyses/${id}/result`),
  getVisualization: (id, imageId) =>
    request(`/analyses/${id}/visualization${imageId ? `?image_id=${imageId}` : ""}`),
  deleteImage: (id, imageId) => request(`/analyses/${id}/images/${imageId}`, { method: "DELETE" }),
  reviewAnalysis: (id, data) => request(`/analyses/${id}/review`, { method: "POST", body: data }),
  getAudit: (id) => request(`/analyses/${id}/audit`),

  // risk prediction
  riskModel: () => request("/risk/model"),
  predictRisk: (inputs) => request("/predict-risk", { method: "POST", body: inputs }),
  getProgression: (analysisId) => request(`/analyses/${analysisId}/progression`),
  predictProgression: (stage, riskProbability) =>
    request("/predict-progression", { method: "POST", body: { stage, risk_probability: riskProbability ?? null } }),
  createRiskAssessment: (patientId, inputs) =>
    request(`/patients/${patientId}/risk-assessments`, { method: "POST", body: inputs }),
  listRiskAssessments: (patientId) => request(`/patients/${patientId}/risk-assessments`),

  // reports
  listReports: (params) => request(`/reports${qs(params)}`),
  createReport: (analysisId) => request(`/reports/${analysisId}`, { method: "POST" }),

  /** Fetch a protected file (image/PDF) as a Blob. `path` may start with /api. */
  fileBlob: async (path) => {
    const res = await request(path.replace(/^\/api/, ""), { raw: true });
    return res.blob();
  },
  downloadReport: async (report) => {
    const res = await request(`/reports/${report.id}/download`, { raw: true });
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement("a");
    a.href = url;
    a.download = `${report.report_code}.pdf`;
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 2000);
  },
};

export default api;
