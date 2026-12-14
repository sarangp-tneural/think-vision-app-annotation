// Sakshi Verify was written for the site root ("/projects/1", "/videos/2"). Inside ThinkVision it lives under /verify,
// so these stand-ins for react-router's Link, NavLink, Navigate and useNavigate add that prefix to every absolute path.
// Everything else (useParams, useSearchParams, useLocation, ...) is used from react-router-dom as before.
import { forwardRef } from "react";
import { Link as RLink, NavLink as RNavLink, Navigate as RNavigate, useNavigate as useRNavigate } from "react-router-dom";
import { verifyPath } from "./verifyPath";
import type { LinkProps, NavigateOptions, NavigateProps, NavLinkProps, To } from "react-router-dom";

function prefix(to: To): To {
  return typeof to === "string" ? verifyPath(to) : to.pathname ? { ...to, pathname: verifyPath(to.pathname) } : to;
}

export const Link = forwardRef<HTMLAnchorElement, LinkProps>(function Link({ to, ...rest }, ref) {
  return <RLink ref={ref} to={prefix(to)} {...rest} />;
});

export const NavLink = forwardRef<HTMLAnchorElement, NavLinkProps>(function NavLink({ to, ...rest }, ref) {
  return <RNavLink ref={ref} to={prefix(to)} {...rest} />;
});

export function Navigate({ to, ...rest }: NavigateProps) {
  return <RNavigate to={prefix(to)} {...rest} />;
}

export function useNavigate() {
  const nav = useRNavigate();
  return (to: To | number, opts?: NavigateOptions) => (typeof to === "number" ? nav(to) : nav(prefix(to), opts));
}
