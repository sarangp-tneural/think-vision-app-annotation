import axios from "axios";

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL;
export const API = `${BACKEND_URL}/api`;

export const api = axios.create({ baseURL: API });

api.interceptors.request.use((config) => {
  const token = localStorage.getItem("vf_token");
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (err.response?.status === 401) {
      localStorage.removeItem("vf_token");
      localStorage.removeItem("vf_user");
      if (window.location.pathname !== "/" && !window.location.pathname.startsWith("/auth")) {
        window.location.href = "/auth";
      }
    }
    return Promise.reject(err);
  }
);

export const getToken = () => localStorage.getItem("vf_token");
export const getUser = () => {
  const u = localStorage.getItem("vf_user");
  return u ? JSON.parse(u) : null;
};
export const USER_CHANGED_EVENT = "vf-user-changed";
const notifyUserChanged = () => window.dispatchEvent(new Event(USER_CHANGED_EVENT));
export const setAuth = (token, user) => {
  localStorage.setItem("vf_token", token);
  localStorage.setItem("vf_user", JSON.stringify(user));
  notifyUserChanged();
};
// Merge new fields into the stored user (e.g. after a profile edit) and tell mounted components.
export const updateUser = (patch) => {
  localStorage.setItem("vf_user", JSON.stringify({ ...getUser(), ...patch }));
  notifyUserChanged();
};
export const clearAuth = () => {
  localStorage.removeItem("vf_token");
  localStorage.removeItem("vf_user");
  mediaToken = null;
};

// <img>/<video> can't send an Authorization header, so file URLs carry a short-lived "media token" (?mt=) instead of
// the login token. It only works on the file endpoints and expires in an hour, so a URL that ends up in a log,
// browser history or Referer header is not a usable login.
let mediaToken = null;
let mediaRefreshTimer = null;
const MEDIA_REFRESH_MS = 45 * 60 * 1000;

export const refreshMediaToken = async () => {
  if (!getToken()) { mediaToken = null; return null; }
  const { data } = await api.get("/auth/media-token");
  mediaToken = data.token;
  clearTimeout(mediaRefreshTimer);
  mediaRefreshTimer = setTimeout(() => refreshMediaToken().catch(() => {}), MEDIA_REFRESH_MS);
  return mediaToken;
};

// Resolves once file URLs can be built (used by the route guard before it renders pages that show images).
export const ensureMediaToken = () => (mediaToken ? Promise.resolve(mediaToken) : refreshMediaToken());

// Build authenticated file URL (uses the media token in ?mt= because <img> can't send headers)
export const fileUrl = (storagePath) => `${API}/files/${storagePath}?mt=${encodeURIComponent(mediaToken || "")}`;

// Add the media token (?mt=) to any file URL that an <img>, <video> or download link will open (other modules, e.g. Verify).
export const mediaUrl = (url) => `${url}${url.includes("?") ? "&" : "?"}mt=${encodeURIComponent(mediaToken || "")}`;

// Test-video URL for a pipeline run (same media-token scheme).
export const testVideoUrl = (rid, testId) => `${API}/pipeline/runs/${rid}/test-video/${testId}?mt=${encodeURIComponent(mediaToken || "")}`;

// Avatar image URL for a user object ({id, avatar_path, avatar_v}); null when they have none.
export const avatarUrl = (user) => {
  if (!user?.avatar_path) return null;
  return `${API}/users/${user.id}/avatar?mt=${encodeURIComponent(mediaToken || "")}&v=${user.avatar_v || 0}`;
};
