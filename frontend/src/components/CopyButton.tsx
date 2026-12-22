"use client";

import React, { useEffect, useReducer, useRef, useState } from "react";
import { copyText } from "@/lib/clipboard";
import { IconCheck, IconCopy } from "./Icons";

interface CopyButtonProps {
  text: string;
  className?: string;
  /** Accessible label / tooltip (never rendered as visible text). */
  title?: string;
  copiedTitle?: string;
  disabled?: boolean;
}

/**
 * Compact icon-only copy affordance, in the spirit of ChatGPT/Claude/Copilot
 * message and canvas copy buttons. It swaps to a check mark briefly after a
 * successful copy and never adds a visible label to the layout.
 */
export function CopyButton({
  text,
  className = "",
  title,
  copiedTitle,
  disabled,
}: CopyButtonProps) {
  const [state, dispatch] = useReducer(
    (_current: "idle" | "copied" | "failed", next: "idle" | "copied" | "failed") => next,
    "idle",
  );
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  useEffect(() => {
    dispatch("idle");
  }, [text]);

  useEffect(() => {
    return () => {
      if (timerRef.current) clearTimeout(timerRef.current);
    };
  }, []);

  const handleCopy = async (event: React.MouseEvent<HTMLButtonElement>) => {
    event.stopPropagation();
    const ok = await copyText(text);
    dispatch(ok ? "copied" : "failed");
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => dispatch("idle"), 2000);
  };

  const isDisabled = Boolean(disabled) || !text;
  const tooltip =
    state === "copied"
      ? (copiedTitle ?? "Copié")
      : state === "failed"
        ? "Copie impossible"
        : (title ?? "Copier");

  return (
    <button
      type="button"
      onClick={handleCopy}
      disabled={isDisabled}
      title={tooltip}
      aria-label={tooltip}
      className={`inline-flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-[#5F6673] transition-all duration-150 hover:bg-black/[0.06] hover:text-[#0D0F12] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#0047FF]/50 active:scale-90 disabled:cursor-not-allowed disabled:opacity-40 ${className}`}
    >
      {state === "copied" ? <IconCheck size={14} /> : <IconCopy size={14} />}
    </button>
  );
}
