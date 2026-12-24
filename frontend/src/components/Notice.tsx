import type { ReactNode } from "react";

const TONES = {
  error: "border-danger/40 bg-danger-soft text-danger",
  warning: "border-warn/40 bg-warn-soft text-warn",
  success: "border-ok/40 bg-ok-soft text-ok",
};

interface NoticeProps {
  tone: keyof typeof TONES;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
}

export default function Notice({ tone, title, children, action }: NoticeProps) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-4 text-sm ${TONES[tone]}`}
    >
      <div className="min-w-0">
        <p className="font-bold">{title}</p>
        {children && <div className="mt-1">{children}</div>}
      </div>
      {action}
    </div>
  );
}
