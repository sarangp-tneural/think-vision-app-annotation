import { NavLink, Navigate } from "./router";
import { Route, Routes, useLocation } from "react-router-dom";
import Navbar from "@/components/Navbar";
import { SettingsProvider } from "./SettingsContext";
import Projects from "./pages/Projects";
import ProjectPage from "./pages/ProjectPage";
import Count from "./pages/Count";
import Compare from "./pages/Compare";
import Dashboard from "./pages/Dashboard";
import Storage from "./pages/Storage";
import ErrorBoundary from "./components/ErrorBoundary";
import { ToastProvider } from "./components/ui/Toast";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/count.css";
import "./styles/dashboard.css";
import "./styles/storage.css";

/** Sakshi Verify, mounted by ThinkVision's App.js at /verify/* (behind its normal sign-in). */
export default function VerifyApp() {
  // the counting and comparing screens use the whole window for the video, so they have no sub navigation
  const fullScreen = /^\/verify\/(videos|compare)(\/|$)/.test(useLocation().pathname);
  return (
    <>
      {/* ThinkVision's own top bar stays outside .sv-root so Verify's styles never touch it */}
      <Navbar crumbs={[{ label: "Verify", to: "/verify" }]} />
      <div className="sv-root">
      <SettingsProvider>
        <ToastProvider>
          <ErrorBoundary>
            {!fullScreen && (
              <nav className="sv-subnav" aria-label="Verify">
                <NavLink to="/" end>Projects</NavLink>
                <NavLink to="/dashboard">Dashboard</NavLink>
                <NavLink to="/storage">Storage &amp; Cleanup</NavLink>
              </nav>
            )}
            <Routes>
              <Route index element={<Projects />} />
              <Route path="dashboard" element={<Dashboard />} />
              <Route path="storage" element={<Storage />} />
              <Route path="projects/:pid" element={<ProjectPage tab="videos" />} />
              <Route path="projects/:pid/report" element={<ProjectPage tab="report" />} />
              <Route path="projects/:pid/settings" element={<ProjectPage tab="settings" />} />
              <Route path="compare" element={<Compare />} />
              <Route path="videos/:id" element={<Count />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </ErrorBoundary>
        </ToastProvider>
      </SettingsProvider>
      </div>
    </>
  );
}
