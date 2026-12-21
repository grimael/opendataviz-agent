"use client";

import React, { useEffect, useRef, useState } from "react";
import { copyText } from "@/lib/clipboard";
import { IconCheck, IconCopy } from "./Icons";

interface CopyButtonProps {
  text: string;
  className?: string;
  /** Visible label. When omitted the button is icon-only. */
  label?: string;
  title?: string;
  copiedLabel?: string;
  disabled?: boolean;
}

export function CopyButton({
  text,
  className = "",
  label,
  title,
  copiedLabel,
  disabled,
}: CopyButtonProps) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle");
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const handleCopy = async (event: React.MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    const ok = await copyText(text);
    setState(ok ? "copied" : "failed");
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => setState("idle"), 2000);
  };

  const isDisabled = Boolean(disabled) || !text;
  const tooltip =
    state === "copied"
      ? (copiedLabel ?? label ?? "Copié")
      : state === "failed"
        ? "Copie impossible"
        : (title ?? label ?? "Copier");

  return (
    <button
      type="button"
      onClick={handleCopy}
      disabled={isDisabled}
      title={tooltip}
      aria-label={tooltip}
      className={`${className} disabled:cursor-not-allowed disabled:opacity-40`}
    >
      {state === "copied" ? <IconCheck /> : <IconCopy />}
      {label ? (
        <span>{state === "copied" ? (copiedLabel ?? label) : label}</span>
      ) : null}
    </button>
  );
}
