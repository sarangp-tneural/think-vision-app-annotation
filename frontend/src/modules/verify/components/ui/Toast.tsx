import { createContext, useContext, type ReactNode } from "react";
import { toast as sonner } from "sonner";

// Same small API the pages already use, shown by ThinkVision's own toaster (mounted once in App.js).
interface Api {
  success: (text: string) => void;
  info: (text: string, action?: { label: string; run: () => void }) => void;
  error: (e: unknown) => void;
}
const api: Api = {
  success: (t) => { sonner.success(t); },
  info: (t, a) => { sonner.info(t, a ? { duration: 6000, action: { label: a.label, onClick: a.run } } : undefined); },
  error: (e) => { sonner.error(e instanceof Error ? e.message : String(e), { duration: 8000 }); },
};
const Ctx = createContext<Api>(api);
export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: ReactNode }) {
  return <Ctx.Provider value={api}>{children}</Ctx.Provider>;
}
